import httpx
import pytest

from app.api.deps import get_call_transcriber
from app.main import app
from app.services.stt.scribe import ScribeProvider
from app.services.transcription_service import TranscriptionService
from tests.test_upload_transcription import _upload


@pytest.mark.parametrize("upstream_status", [200, 503])
def test_diarized_transcript_is_stored_and_retrieved(
    client, db_session, monkeypatch, upstream_status
):
    def response(request):
        body = request.read()
        assert b'name="detect_speaker_roles"\r\n\r\ntrue' in body
        assert b'name="model_id"\r\n\r\nscribe_v3' in body
        assert b'name="num_speakers"' not in body
        return httpx.Response(upstream_status, json={
            "language_code": "tur",
            "text": "İyi günler. Merhaba.",
            "words": [
                {"type": "word", "text": "İyi", "start": 0, "end": 0.25, "speaker_id": "agent"},
                {"type": "spacing", "text": " "},
                {"type": "word", "text": "günler.", "start": 0.25, "end": 0.80, "speaker_id": "agent"},
                {"type": "word", "text": "Merhaba.", "start": 1.25, "end": 1.80, "speaker_id": "customer"},
            ],
        })

    provider = ScribeProvider("test-key", transport=httpx.MockTransport(response))
    monkeypatch.setattr("app.services.transcription_service.get_stt_provider", lambda _: provider)
    app.dependency_overrides[get_call_transcriber] = lambda: TranscriptionService(db_session).transcribe_call
    uploaded = _upload(client)
    assert uploaded.status_code == 201
    path = f"/calls/{uploaded.json()['id']}/transcript"
    result = client.get(path)
    if upstream_status != 200:
        assert result.status_code == 409
        assert result.json()["detail"]["processing_status"] == "failed"
        assert "503" in result.json()["detail"]["error_message"]
        return
    assert result.status_code == 200
    a, b = result.json()["segments"]
    assert (a["speaker"], a["text"], a["start_ms"], a["end_ms"]) == ("representative", "İyi günler.", 0, 800)
    assert (b["speaker"], b["start"], b["end"]) == ("customer", 1.25, 1.8)
    assert a["segment_id"] != b["segment_id"]
    assert client.get(path).json()["segments"] == [a, b]
