import asyncio
import base64
import os
from datetime import timedelta

os.environ["AI_PROVIDER"] = "fake"

from fastapi.testclient import TestClient

from app.main import create_app
from app.memory import InMemoryStore, MemoryRecord, active_messages, utcnow
from app.models import Message
from app.reply import context_messages, fixed_reply


def _client() -> TestClient:
    return TestClient(create_app(InMemoryStore()))


def test_fluxo_guarda_lista_e_apaga():
    with _client() as client:
        first = client.post("/api/chat", json={"message": "guarda a palavra abacaxi"})
        assert first.status_code == 200
        body = first.json()
        conversation_id = body["conversation_id"]
        assert body["messages"][0]["role"] == "user"
        assert body["messages"][0]["content"] == "guarda a palavra abacaxi"
        assert body["messages"][1]["role"] == "assistant"
        assert body["expires_in_seconds"] > 86_000
        assert "fixa" in body["reply"]

        second = client.post(
            "/api/chat",
            json={
                "conversation_id": conversation_id,
                "message": "o que eu pedi para guardar?",
            },
        )
        assert second.status_code == 200
        assert "abacaxi" in second.json()["reply"]

        listed = client.get(f"/api/chat/{conversation_id}")
        assert listed.status_code == 200
        assert len(listed.json()["messages"]) == 4

        deleted = client.delete(f"/api/chat/{conversation_id}")
        assert deleted.status_code == 204

        after = client.get(f"/api/chat/{conversation_id}")
        assert after.json()["messages"] == []
        assert after.json()["expires_in_seconds"] is None


def test_recusa_id_invalido_e_mensagem_vazia():
    with _client() as client:
        invalid = client.post(
            "/api/chat",
            json={"conversation_id": "nao-e-uuid", "message": "oi"},
        )
        assert invalid.status_code == 400

        empty = client.post("/api/chat", json={"message": "   "})
        assert empty.status_code == 422

        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["ai_provider"] == "fake"


def test_mensagem_com_mais_de_24h_sai_da_lista():
    now = utcnow()
    messages = [
        Message(role="user", content="velha", created_at=now - timedelta(hours=25)),
        Message(role="assistant", content="resposta velha", created_at=now - timedelta(hours=25)),
        Message(role="user", content="nova", created_at=now - timedelta(minutes=5)),
    ]
    kept = active_messages(messages, ttl_seconds=86_400, now=now)
    assert [message.content for message in kept] == ["nova"]


def test_leitura_nao_traz_mensagem_vencida():
    store = InMemoryStore(ttl_seconds=86_400)
    conversation_id = "11111111-1111-4111-8111-111111111111"
    now = utcnow()
    store._records[conversation_id] = MemoryRecord(
        [
            Message(role="user", content="velha", created_at=now - timedelta(hours=30)),
            Message(role="user", content="nova", created_at=now - timedelta(minutes=2)),
        ],
        now.timestamp() + 86_400,
    )

    messages, remaining = asyncio.run(store.get(conversation_id))
    assert [message.content for message in messages] == ["nova"]
    assert remaining is not None and remaining > 0


def test_sem_chave_explica_como_ligar_a_ia(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "")
    with TestClient(create_app(InMemoryStore())) as client:
        response = client.post("/api/chat", json={"message": "oi"})
    assert response.status_code == 503
    assert "console.groq.com/keys" in response.json()["detail"]


