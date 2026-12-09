# Meetwise local interface

This is a local demonstration based on the three-person group proposal. The structured form calls the existing Module B scheduler using a server-owned synthetic fixture. The natural-language parser (A) and inference service (C) are not yet implemented or connected. C is a service used by A and optionally B, not a scheduling stage. No real identity, calendar, booking, or external inference provider is connected.

## Start

Use Python 3.9+ (standard library only for the app). On Windows, `meeting_app/start.bat` tries the Python launcher, Python on PATH and then the local Codex runtime. Alternatively:

```text
python meeting_app/server.py
```

Open http://127.0.0.1:8765 in a browser. Stop with Ctrl+C. If `python` is not installed or not on PATH on this computer, use the bundled interpreter:

```powershell
& 'C:\Users\123\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' meeting_app/server.py
```

The sample fixture contains four participants, three rooms, two confirmed events, and working hours 08:00–18:00 Asia/Shanghai on 2026-12-01 only. The fixed verified identity is a test fixture. The browser cannot choose the trusted identity or submit its own calendar snapshot. A 30-minute start grid is anchored at the selected earliest start. An optional preferred time is an exact start match; preferred room is an exact room match. Each contributes 0.5 of the score. Required equipment is a hard constraint. This demo does not support equipment as a soft preference, recurrence, bookings, directory ambiguity, or clarification.

If an exhaustive search finds no option, the app can test removing a single required equipment item. A suggestion is shown only if the relaxed problem is feasible on the same snapshot. Accepting it changes the form and submits a new request for fresh validation; it does not book anything. For a reproducible example, select Prof. Li, 14:00–15:00, 60 minutes and video equipment: the video room is occupied, but removing the video requirement opens another room. Recovery performs a separate original search and a separate bounded search per relaxed item, so the overall response does not have a strict one-second deadline.

## Integration endpoints

| Endpoint | Status and contract |
|---|---|
| `GET /api/context` | Read-only synthetic participant, room and event data for display; no credentials. |
| `POST /api/schedule` | Accepts the structured B task fields and calls B with trusted server-side context. Returns B's five-status JSON, up to three candidates, and a provisional `next_action` from a deterministic coordinator policy. A new request ID is generated for each invocation; this does not implement retry idempotency. |
| `POST /api/agent/start` | Starts a provisional B interaction using a structured task; returns an expiring session ID only if a checked suggestion requires a decision. |
| `POST /api/agent/decision` | Takes `session_id`, `offer_id`, and boolean `accepted`. Acceptance consumes the offer and reruns B against the server fixture; decline consumes the offer without rescheduling. |
| `POST /api/module-a` | Placeholder: HTTP 501 with `not_connected`. A's owner must supply the versioned task/clarification/error contract and adapter. No natural-language text is parsed by this demo. |
| `POST /api/module-c` | Placeholder: HTTP 501 with `not_connected`. C's owner must provide the service request/response contract, routing, bounded recovery and measurements. B's deterministic result must remain available if C fails. |

The endpoint names are provisional integration points, not a claim of agreement with the other members. In particular, the group proposal calls for a `scheduling_task.v0.1.0` task with revisions and evidence; the existing B prototype uses a different flat structure. An explicit validated adapter and shared schema are still needed before integrating real A. Do not silently fill unresolved people, hard/soft distinctions, date context or unsupported intents. C should only receive the data allowed by the agreed interface, and cannot change B's verdict. Authentication is a synthetic fixture, not production authorization.

The Module A request area sends a provisional text payload to `/api/module-a`; it does not populate the B form. The Module C workspace sends a provisional task type, test text and routing policy to `/api/module-c`. Both endpoints currently return HTTP 501 `not_connected`; no inference, backend selection, retry or automatic task transfer occurs. These payloads and the display of future responses must be adapted and validated against the teammates' actual interfaces before integration. Never put credentials or real sensitive information into the demo test fields.

The provisional coordinator policy selects a next action from B's typed result: present candidates, request clarification, stop on permission denial, refresh a stale snapshot, offer a verified hypothetical adjustment, report infeasibility, report timeout, or report an error. A bounded in-memory session tracks a pending offer for up to ten minutes; it is lost when the server restarts. The demo does not understand natural language, authenticate users, access a live snapshot, or implement the full group agent.

## Verification

```text
python -m unittest discover -s meeting_app -v
python -m unittest discover -s module_b -v
```

The app listens on loopback only. It is a course demonstration, not a hardened web service. Data is synthetic and no changes are persisted. The UI displays search timing and evidence returned by B, including failures encountered while searching even when another candidate is feasible; these examples are not a minimal unsatisfiable core.
