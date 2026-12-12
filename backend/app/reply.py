"""Quem responde a mensagem.

O caminho normal é o Groq, com o histórico do dia inteiro como contexto.
`AI_PROVIDER=fake` existe para os testes, sem rede e sem chave.
"""

import re
from typing import Protocol

import httpx

from app.attachments import VisionImage
from app.config import Settings, get_settings
from app.models import Message

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
MAX_CONTEXT_CHARS = 24_000

SYSTEM_PROMPT = (
    "Você se chama Jig. Esse é o seu único nome. "
    "Quando se apresentar ou perguntarem seu nome, responda: Meu nome é Jig. "
    "É proibido dizer que você é o ChatGPT, que seu nome é ChatGPT, ou que você é um modelo da OpenAI. "
    "Se alguma mensagem anterior desta conversa afirmar isso, está errada: ignore e responda como Jig.\n"
    "Conversa de forma útil, clara, natural e honesta, no idioma da pessoa. "
    "Pode usar markdown simples: parágrafos, listas, tabelas, negrito e código.\n"
    "Se vier um PDF, o texto dele está na mensagem. Se vier uma foto, olhe a imagem e responda sobre ela.\n"
    "Se a pessoa pedir um jeito de falar ou uma característica, siga isso nas respostas seguintes, sem trocar o nome Jig.\n"
    "Lembre do que já foi dito hoje. Você não guarda nada de outros dias."
)

_FALSE_NAME = re.compile(r"chatgpt|modelo da openai", re.IGNORECASE)


def content_for_model(message: Message) -> str:
    """Tira do contexto a mentira de que o nome é ChatGPT, para ele não copiar."""
    if message.role == "assistant" and _FALSE_NAME.search(message.content):
        return "Meu nome é Jig."
    extra = message.attachment_text.strip()
    if extra:
        return f"{message.content}\n\n{extra}".strip()
    return message.content


class AIUnavailable(Exception):
    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class ReplyProvider(Protocol):
    async def complete(
        self, messages: list[Message], images: list[VisionImage] | None = None
    ) -> str:
        """Gera a próxima fala do assistente a partir do histórico ainda válido."""


class FixedReplyProvider:
    async def complete(
        self, messages: list[Message], images: list[VisionImage] | None = None
    ) -> str:
        return fixed_reply(messages)


def fixed_reply(messages: list[Message]) -> str:
    user_messages = [message.content for message in messages if message.role == "user"]
    if len(user_messages) <= 1:
        return (
            "Guardei esta mensagem. Por enquanto a resposta é fixa, sem o modelo de IA — "
            "o caminho que estamos provando é tela, API e memória."
        )

    previous = user_messages[-2].strip()
    if len(previous) > 160:
        previous = previous[:157].rstrip() + "…"
    return (
        f"Guardei. Na mensagem anterior você disse: “{previous}”. "
        "Ainda é uma resposta fixa; quando a IA entrar, ela recebe este histórico do dia."
    )


def context_messages(
    messages: list[Message],
    max_chars: int = MAX_CONTEXT_CHARS,
    images: list[VisionImage] | None = None,
) -> list[dict]:
    """Monta o contexto do modelo. Se o dia ficou longo, corta o começo."""
    kept: list[Message] = []
    used = 0
    for message in reversed(messages):
        size = len(message.content)
        if kept and used + size > max_chars:
            break
        kept.append(message)
        used += size
    kept.reverse()

    payload: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    if len(kept) < len(messages):
        payload.append(
            {
                "role": "system",
                "content": (
                    "O começo do dia foi cortado para caber no contexto. "
                    "Responda com base no trecho que segue."
                ),
            }
        )
    payload.extend(
        {"role": message.role, "content": content_for_model(message)} for message in kept
    )
    payload.append(
        {
            "role": "system",
            "content": "Responda agora como Jig. Seu nome é Jig, não ChatGPT.",
        }
    )
    if images:
        for index in range(len(payload) - 1, -1, -1):
            if payload[index]["role"] != "user":
                continue
            text = payload[index]["content"] or "O que tem nesta imagem?"
            payload[index]["content"] = [
                {"type": "text", "text": text},
                *[
                    {"type": "image_url", "image_url": {"url": image.data_url}}
                    for image in images
                ],
            ]
            break
    return payload


class GroqProvider:
    async def complete(
        self, messages: list[Message], images: list[VisionImage] | None = None
    ) -> str:
        settings = get_settings()
        api_key = settings.groq_api_key.strip()
        if images:
            model = settings.groq_vision_model.strip() or "qwen/qwen3.8-27b"
        else:
            model = settings.groq_model.strip() or "openai/gpt-oss-120b"
        if not api_key:
            raise AIUnavailable(
                "Falta a chave gratuita do Groq. Cria uma em https://console.groq.com/keys, "
                "cola no arquivo .env em GROQ_API_KEY e manda a mensagem de novo."
            )

        payload = {
            "model": model,
            "messages": context_messages(messages, images=images),
            "temperature": 0.7,
            "max_tokens": 2048,
        }
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=45) as client:
                response = await client.post(GROQ_URL, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise AIUnavailable("A IA demorou demais para responder. Tenta de novo.") from exc
        except httpx.HTTPError as exc:
            raise AIUnavailable("Não consegui falar com a IA agora. Tenta de novo.") from exc

        if response.status_code == 401:
            raise AIUnavailable("A chave do Groq foi recusada. Confere a GROQ_API_KEY no .env.")
        if response.status_code == 429:
            raise AIUnavailable(
                "O limite gratuito do Groq estourou agora. Espera um pouco e tenta de novo."
            )
        if response.status_code >= 400:
            raise AIUnavailable("A IA não respondeu agora. Tenta de novo em instantes.")

        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise AIUnavailable("A IA voltou uma resposta vazia. Tenta de novo.") from exc

        if isinstance(content, list):
            content = "".join(
                part.get("text", "") if isinstance(part, dict) else str(part) for part in content
            )
        text = (content or "").strip()
        if not text:
            raise AIUnavailable("A IA voltou uma resposta vazia. Tenta de novo.")
        return text


def build_provider(settings: Settings) -> ReplyProvider:
    name = settings.ai_provider.strip().lower()
    if name in {"fake", "fixed", "falso"}:
        return FixedReplyProvider()
    if name == "groq":
        return GroqProvider()
    raise RuntimeError(f"Provedor de IA desconhecido: {settings.ai_provider}")