def test_groq_responde_com_o_historico_do_dia(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-teste")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    captured: dict = {}

    class FakeClient:
        def __init__(self, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json, headers):
            captured["url"] = url
            captured["json"] = json
            captured["authorization"] = headers["Authorization"]

            class Response:
                status_code = 200

                def json(self):
                    return {"choices": [{"message": {"content": "Seu nome é Math."}}]}

            return Response()

    monkeypatch.setattr("app.reply.httpx.AsyncClient", FakeClient)

    with TestClient(create_app(InMemoryStore())) as client:
        first = client.post("/api/chat", json={"message": "meu nome é Math"})
        assert first.status_code == 200
        conversation_id = first.json()["conversation_id"]
        second = client.post(
            "/api/chat",
            json={"conversation_id": conversation_id, "message": "qual é o meu nome?"},
        )

    assert second.status_code == 200
    assert second.json()["reply"] == "Seu nome é Math."
    contents = [item["content"] for item in captured["json"]["messages"]]
    assert "meu nome é Math" in contents
    assert "qual é o meu nome?" in contents
    assert captured["json"]["model"] == "openai/gpt-oss-120b"
    assert captured["authorization"] == "Bearer gsk-teste"


def test_prompt_pede_para_seguir_o_que_for_dito_no_chat():
    now = utcnow()
    messages = [Message(role="user", content="oi", created_at=now)]
    system = context_messages(messages)[0]["content"]
    assert "Você se chama Jig." in system
    assert "ChatGPT" in system
    poisoned = [
        Message(role="assistant", content="Meu nome é ChatGPT.", created_at=now),
        Message(role="user", content="qual é o seu nome?", created_at=now),
    ]
    sent = [item["content"] for item in context_messages(poisoned)]
    assert "Meu nome é ChatGPT." not in sent
    assert "Meu nome é Jig." in sent


def test_contexto_longo_corta_o_comeco():
    now = utcnow()
    messages = [
        Message(role="user", content="a" * 50, created_at=now),
        Message(role="assistant", content="b" * 50, created_at=now),
        Message(role="user", content="final", created_at=now),
    ]
    payload = context_messages(messages, max_chars=60)
    contents = [item["content"] for item in payload]
    assert "final" in contents
    assert "a" * 50 not in contents
    assert any("cortado" in item for item in contents)


def test_resposta_fixa_cita_a_mensagem_anterior():
    now = utcnow()
    messages = [
        Message(role="user", content="meu nome é Math", created_at=now),
        Message(role="assistant", content="guardei", created_at=now),
        Message(role="user", content="qual é o meu nome?", created_at=now),
    ]
    assert "meu nome é Math" in fixed_reply(messages)


TINY_PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _pdf(text: str) -> str:
    stream = f"BT /F1 12 Tf 72 100 Td ({text}) Tj ET\n".encode("latin-1")
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        b"4 0 obj\n<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    raw = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(raw))
        raw.extend(obj)
    xref_at = len(raw)
    raw.extend(f"xref\n0 {len(offsets)}\n".encode())
    raw.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        raw.extend(f"{offset:010d} 00000 n \n".encode())
    raw.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n".encode()
    )
    return base64.b64encode(raw).decode()


def test_pdf_entra_no_contexto_e_foto_usa_o_modelo_de_visao(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-teste")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("GROQ_VISION_MODEL", "qwen/qwen3.8-27b")
    captured: dict = {}

    class FakeClient:
        def __init__(self, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json, headers):
            captured["json"] = json

            class Response:
                status_code = 200

                def json(self):
                    return {"choices": [{"message": {"content": "Li o arquivo."}}]}

            return Response()

    monkeypatch.setattr("app.reply.httpx.AsyncClient", FakeClient)
    pdf = _pdf("Cafe com leite")

    with TestClient(create_app(InMemoryStore())) as client:
        document = client.post(
            "/api/chat",
            json={
                "message": "resume",
                "attachments": [
                    {
                        "name": "pedido.pdf",
                        "media_type": "application/pdf",
                        "data_base64": pdf,
                    }
                ],
            },
        )
        assert document.status_code == 200
        assert document.json()["messages"][0]["content"] == "resume"
        assert "Cafe com leite" in captured["json"]["messages"][1]["content"]
        assert captured["json"]["model"] == "openai/gpt-oss-120b"

        photo = client.post(
            "/api/chat",
            json={
                "message": "",
                "attachments": [
                    {"name": "ponto.png", "media_type": "image/png", "data_base64": TINY_PNG}
                ],
            },
        )

    assert photo.status_code == 200
    assert photo.json()["messages"][0]["content"] == "Anexo: ponto.png"
    assert captured["json"]["model"] == "qwen/qwen3.8-27b"
    user = next(item for item in captured["json"]["messages"] if isinstance(item["content"], list))
    assert user["content"][1]["type"] == "image_url"
    assert TINY_PNG in user["content"][1]["image_url"]["url"]
