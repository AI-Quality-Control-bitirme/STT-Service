from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol


class SttProviderError(Exception):
    """Raised when the speech-to-text provider fails."""


Speaker = Literal["representative", "customer"]


@dataclass(frozen=True)
class SpeakerTurn:
    start_ms: int
    end_ms: int
    text: str
    speaker: Speaker


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    language: str | None = None
    turns: tuple[SpeakerTurn, ...] = ()


class SpeechToTextProvider(Protocol):
    def transcribe(self, audio_path: Path) -> TranscriptionResult: ...
