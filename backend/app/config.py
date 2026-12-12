from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuração lida do ambiente. A chave da IA, quando existir, entra por aqui."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    redis_url: str = "redis://localhost:6379/0"
    # redis no dia a dia. memory só para abrir a tela sem o Redis — o processo esquece ao fechar.
    memory_backend: str = "redis"
    ai_provider: str = "groq"
    groq_api_key: str = ""
    # Llama 3.3 70B saiu do plano gratuito do Groq em agosto de 2026.
    # Este é o modelo que a própria Groq indica no lugar.
    groq_model: str = "openai/gpt-oss-120b"
    # Modelo com visão, usado só quando a mensagem traz foto.
    groq_vision_model: str = "qwen/qwen3.8-27b"
    conversation_ttl_seconds: int = 60 * 60 * 24
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


def get_settings() -> Settings:
    return Settings()
