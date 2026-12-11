from langchain_google_genai import ChatGoogleGenerativeAI

from app.config import get_settings


def get_chat_model(
    *,
    model: str | None = None,
    temperature: float = 0.2,
    max_output_tokens: int = 4096,
) -> ChatGoogleGenerativeAI:
    settings = get_settings()

    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY or GOOGLE_API_KEY is not configured")

    return ChatGoogleGenerativeAI(
        model=model or settings.gemini_model,
        google_api_key=settings.gemini_api_key,
        temperature=temperature,
        max_output_tokens=max_output_tokens,
        timeout=60,
        # Retries cover brief per-minute 429s and 5xx; daily-quota 429s fail fast after
        # these attempts and are handled by model fallback.
        max_retries=settings.llm_max_retries,
    )


async def smoke_gemini() -> str:
    """Make one small call to verify credentials and model access."""

    settings = get_settings()
    model = get_chat_model(model=settings.gemini_lite_model, max_output_tokens=32)
    response = await model.ainvoke("Reply with exactly the word OK.")

    if isinstance(response.text, str) and response.text:
        return response.text

    content = response.content
    if isinstance(content, list):
        return "".join(
            part.get("text", "") if isinstance(part, dict) else str(part) for part in content
        )
    return str(content)
