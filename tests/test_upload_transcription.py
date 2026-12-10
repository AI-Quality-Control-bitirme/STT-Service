from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_call_transcriber
from app.core.config import Settings
from app.main import app
from app.models.enums import ProcessingStatus
from app.repositories.call_repository import CallRepository
from app.schemas.call import CallCreate
from app.services.transcription_service import TranscriptionService

MP3_BYTES = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x64" + b"\x00" * 256


def _upload(client: TestClient):
    return client.post(
        "/calls",
        files={"audio": ("call-001.mp3", MP3_BYTES, "audio/mpeg")},
    )


@pytest.fixture
def transcribing_client(client: TestClient, db_session: Session) -> TestClient:
    service = TranscriptionService(db_session, Settings(stt_provider="mock"))
    app.dependency_overrides[get_call_transcriber] = lambda: service.transcribe_call
    return client


def test_upload_responds_pending_then_transcribes_in_background(
    transcribing_client: TestClient,
) -> None:
    response = _upload(transcribing_client)

    assert response.status_code == 201
    assert response.json()["processing_status"] == "pending"
    call_id = UUID(response.json()["id"])

    call = transcribing_client.get(f"/calls/{call_id}").json()
    assert call["processing_status"] == "completed"
    assert call["transcriptions"][0]["processing_status"] == "completed"

    transcript = transcribing_client.get(f"/calls/{call_id}/transcript")
    assert transcript.status_code == 200
    assert transcript.json()["transcript_text"].startswith("[mock]")


def test_rejected_upload_does_not_start_transcription(
    client: TestClient,
) -> None:
    started: list[UUID] = []
    app.dependency_overrides[get_call_transcriber] = lambda: started.append

    response = client.post(
        "/calls",
        files={"audio": ("call.wav", b"RIFF", "audio/wav")},
    )

    assert response.status_code == 415
    assert started == []


def test_provider_failure_marks_uploaded_call_failed(
    db_session: Session,
) -> None:
    call = CallRepository(db_session).create_call(
        CallCreate(audio_file_ref="does-not-exist.mp3")
    )

    TranscriptionService(db_session, Settings(stt_provider="mock")).transcribe_call(
        call.id
    )

    db_session.refresh(call)
    assert call.processing_status == ProcessingStatus.FAILED
    transcription = CallRepository(db_session).get_latest_transcription(call.id)
    assert transcription is not None
    assert transcription.processing_status == ProcessingStatus.FAILED
    assert "not found" in (transcription.error_message or "")


def test_completed_call_is_not_transcribed_again(db_session: Session) -> None:
    call = CallRepository(db_session).create_call(
        CallCreate(
            audio_file_ref="uploads/test.mp3",
            processing_status=ProcessingStatus.COMPLETED,
        )
    )

    result = TranscriptionService(
        db_session, Settings(stt_provider="mock")
    ).transcribe_call(call.id)

    assert result is None
    assert CallRepository(db_session).get_latest_transcription(call.id) is None


def test_auto_transcription_can_be_disabled() -> None:
    assert get_call_transcriber(Settings(auto_transcribe_uploads=False)) is None
    assert get_call_transcriber(Settings(auto_transcribe_uploads=True)) is not None
