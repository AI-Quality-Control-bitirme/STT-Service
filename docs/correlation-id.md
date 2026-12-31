# Correlation ID (SCRUM-80)

One UUID follows a call from the Panel upload through STT and, later, AI evaluation. STT does not create the id. Admin Backend creates it when `POST /calls` starts the job and sends the same value here.

## Where it is accepted

`POST /calls` (`multipart/form-data`). The field is optional. A call uploaded without it is stored with `correlation_id: null` (legacy uploads and `POST /transcribe`).

| Placement | Name | Required |
|---|---|---|
| Header | `X-Correlation-ID` | no |
| Form field | `correlation_id` | no |

Send either one, or both with the same UUID. If both are present and they differ, the response is `422`. A value that is not a UUID is `422`. An empty form field is treated as omitted.

Every other endpoint uses the `X-Correlation-ID` header only for the log lines of that request.

## Where it is returned

| Endpoint | Field |
|---|---|
| `POST /calls` response (`201`) | `correlation_id` |
| `GET /calls/{id}` | `correlation_id` |
| `GET /calls` | `correlation_id` on each call |
| `GET /calls/{id}/transcript` (`200`) | `correlation_id` |
| `GET /calls/{id}/transcript` (`409` detail) | `correlation_id` |

When the upload did not supply an id, these fields are `null`.

## Logs

STT log lines include `correlation_id=<uuid>` or `correlation_id=-` when the call has none. Upload and transcription log records set the field from the call row.
