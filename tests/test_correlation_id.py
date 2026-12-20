import logging
import uuid

from fastapi.testclient import TestClient

from tests.test_call_upload import MP3_BYTES, _upload

CORRELATION_HEADER = "X-Correlation-ID"


def test_form_correlation_id_is_stored_and_echoed(client: TestClient) -> None:
    correlation_id = uuid.uuid4()
    created = _upload(client, correlation_id=str(correlation_id))

    assert created.status_code == 201
    body = created.json()
    assert body["correlation_id"] == str(correlation_id)

    fetched = client.get(f"/calls/{body['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["correlation_id"] == str(correlation_id)


def test_header_correlation_id_is_stored(client: TestClient) -> None:
    correlation_id = uuid.uuid4()
    created = client.post(
        "/calls",
        files={"audio": ("call-001.mp3", MP3_BYTES, "audio/mpeg")},
        headers={CORRELATION_HEADER: str(correlation_id)},
    )

    assert created.status_code == 201
    assert created.json()["correlation_id"] == str(correlation_id)


def test_matching_header_and_form_are_accepted(client: TestClient) -> None:
    correlation_id = uuid.uuid4()
    created = client.post(
        "/calls",
        files={"audio": ("call-001.mp3", MP3_BYTES, "audio/mpeg")},
        data={"correlation_id": str(correlation_id)},
        headers={CORRELATION_HEADER: str(correlation_id)},
    )

    assert created.status_code == 201
    assert created.json()["correlation_id"] == str(correlation_id)


def test_legacy_upload_without_correlation_id_is_null(client: TestClient) -> None:
    created = _upload(client)
    assert created.status_code == 201
    body = created.json()
    assert body["correlation_id"] is None

    fetched = client.get(f"/calls/{body['id']}")
    assert fetched.json()["correlation_id"] is None

    pending = client.get(f"/calls/{body['id']}/transcript")
    assert pending.status_code == 409
    assert pending.json()["detail"]["correlation_id"] is None


def test_transcript_echoes_correlation_id(client: TestClient) -> None:
    correlation_id = uuid.uuid4()
    call_id = _upload(client, correlation_id=str(correlation_id)).json()["id"]
    saved = client.post(
        f"/calls/{call_id}/transcriptions",
        json={"transcript_text": "Merhaba.", "language": "tr"},
    )
    assert saved.status_code == 201

    transcript = client.get(f"/calls/{call_id}/transcript")
    assert transcript.status_code == 200
    assert transcript.json()["correlation_id"] == str(correlation_id)
    assert transcript.json()["transcript_text"] == "Merhaba."


def test_mismatched_header_and_form_are_rejected(client: TestClient) -> None:
    response = client.post(
        "/calls",
        files={"audio": ("call-001.mp3", MP3_BYTES, "audio/mpeg")},
        data={"correlation_id": str(uuid.uuid4())},
        headers={CORRELATION_HEADER: str(uuid.uuid4())},
    )
    assert response.status_code == 422


def test_invalid_correlation_id_is_rejected(client: TestClient) -> None:
    response = _upload(client, correlation_id="not-a-uuid")
    assert response.status_code == 422


def test_upload_log_carries_correlation_id(client: TestClient, caplog) -> None:
    correlation_id = uuid.uuid4()
    with caplog.at_level(logging.INFO):
        created = _upload(client, correlation_id=str(correlation_id))

    assert created.status_code == 201
    matched = [
        record
        for record in caplog.records
        if getattr(record, "correlation_id", None) == str(correlation_id)
    ]
    assert matched
