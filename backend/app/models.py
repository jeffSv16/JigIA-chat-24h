from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
    # Texto de PDF guardado para o modelo. A tela mostra só content.
    attachment_text: str = ""


class IncomingAttachment(BaseModel):
    name: str = Field(min_length=1, max_length=180)
    media_type: str = Field(min_length=1, max_length=80)
    data_base64: str = Field(min_length=1)


class IncomingMessage(BaseModel):
    conversation_id: str | None = Field(
        default=None,
        description="UUID da conversa. Vazio na primeira mensagem: a API cria um.",
    )
    message: str = Field(
        default="",
        max_length=4000,
        description="Texto enviado pela pessoa. Pode ir vazio se houver anexo.",
    )
    attachments: list[IncomingAttachment] = Field(default_factory=list, max_length=4)

    @field_validator("message")
    @classmethod
    def strip_message(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def needs_text_or_file(self) -> "IncomingMessage":
        if not self.message and not self.attachments:
            raise ValueError("Manda um texto, um PDF ou uma foto.")
        return self

    @field_validator("conversation_id")
    @classmethod
    def strip_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ConversationOut(BaseModel):
    conversation_id: str
    messages: list[Message]
    expires_in_seconds: int | None = None


class ChatOut(ConversationOut):
    reply: str
