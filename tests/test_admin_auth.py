import logging
import uuid

from fastapi.testclient import TestClient

from app.api.admin_auth import ADMIN_API_KEY_HEADER
from app.core.request_context import CORRELATION_HEADER
from app.main import app
from tests.conftest import ADMIN_AUTH_HEADERS, TEST_ADMIN_API_KEY
from tests.test_call_upload import MP3_BYTES, _upload


def test_health_is_public_without_admin_key() -> None:
    with TestClient(app) as anonymous:
        assert anonymous.get("/health").status_code == 200


def test_unauthenticated_list_calls_is_rejected(client: TestClient) -> None:
    with TestClient(app) as anonymous:
        response = anonymous.get("/calls")
    assert response.status_code == 401
    assert response.json()["detail"] == "Admin API key required"


def test_unauthenticated_upload_is_rejected() -> None:
    with TestClient(app) as anonymous:
        response = anonymous.post(
            "/calls",
            files={"audio": ("call-001.mp3", MP3_BYTES, "audio/mpeg")},
        )
    assert response.status_code == 401


def test_wrong_admin_key_is_rejected() -> None:
    with TestClient(
        app, headers={ADMIN_API_KEY_HEADER: "wrong-key"}
    ) as bad_client:
        response = bad_client.get("/calls")
    assert response.status_code == 401


def test_authenticated_upload_and_transcript_work(client: TestClient) -> None:
    created = _upload(client, correlation_id=str(uuid.uuid4()))
    assert created.status_code == 201
    call_id = created.json()["id"]

    listed = client.get("/calls")
    assert listed.status_code == 200

    transcript = client.get(f"/calls/{call_id}/transcript")
    assert transcript.status_code == 409


def test_auth_rejection_log_includes_correlation_id(caplog) -> None:
    correlation_id = uuid.uuid4()
    with caplog.at_level(logging.WARNING):
        with TestClient(app) as anonymous:
            anonymous.get(
                "/calls",
                headers={CORRELATION_HEADER: str(correlation_id)},
            )

    matched = [
        record
        for record in caplog.records
        if "Rejected unauthenticated" in record.message
        and getattr(record, "correlation_id", None) == str(correlation_id)
    ]
    assert matched


def test_upload_rejection_log_includes_correlation_id(
    client: TestClient, caplog
) -> None:
    correlation_id = uuid.uuid4()
    with caplog.at_level(logging.WARNING):
        response = client.post(
            "/calls",
            files={"audio": ("call.wav", b"RIFF", "audio/wav")},
            data={"correlation_id": str(correlation_id)},
        )
    assert response.status_code == 415
    matched = [
        record
        for record in caplog.records
        if "Rejected call upload" in record.message
        and getattr(record, "correlation_id", None) == str(correlation_id)
    ]
    assert matched


def test_transcript_rejection_log_includes_correlation_id(
    client: TestClient, caplog
) -> None:
    correlation_id = uuid.uuid4()
    created = _upload(client, correlation_id=str(correlation_id))
    call_id = created.json()["id"]

    with caplog.at_level(logging.WARNING):
        pending = client.get(f"/calls/{call_id}/transcript")

    assert pending.status_code == 409
    matched = [
        record
        for record in caplog.records
        if "Transcript not ready" in record.message
        and getattr(record, "correlation_id", None) == str(correlation_id)
    ]
    assert matched


def test_admin_key_matches_settings_default() -> None:
    assert TEST_ADMIN_API_KEY == ADMIN_AUTH_HEADERS[ADMIN_API_KEY_HEADER]