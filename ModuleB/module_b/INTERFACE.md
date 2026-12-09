# Module B integration contract (proposed version 0.1)

This document describes the current prototype, not a contract agreed with the team. Inputs are provided as `schedule(task, context, strategy, limit_ms, max_checks)`. The CLI reads a JSON object containing `task` and `context`; see `example.json`. The trusted context must be supplied through a channel controlled by the caller, separated from untrusted natural-language input. A local JSON file is only a fixture and does not prove identity.

## Integration hooks

`upstream_bridge.receive(envelope, trusted_context)` provides a local example of an upstream gate. Its explicitly provisional `b-bridge-demo/0.1` envelope has `version`, `intent`, `unresolved_fields`, and `task`. Only `create` with an empty unresolved-fields list is forwarded to B; unsupported or unresolved requests are blocked. Trusted identity and schedule are separate arguments. This envelope is **not** the team's `scheduling_task.v0.1.0` and does not parse text, validate evidence spans, map a real A task or maintain conversation state. The team must agree and implement the actual adapter before claiming integration.

`agent_flow.SchedulingFlow` is a local single-conversation demonstration of submit → hypothetical offer → user decision → fresh B check. `submit(task, trusted_context)` returns B's result and, only after infeasibility and verified recovery, opaque offer IDs. `decide(offer_id, accepted, trusted_context)` requires an explicit boolean; acceptance assigns a new request ID and reruns B on the caller's newly supplied context, while decline does not schedule. An offer is invalidated when a new task is submitted or a decision is made. No real booking is created. The caller must authenticate the user and obtain the current trusted context; passing an old context cannot establish freshness. `agent_sessions.AgentSessions` wraps the flow with a lock, bounded capacity and expiring in-memory sessions. The local demo exposes these through `/api/agent/start` and `/api/agent/decision`. Sessions are non-durable, shared only within one process, and not connected to actual A/C modules. This is a local demonstration without production authentication.

`agent_policy.next_action(result, recovery=None)` is a provisional deterministic coordinator policy. It maps B's typed result to `present_candidates`, `request_clarification`, `stop_permission_denied`, `refresh_trusted_context`, `offer_adjustment`, `report_infeasible`, `report_timeout`, or `report_error`. A feasible response must contain candidates and an infeasibility claim must include a complete search and no candidates, or the policy reports an error. These checks do not independently revalidate the candidates. The caller must supply only recovery output produced by B's own checked recovery function; no action applies a change. The policy is stateless: the integrating coordinator remains responsible for trusted inputs, user consent, revisions, retries and resubmission. This is a demonstration of tool-guided decision logic, not a claim that actual A and C have been integrated.

`integration.run_module_b(task, trusted_context, explanation_client=None, max_results=3)` is a provisional Python integration entry point. The caller passes an already structured B task and separate trusted context; it returns `scheduling` and `explanation`. This does not yet accept the team's proposed `scheduling_task.v0.1.0` directly: A's actual schema and an explicit adapter still need to be agreed. The web endpoint `/api/schedule` exposes a separate fixture-backed demonstration of A/coordinator-to-B communication.

The optional C hook receives a deep copy of the result and may return a list of evidence indices; B then returns the corresponding original checked evidence. An invalid response or exception yields `explanation.status = unavailable` without changing the scheduling result. With no client it returns `not_requested`. This is a deliberately narrow provisional interface, not the real C transport, timeout/retry policy or natural-language service. The caller must enforce C's deadline; arbitrary generated prose is not accepted as verified. No model backend is connected.

`integration.IdempotentScheduler` optionally caches results within one process using request ID and a hash of the full task, trusted context and max_results. An exact retry returns a copy of the cached result; changed inputs with the same ID produce `needs_information` / `request_id_reused`. Cache capacity rejects new requests rather than evicting existing IDs. The cache resets on restart, is not distributed or durable, and caches timeouts as well as successful results; a retry with a different budget or revision must use a new request ID. It does not refresh identity or schedule state; the caller must obtain and supply trusted current data. It is not wired into the demo web endpoint, which generates a new ID for each submission.

