from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

from app.models.enums import ProcessingStatus
from app.services.stt.base import Speaker


class TranscriptSegment(BaseModel):
    segment_id: str = Field(min_length=1)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    text: str = Field(min_length=1)
    speaker: Speaker

    @model_validator(mode="after")
    def check_time_range(self) -> "TranscriptSegment":
        if self.end_ms < self.start_ms:
            raise ValueError("end_ms must not precede start_ms")
        return self

    @computed_field
    @property
    def start(self) -> float:
        return self.start_ms / 1000

    @computed_field
    @property
    def end(self) -> float:
        return self.end_ms / 1000


class TranscriptionCreate(BaseModel):
    transcript_text: str | None = None
    language: str | None = None
    processing_status: ProcessingStatus = ProcessingStatus.COMPLETED
    error_message: str | None = None


class TranscriptRead(BaseModel):
    call_id: UUID
    correlation_id: UUID | None
    transcription_id: UUID
    transcript_text: str
    language: str | None
    created_at: datetime
    updated_at: datetime
    segments: list[TranscriptSegment] = Field(default_factory=list)


class TranscriptUnavailable(BaseModel):
    message: str
    call_id: UUID
    correlation_id: UUID | None = None
    processing_status: ProcessingStatus
    error_message: str | None = None


class TranscriptionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    call_id: UUID
    transcript_text: str | None
    language: str | None
    processing_status: ProcessingStatus
    error_message: str | None
    created_at: datetime
    updated_at: datetime
