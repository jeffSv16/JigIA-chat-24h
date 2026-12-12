"""Memória da conversa.

A chave no Redis é `conversa:{id}` e guarda a lista de mensagens do dia.
Cada mensagem tem a hora em que nasceu. Na leitura, o que passou de 24 horas
sai da lista. A chave inteira também nasce com TTL de 24 horas, renovado só
quando chega mensagem nova: se ninguém falar, o Redis apaga a conversa sozinho.
"""

import json
from datetime import datetime, timedelta, timezone
from typing import Protocol

from redis.asyncio import Redis

from app.models import Message

MAX_MESSAGES = 200


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def active_messages(
    messages: list[Message],
    ttl_seconds: int,
    now: datetime | None = None,
) -> list[Message]:
    current = now or utcnow()
    cutoff = current - timedelta(seconds=ttl_seconds)
    kept: list[Message] = []
    for message in messages:
        if _aware(message.created_at) >= cutoff:
            kept.append(message)
    return kept


def dump_messages(messages: list[Message]) -> str:
    payload = [message.model_dump(mode="json") for message in messages]
    return json.dumps(payload, ensure_ascii=False)


def load_messages(raw: str) -> list[Message]:
    data = json.loads(raw)
    if not isinstance(data, list):
        return []
    return [Message.model_validate(item) for item in data]


class ConversationStore(Protocol):
    async def get(self, conversation_id: str) -> tuple[list[Message], int | None]:
        """Mensagens ainda válidas e segundos até a chave expirar."""

    async def save(self, conversation_id: str, messages: list[Message]) -> int:
        """Grava a lista e devolve o TTL em segundos."""

    async def delete(self, conversation_id: str) -> None:
        """Apaga a conversa na hora."""

    async def ping(self) -> bool:
        """Diz se a memória responde."""


class MemoryRecord:
    def __init__(self, messages: list[Message], expires_at: float) -> None:
        self.messages = messages
        self.expires_at = expires_at


class InMemoryStore:
    """A mesma regra do Redis, em um dicionário. Serve para os testes, sem subir o Redis."""

    def __init__(self, ttl_seconds: int = 86_400) -> None:
        self.ttl_seconds = ttl_seconds
        self._records: dict[str, MemoryRecord] = {}

    def _live(self, conversation_id: str) -> MemoryRecord | None:
        record = self._records.get(conversation_id)
        if record is None:
            return None
        if record.expires_at <= utcnow().timestamp():
            self._records.pop(conversation_id, None)
            return None
        return record

    async def get(self, conversation_id: str) -> tuple[list[Message], int | None]:
        record = self._live(conversation_id)
        if record is None:
            return [], None
        messages = active_messages(record.messages, self.ttl_seconds)
        if not messages:
            self._records.pop(conversation_id, None)
            return [], None
        record.messages = messages
        remaining = max(0, int(record.expires_at - utcnow().timestamp()))
        return list(messages), remaining

    async def save(self, conversation_id: str, messages: list[Message]) -> int:
        messages = active_messages(messages, self.ttl_seconds)
        if not messages:
            self._records.pop(conversation_id, None)
            return self.ttl_seconds
        self._records[conversation_id] = MemoryRecord(
            messages,
            utcnow().timestamp() + self.ttl_seconds,
        )
        return self.ttl_seconds

    async def delete(self, conversation_id: str) -> None:
        self._records.pop(conversation_id, None)

    async def ping(self) -> bool:
        return True


class RedisStore:
    def __init__(self, client: Redis, ttl_seconds: int) -> None:
        self.client = client
        self.ttl_seconds = ttl_seconds

    def _key(self, conversation_id: str) -> str:
        return f"conversa:{conversation_id}"

    async def get(self, conversation_id: str) -> tuple[list[Message], int | None]:
        key = self._key(conversation_id)
        raw = await self.client.get(key)
        if raw is None:
            return [], None

        stored = load_messages(raw)
        messages = active_messages(stored, self.ttl_seconds)
        ttl = await self.client.ttl(key)

        if not messages:
            await self.client.delete(key)
            return [], None

        if len(messages) != len(stored):
            # Tira da lista o que venceu, sem renovar o prazo da conversa.
            await self.client.set(key, dump_messages(messages), keepttl=True)

        remaining = ttl if isinstance(ttl, int) and ttl > 0 else None
        return messages, remaining

    async def save(self, conversation_id: str, messages: list[Message]) -> int:
        messages = active_messages(messages, self.ttl_seconds)
        key = self._key(conversation_id)
        if not messages:
            await self.client.delete(key)
            return self.ttl_seconds
        await self.client.set(key, dump_messages(messages), ex=self.ttl_seconds)
        return self.ttl_seconds

    async def delete(self, conversation_id: str) -> None:
        await self.client.delete(self._key(conversation_id))

    async def ping(self) -> bool:
        return bool(await self.client.ping())
