from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.config import Settings, get_settings
from app.memory import ConversationStore, InMemoryStore, RedisStore
from app.reply import build_provider
from app.routes import router


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings: Settings = app.state.settings
    override = app.state.store_override
    client: Redis | None = None
    backend = settings.memory_backend.strip().lower()
    if override is not None:
        app.state.store = override
    elif backend == "memory":
        app.state.store = InMemoryStore(settings.conversation_ttl_seconds)
    else:
        client = Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        app.state.store = RedisStore(client, settings.conversation_ttl_seconds)
    app.state.redis = client
    try:
        yield
    finally:
        if client is not None:
            await client.aclose()


def create_app(store: ConversationStore | None = None) -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="JigIA",
        summary="Chat com memória que expira em 24 horas.",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.provider = build_provider(settings)
    app.state.store_override = store

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router, prefix="/api")

    @app.get("/health")
    async def health(request: Request) -> JSONResponse:
        try:
            ok = await request.app.state.store.ping()
        except RedisError:
            ok = False
        status = 200 if ok else 503
        return JSONResponse(
            {"ok": ok, "ai_provider": request.app.state.settings.ai_provider},
            status_code=status,
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_body(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"detail": "A mensagem precisa ter texto, com no máximo 4000 caracteres."},
        )

    @app.exception_handler(RedisError)
    async def redis_down(_request: Request, _exc: RedisError) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={"detail": "A memória está indisponível agora. Tenta de novo em instantes."},
        )

    return app


app = create_app()