`recovery.equipment_relaxation_suggestions` tests each single required-equipment removal only when the original search proves infeasible. It returns a hypothetical suggestion only when a fresh search of that relaxed problem finds a feasible candidate. This is not an automatic modification or booking; the user must accept the change and a new task must be validated against a current snapshot. Each test has its own search budget. It does not test combinations or changes to time, people or capacity. The demo UI displays this suggestion and sends a new request if the user accepts it; the demo uses a fixed synthetic snapshot.

## Request and trusted data

| Field | Required | Semantics |
|---|---|---|
| task.request_id | yes | Nonempty string for tracing; no idempotency guarantee |
| task.start, task.end | yes | Offset-aware ISO 8601 timestamps, approved half-open interval |
| task.duration_minutes | yes | Positive integer; full meeting duration |
| task.slot_minutes | no | Positive integer, defaults to 30; grid anchored to task.start |
| task.participants | yes | Nonempty list of distinct participant IDs in context |
| task.attendees | yes | Integer at least number of required participants |
| task.equipment | yes | List of distinct equipment identifiers; empty permitted |
| task.preferred_start, preferred_room | no | Exact start and room preferences, each worth 0.5 |
| context.identity | yes | Object with nonempty id, boolean verified and list permissions; `schedule` required |
| context.snapshot_version | yes | Nonempty opaque string identifying the snapshot |
| context.stale | no | Boolean from caller; defaults to false |
| context.participants | yes | List of distinct known participant identifiers |
| context.rooms | yes | List of rooms, each with unique id, nonnegative integer capacity and equipment list |
| context.events | yes | List of events, each with start, end, room and participant IDs |
| context.working_windows | yes | Nonempty list of start/end timestamp pairs |

All time intervals are half-open and normalized to UTC. Event rooms and participants must be known. The full event must fit within one working window; adjacent windows are not merged. There is no recurrence or daylight-saving rule engine. An empty room list describes an empty search domain. The prototype trusts that event and participant lists are complete; callers must reject incomplete snapshots before calling it.

## Response and guarantees

Every response has `request_id`, `snapshot_version`, `status`, `candidates`, `evidence`, `optimal` and `elapsed_ms`. Completed or interrupted searches also include `checked` and `search_complete`. Each candidate includes `start`, `end`, `room`, and `score`. `max_results` requests 1–100 candidates (default 1). In ranked mode completed results are ordered by score, then start and room ID; `optimal` indicates a completed top-k search on the defined grid, not merely that a partial timeout result happens to be good. Baseline returns chronological options and makes no optimality claim. On timeout, any returned partial candidates have passed hard checks, but the requested list may be incomplete.

| Status | Meaning | Caller action |
|---|---|---|
| needs_information | Missing, invalid, stale, unverified or unauthorized input; evidence identifies the issue | Correct input or obtain permission; do not treat as infeasible |
| feasible | One candidate passed checks against the supplied snapshot | Display suggestion; do not book without independent revalidation |
| infeasible_proven | All candidates on the specified finite grid were checked with no feasible result | Review the domain and observed failure evidence |
| timeout | Budget or grid-size limit interrupted generation or search | Retry with a revised budget/domain; no infeasibility claim |
| system_error | Unexpected implementation error | Investigate; do not interpret as infeasibility |

Evidence reports observed rule/resource failures and one example, not a minimal conflict set. `elapsed_ms` is diagnostic, nondeterministic and may exceed the target budget because Python sorting and checks are not preemptible. The `max_checks` budget counts candidate validations, not generation. There is no cache, write action, external explanation service or booking API. For a future C interface, pass only checked evidence and label model-generated prose as unverified unless separately validated; do not allow generated text to change the decision.
