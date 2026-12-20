from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from app.services.stt.base import SpeakerTurn, SttProviderError, TranscriptionResult


class ScribeWord(BaseModel):
    text: str
    type: str
    start: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    end: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    speaker_id: Literal["agent", "customer"] | None = None


class ScribeResponse(BaseModel):
    text: str
    language_code: str | None = None
    words: list[ScribeWord]

    def to_result(self) -> TranscriptionResult:
        turns: list[SpeakerTurn] = []
        for word in self.words:
            if word.type != "word":
                continue
            if (word.speaker_id is None or word.start is None or word.end is None
                    or word.end < word.start or not word.text.strip()):
                raise SttProviderError("Scribe returned speech without valid roles or timestamps")
            speaker = "representative" if word.speaker_id == "agent" else "customer"
            start_ms, end_ms = round(word.start * 1000), round(word.end * 1000)
            if turns and turns[-1].speaker == speaker:
                previous = turns[-1]
                turns[-1] = SpeakerTurn(
                    previous.start_ms, max(previous.end_ms, end_ms),
                    f"{previous.text} {word.text.strip()}", speaker,
                )
            else:
                turns.append(SpeakerTurn(start_ms, end_ms, word.text.strip(), speaker))
        if not turns or not self.text.strip():
            raise SttProviderError("Scribe returned no speech segments")
        return TranscriptionResult(self.text.strip(), self.language_code, tuple(turns))


class ScribeProvider:
    def __init__(
        self,
        api_key: str,
        *,
        model_id: Literal["scribe_v2", "scribe_v3"] = "scribe_v3",
        zero_retention: bool = False,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._model_id = model_id
        self._zero_retention = zero_retention
        self._transport = transport

    def transcribe(self, audio_path: Path) -> TranscriptionResult:
        options = {
            "model_id": self._model_id,
            "diarize": "true",
            "detect_speaker_roles": "true",
            "timestamps_granularity": "word",
            "tag_audio_events": "false",
        }
        # On v3 an IVR announcement can be a third voice before the two people speak.
        if self._model_id == "scribe_v2":
            options["num_speakers"] = "2"

        try:
            with audio_path.open("rb") as audio, httpx.Client(
                timeout=httpx.Timeout(300, connect=10),
                transport=self._transport,
            ) as client:
                response = client.post(
                    "https://api.elevenlabs.io/v1/speech-to-text",
                    headers={"xi-api-key": self._api_key},
                    params={"enable_logging": "false"} if self._zero_retention else None,
                    data=options,
                    files={"file": (audio_path.name, audio)},
                )
                response.raise_for_status()
                return ScribeResponse.model_validate_json(response.content).to_result()
        except httpx.HTTPStatusError as exc:
            raise SttProviderError(f"Scribe transcription failed (HTTP {exc.response.status_code})") from exc
        except (httpx.RequestError, OSError, ValueError) as exc:
            raise SttProviderError("Scribe could not process the recording") from exc
