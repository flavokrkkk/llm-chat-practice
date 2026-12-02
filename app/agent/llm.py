import httpx
from langchain_core.language_models import BaseChatModel
from langchain_ollama import ChatOllama
from ollama import ResponseError

from app.infrastructure.config.config import LLMConfig


class LLMProviderError(Exception):
    """Ошибка ответа провайдера LLM: 4xx/5xx, недоступность."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


LLM_PROVIDER_ERRORS: tuple[type[Exception], ...] = (
    ResponseError,
    httpx.HTTPError,
    LLMProviderError,
)


def _create_ollama(config: LLMConfig) -> BaseChatModel:
    return ChatOllama(
        model=config.model,
        base_url=config.base_url,
        temperature=config.temperature,
        client_kwargs={
            "timeout": config.timeout_seconds,
            "trust_env": False,
        },
        num_ctx=config.num_ctx,
        num_predict=config.max_output_tokens,
    )


def create_chat_model(config: LLMConfig) -> BaseChatModel:
    return _create_ollama(config)
