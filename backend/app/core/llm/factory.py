"""One shared provider per application process."""

from functools import lru_cache

from app.config import settings
from app.core.llm.groq_provider import GroqProvider
from app.core.llm.schemas import LLMProvider


@lru_cache(maxsize=1)
def get_llm_provider() -> LLMProvider:
    return GroqProvider(settings)
