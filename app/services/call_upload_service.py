import logging
import uuid
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.call import Call
from app.models.enums import ProcessingStatus
from app.repositories.call_repository import CallRepository
from app.schemas.call import CallCreate, CallUploadMetadata

logger = logging.getLogger(__name__)

MP3_CONTENT_TYPES = {
    "audio/mpeg",
    "audio/mp3",
    "audio/mpeg3",
    "audio/x-mpeg-3",
}
WAV_CONTENT_TYPES = {"audio/wav", "audio/wave", "audio/x-wav", "audio/vnd.wave", "audio/x-pn-wav"}
AUDIO_CONTENT_TYPES = {".mp3": MP3_CONTENT_TYPES, ".wav": WAV_CONTENT_TYPES}


class AudioUploadError(ValueError):
    status_code = 422


class UnsupportedAudioError(AudioUploadError):
    status_code = 415


class AudioTooLargeError(AudioUploadError):
    status_code = 413


def looks_like_mp3(head: bytes) -> bool:
    if head.startswith(b"ID3"):
        return True
    return len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0


def looks_like_wav(content: bytes) -> bool:
    if not content.startswith(b"RIFF") or content[8:12] != b"WAVE":
        return False

    # WAV exporters can insert metadata chunks before the audio.
    end = 8 + int.from_bytes(content[4:8], "little")
    if end > len(content):
        return False
    offset = 12
    has_format = False
    while offset + 8 <= end:
        chunk_type = content[offset:offset + 4]
        chunk_size = int.from_bytes(content[offset + 4:offset + 8], "little")
        chunk_end = offset + 8 + chunk_size
        if chunk_end > end:
            return False
        if chunk_type == b"fmt ":
            has_format = chunk_size >= 16
        elif chunk_type == b"data":
            return has_format and chunk_size > 0
        offset = chunk_end + (chunk_size % 2)
    return False


class CallUploadService:
    def __init__(self, session: Session, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._repository = CallRepository(session)

    def _upload_dir(self) -> Path:
        path = Path(self._settings.upload_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path

    async def _read_audio(self, upload: UploadFile, suffix: str) -> bytes:
        expected_types = AUDIO_CONTENT_TYPES.get(suffix)
        content_type = (upload.content_type or "").lower()
        if expected_types is None:
            raise UnsupportedAudioError("Only .mp3 and .wav files are accepted")
        if content_type not in ("", "application/octet-stream") and content_type not in expected_types:
            raise UnsupportedAudioError(
                f"Unsupported content type {content_type!r} for {suffix} files"
            )

        max_bytes = self._settings.max_upload_size_mb * 1024 * 1024
        content = await upload.read(max_bytes + 1)
        if len(content) == 0:
            raise AudioUploadError("Uploaded audio file is empty")
        if len(content) > max_bytes:
            raise AudioTooLargeError(
                f"Upload exceeds maximum size of {self._settings.max_upload_size_mb} MB"
            )
        valid = looks_like_mp3(content[:3]) if suffix == ".mp3" else looks_like_wav(content)
        if not valid:
            raise UnsupportedAudioError(f"File content is not a valid {suffix[1:].upper()} stream")
        return content

    async def create_call(
        self,
        upload: UploadFile,
        metadata: CallUploadMetadata,
        correlation_id: uuid.UUID | None = None,
    ) -> Call:
        suffix = Path(upload.filename or "").suffix.lower()
        content = await self._read_audio(upload, suffix)

        call_id = uuid.uuid4()
        dest = self._upload_dir() / f"{call_id}{suffix}"
        dest.write_bytes(content)
        try:
            call = self._repository.create_call(
                CallCreate(
                    audio_file_ref=str(dest),
                    correlation_id=correlation_id,
                    processing_status=ProcessingStatus.PENDING,
                    **metadata.model_dump(),
                ),
                call_id=call_id,
            )
        except Exception:
            dest.unlink(missing_ok=True)
            raise

        logger.info(
            "Stored call %s audio at %s (%s bytes)",
            call_id,
            dest,
            len(content),
            extra={"correlation_id": str(correlation_id) if correlation_id else "-"},
        )
        return call
