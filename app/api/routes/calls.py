import logging
import uuid
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    UploadFile,
    status,
)
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from app.api.admin_auth import require_admin_api_key
from app.api.deps import (
    get_call_repository,
    get_call_transcriber,
    get_call_upload_service,
)
from app.models.call import Call
from app.models.enums import ProcessingStatus
from app.models.transcription import Transcription
from app.repositories.call_repository import CallRepository
from app.schemas.call import CallRead, CallUploadMetadata
from app.schemas.transcription import (
    TranscriptionCreate,
    TranscriptionRead,
    TranscriptRead,
    TranscriptUnavailable,
)
from app.services.call_upload_service import AudioUploadError, CallUploadService
from app.services.transcription_service import CallTranscriber

logger = logging.getLogger(__name__)

calls_router = APIRouter(
    prefix="/calls",
    tags=["calls"],
    dependencies=[Depends(require_admin_api_key)],
)


def correlation_id_from_request(
    header: str | None, form_value: str | None
) -> uuid.UUID | None:
    """Header and form field are both accepted. They must agree when both are set."""

    def parse(raw: str | None) -> uuid.UUID | None:
        if raw is None or not raw.strip():
            return None
        try:
            return uuid.UUID(raw.strip())
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="correlation_id must be a UUID",
            ) from exc

    from_header = parse(header)
    from_form = parse(form_value)
    if from_header is not None and from_form is not None and from_header != from_form:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="X-Correlation-ID and the correlation_id form field must match",
        )
    return from_header or from_form
transcriptions_router = APIRouter(
    prefix="/transcriptions",
    tags=["transcriptions"],
    dependencies=[Depends(require_admin_api_key)],
)


@calls_router.post(
    "",
    response_model=CallRead,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a call recording (MP3 or WAV) with metadata",
)
async def create_call(
    background_tasks: BackgroundTasks,
    audio: Annotated[UploadFile, File(description="Call recording in MP3 or WAV format")],
    external_call_id: Annotated[str | None, Form()] = None,
    caller_number: Annotated[str | None, Form()] = None,
    callee_number: Annotated[str | None, Form()] = None,
    call_started_at: Annotated[datetime | None, Form()] = None,
    call_ended_at: Annotated[datetime | None, Form()] = None,
    duration_seconds: Annotated[int | None, Form()] = None,
    correlation_id: Annotated[str | None, Form()] = None,
    x_correlation_id: Annotated[str | None, Header()] = None,
    service: CallUploadService = Depends(get_call_upload_service),
    transcriber: CallTranscriber | None = Depends(get_call_transcriber),
) -> Call:
    try:
        metadata = CallUploadMetadata(
            external_call_id=external_call_id,
            caller_number=caller_number,
            callee_number=callee_number,
            call_started_at=call_started_at,
            call_ended_at=call_ended_at,
            duration_seconds=duration_seconds,
        )
    except ValidationError as exc:
        raise RequestValidationError(exc.errors(include_url=False)) from exc

    try:
        call = await service.create_call(
            audio,
            metadata,
            correlation_id_from_request(x_correlation_id, correlation_id),
        )
    except AudioUploadError as exc:
        cid = correlation_id_from_request(x_correlation_id, correlation_id)
        logger.warning(
            "Rejected call upload %s: %s",
            audio.filename,
            exc,
            extra={"correlation_id": str(cid) if cid else "-"},
        )
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    if transcriber is not None:
        background_tasks.add_task(transcriber, call.id)
    return call


@calls_router.get("", response_model=list[CallRead])
def list_calls(
    repository: CallRepository = Depends(get_call_repository),
) -> list[Call]:
    return repository.list_calls()


@calls_router.get("/{call_id}", response_model=CallRead)
def get_call(
    call_id: UUID,
    repository: CallRepository = Depends(get_call_repository),
) -> Call:
    call = repository.get_call(call_id)
    if call is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Call not found",
        )
    return call


@calls_router.get(
    "/{call_id}/transcript",
    response_model=TranscriptRead,
    responses={
        404: {"description": "Call not found, or the call has no transcript"},
        409: {"description": "Transcription is pending, processing or failed"},
    },
)
def get_call_transcript(
    call_id: UUID,
    repository: CallRepository = Depends(get_call_repository),
) -> TranscriptRead:
    call = repository.get_call(call_id)
    if call is None:
        logger.warning(
            "Transcript read for unknown call %s",
            call_id,
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Call not found",
        )

    transcription = repository.get_latest_transcription(call_id)
    if (
        transcription is not None
        and transcription.processing_status == ProcessingStatus.COMPLETED
        and transcription.transcript_text is not None
    ):
        logger.info(
            "Served transcript for call %s",
            call_id,
            extra={
                "correlation_id": str(call.correlation_id)
                if call.correlation_id
                else "-"
            },
        )
        return TranscriptRead(
            call_id=call_id,
            correlation_id=call.correlation_id,
            transcription_id=transcription.id,
            transcript_text=transcription.transcript_text,
            segments=transcription.segments or [],
            language=transcription.language,
            created_at=transcription.created_at,
            updated_at=transcription.updated_at,
        )

    current_status = (
        transcription.processing_status if transcription else call.processing_status
    )
    if current_status == ProcessingStatus.COMPLETED:
        logger.warning(
            "Transcript read failed: call %s completed but has no transcript text",
            call_id,
            extra={
                "correlation_id": str(call.correlation_id)
                if call.correlation_id
                else "-"
            },
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transcript not found for this call",
        )

    message = (
        "Transcription failed"
        if current_status == ProcessingStatus.FAILED
        else "Transcription is not ready yet"
    )
    logger.warning(
        "Transcript not ready for call %s (%s)",
        call_id,
        current_status.value,
        extra={
            "correlation_id": str(call.correlation_id)
            if call.correlation_id
            else "-"
        },
    )
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=TranscriptUnavailable(
            message=message,
            call_id=call_id,
            correlation_id=call.correlation_id,
            processing_status=current_status,
            error_message=transcription.error_message if transcription else None,
        ).model_dump(mode="json"),
    )


@calls_router.post(
    "/{call_id}/transcriptions",
    response_model=TranscriptionRead,
    status_code=status.HTTP_201_CREATED,
)
def add_transcription(
    call_id: UUID,
    payload: TranscriptionCreate,
    repository: CallRepository = Depends(get_call_repository),
) -> Transcription:
    transcription = repository.add_transcription(call_id, payload)
    if transcription is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Call not found",
        )
    return transcription


@transcriptions_router.get("/{transcription_id}", response_model=TranscriptionRead)
def get_transcription(
    transcription_id: UUID,
    repository: CallRepository = Depends(get_call_repository),
) -> Transcription:
    transcription = repository.get_transcription(transcription_id)
    if transcription is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transcription not found",
        )
    return transcription


router = APIRouter()
router.include_router(calls_router)
router.include_router(transcriptions_router)
