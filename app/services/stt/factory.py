from app.core.config import Settings, get_settings
from app.services.stt.base import SpeechToTextProvider
from app.services.stt.local_whisper import LocalWhisperProvider
from app.services.stt.mock import MockSttProvider
from app.services.stt.openai_whisper import OpenAIWhisperProvider
from app.services.stt.scribe import ScribeProvider


def get_stt_provider(settings: Settings | None = None) -> SpeechToTextProvider:
    settings = settings or get_settings()
    provider = settings.stt_provider.lower()
    if provider == "mock":
        return MockSttProvider()
    if provider == "scribe":
        if not settings.elevenlabs_api_key:
            raise ValueError("ELEVENLABS_API_KEY is required when STT_PROVIDER=scribe")
        return ScribeProvider(
            settings.elevenlabs_api_key.get_secret_value(),
            model_id=settings.scribe_model,
            zero_retention=settings.scribe_zero_retention,
        )
    if provider in ("local", "faster-whisper", "local_whisper"):
        return LocalWhisperProvider(
            model_size=settings.local_whisper_model,
            device=settings.local_whisper_device,
            compute_type=settings.local_whisper_compute_type,
        )
    if provider == "openai":
        if not settings.openai_api_key:
            raise ValueError(
                "OPENAI_API_KEY is required when STT_PROVIDER=openai"
            )
        return OpenAIWhisperProvider(
            api_key=settings.openai_api_key,
            model=settings.openai_whisper_model,
        )
    raise ValueError(
        f"Unsupported STT_PROVIDER: {settings.stt_provider!r} "
        "(expected: local, openai, scribe, or mock)"
    )
