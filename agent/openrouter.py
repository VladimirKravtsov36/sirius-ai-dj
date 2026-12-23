"""Адаптер OpenRouter для PydanticAI 1.15."""

from openai.types.chat import ChatCompletion
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openrouter import OpenRouterProvider


class OpenRouterModel(OpenAIChatModel):
    def _process_response(self, response):
        # OpenRouter может прислать service_tier вне перечисления OpenAI.
        # PydanticAI повторно валидирует ответ. Убираем только метаданные тарифа.
        if isinstance(response, ChatCompletion) and response.service_tier is not None:
            response = response.model_copy(update={"service_tier": None})
        return super()._process_response(response)


def build_openrouter_model(*, api_key: str, model_name: str) -> OpenRouterModel:
    vendor, _, name = model_name.partition("/")
    if not vendor or not name:
        raise ValueError("Для OpenRouter нужен ID модели в формате поставщик/модель")
    return OpenRouterModel(
        model_name,
        provider=OpenRouterProvider(api_key=api_key),
        settings={"extra_body": {"provider": {"require_parameters": True}}},
    )
