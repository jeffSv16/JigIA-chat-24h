from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, Response

from app.attachments import AttachmentError, prepare_attachments
from app.memory import MAX_MESSAGES, ConversationStore, utcnow
from app.models import ChatOut, ConversationOut, IncomingMessage, Message
from app.reply import AIUnavailable, ReplyProvider

router = APIRouter()


def _store(request: Request) -> ConversationStore:
    return request.app.state.store


def _provider(request: Request) -> ReplyProvider:
    return request.app.state.provider


def resolve_id(value: str | None) -> str:
    if not value:
        return str(uuid4())
    try:
        parsed = UUID(value)
    except ValueError:
        raise HTTPException(status_code=400, detail="O id da conversa não é válido.") from None
    return str(parsed)


@router.get("/health")
async def api_health(request: Request) -> dict[str, object]:
    store = _store(request)
    ok = await store.ping()
    return {"ok": ok, "ai_provider": request.app.state.settings.ai_provider}


@router.get("/chat/{conversation_id}", response_model=ConversationOut)
async def read_chat(conversation_id: str, request: Request) -> ConversationOut:
    conversation_id = resolve_id(conversation_id)
    messages, expires_in = await _store(request).get(conversation_id)
    return ConversationOut(
        conversation_id=conversation_id,
        messages=messages,
        expires_in_seconds=expires_in,
    )


@router.post("/chat", response_model=ChatOut)
async def post_chat(body: IncomingMessage, request: Request) -> ChatOut:
    store = _store(request)
    conversation_id = resolve_id(body.conversation_id)
    messages, _expires_in = await store.get(conversation_id)

    if len(messages) + 2 > MAX_MESSAGES:
        raise HTTPException(
            status_code=400,
            detail="Esta conversa chegou no limite de mensagens do dia. Apague para começar outra.",
        )

    try:
        prepared = prepare_attachments(body)
    except AttachmentError as exc:
        raise HTTPException(status_code=400, detail=exc.detail) from exc

    messages.append(
        Message(
            role="user",
            content=prepared.display,
            attachment_text=prepared.extra,
            created_at=utcnow(),
        )
    )
    try:
        reply = await _provider(request).complete(messages, images=prepared.images or None)
    except AIUnavailable as exc:
        raise HTTPException(status_code=503, detail=exc.detail) from exc
    messages.append(Message(role="assistant", content=reply, created_at=utcnow()))
    expires_in = await store.save(conversation_id, messages)

    return ChatOut(
        conversation_id=conversation_id,
        messages=messages,
        expires_in_seconds=expires_in,
        reply=reply,
    )


@router.delete("/chat/{conversation_id}", status_code=204)
async def delete_chat(conversation_id: str, request: Request) -> Response:
    conversation_id = resolve_id(conversation_id)
    await _store(request).delete(conversation_id)
    return Response(status_code=204)
