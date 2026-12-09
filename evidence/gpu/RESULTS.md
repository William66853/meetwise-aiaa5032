# Meetwise on Qwen3-14B-AWQ

Experiments ran on **NVIDIA vGPU-32GB, 32760 MiB, 550.120**. The server used one GPU and a synthetic read-only campus timetable. Model inference, time in the queue, repairs and errors are included in client timing. The ranked scheduler checks room and participant availability on the CPU.

## How the three agents work

- **A interprets and clarifies.** It links semantic fields to quoted text and resolves times against a fixed date and time zone. It asks for missing information and passes a versioned task to B once it can be checked.
- **B searches and negotiates.** It checks the trusted schedule, ranks feasible candidates and can propose a verified change to an equipment requirement. A user decision triggers a fresh check. Qwen can select evidence for the explanation, while the scheduler determines feasibility.
- **C routes inference.** A and B share one Qwen3-14B-AWQ deployment. C observes the queue and recent service times, chooses whether to admit a call, enforces its deadline and limits repair attempts. The routing decisions themselves run in Python.

## End-to-end outcomes on all 90 requests

| System | Correct outcome and valid candidates | Correct on requests ready for scheduling¹ |
|---|---:|---:|
| Rules + first feasible | 88 / 90 | 39 / 40 |
| Three-agent system | 83 / 90 | 35 / 40 |

¹ The denominator is the set with enough information for a feasible or proven-infeasible verdict. The other requests require clarification or only ask to query or cancel. The rules baseline performed best on this fixture. The interactive case below shows where checked alternatives and an explicit user decision add value.

## Scheduling the same creation requests

| System | Correct status and valid candidates | Hard-rule violations / candidates |
|---|---:|---:|
| Rules + first feasible | 71 / 72 | 0 / 26 |
| Direct Qwen recommendation | 28 / 72 | 40 / 61 |
| Three-agent system | 65 / 72 | 0 / 50 |

The independent checker verifies time range, duration, grid, capacity, equipment, working hours and conflicts. The direct baseline receives the same synthetic context. Query and cancel requests are scored separately as interpreted intents.

## Language understanding

| System | Correct intent | Field micro-F1 |
|---|---:|---:|
| Rules + first feasible | 98.9% | 0.993 |
| Direct Qwen extraction (original prompt) | 0.0% | 0.000 |
| Three-agent system | 96.7% | 0.977 |
| Direct Qwen extraction (explicit intent values) | 66.7% | 0.845 |

The original direct-extraction prompt omitted the four intent labels required by its validator. 90 of 90 were rejected. A supplementary control named those labels and preserved the same requests, model, validation, token limit, six clients and scoring. 63 of 90 outputs then passed validation. Intent and field scores include invalid responses. Both prompts and all paired outputs are available in the direct-control directory. This comparison was added after observing the validation failures.

Fields include date, window, duration, named people, headcount and required equipment. The 90 held-out requests include 60 template cases and 30 separately worded AI-authored cases. All 90 are synthetic. The development split has 60 separate requests.

| Integrated system by source | Correct / requests |
|---|---:|
| synthetic template | 60 / 60 |
| assistant authored synthetic | 23 / 30 |

On 16 paired requests with a missing time or duration, one pass yielded 0 correct scheduling outcomes. After a scripted user reply, 14 were correct. Mean turns: 1.88.

## Checked conflict recovery

With structured gold inputs, B proved 13 cases infeasible. It offered 4 single-equipment adjustments; 4 were independently verified after acceptance and all 4 tested declines were respected.
GPU demo sequence: needs_information → infeasible_proven → feasible.
After explicit consent, B checked again and returned R201, Seminar.

## Inference routing

| Held-out operation | Semantically correct / calls |
|---|---:|
| explain | 30 / 30 |
| extract_intent | 28 / 30 |
| extract_slots | 28 / 30 |

| Arrival | Clients | Policy | Repeats | Accepted / offered | Semantically correct | Median successful req/s | Median successful P95 (s) |
|---|---:|---|---:|---:|---:|---:|---:|
| burst | 1 | adaptive | 3 | 36 / 36 | 36 | 2.10 | 0.94 |
| burst | 1 | local_first | 3 | 36 / 36 | 36 | 1.89 | 1.10 |
| burst | 10 | adaptive | 3 | 36 / 36 | 36 | 10.61 | 1.06 |
| burst | 10 | local_first | 3 | 36 / 36 | 36 | 9.49 | 1.19 |
| burst | 30 | adaptive | 3 | 90 / 90 | 90 | 14.39 | 1.92 |
| burst | 30 | local_first | 3 | 90 / 90 | 90 | 14.18 | 1.89 |
| burst | 100 | adaptive | 3 | 282 / 300 | 270 | 18.29 | 4.90 |
| burst | 100 | local_first | 3 | 300 / 300 | 288 | 20.36 | 4.60 |
| sustained | 10 | adaptive | 3 | 90 / 90 | 90 | 2.96 | 1.36 |
| sustained | 10 | local_first | 3 | 90 / 90 | 90 | 2.99 | 1.30 |
| tight_deadline | 30 | adaptive | 3 | 68 / 90 | 68 | 9.14 | 2.00 |
| tight_deadline | 30 | local_first | 3 | 85 / 90 | 85 | 11.12 | 2.13 |
| tight_deadline | 100 | adaptive | 3 | 139 / 300 | 139 | 18.29 | 2.14 |
| tight_deadline | 100 | local_first | 3 | 99 / 300 | 99 | 12.46 | 2.40 |

At 100 clients with a 12-second deadline, fixed local admission completed 300 of 300 calls and adaptive admission completed 282 of 300.
At 100 clients with a 2.5-second deadline, fixed local admission completed 99 of 300 calls and adaptive admission completed 139 of 300.

A burst is submitted to a pool capped at the stated number of clients. Sustained arrivals are paced at 3 per second. The regular deadline is 12 seconds and the predeclared tight-deadline burst uses 2.5 seconds. Each reachable setting is repeated three times. Both policies use the same local worker limit. Adaptive admission can return an early rejection when the predicted local completion would miss the deadline. An accepted inference returns a structurally valid response within the time budget. The semantic column also checks its contents against the reference answer. Each client requests one model operation.

All load outcomes: accepted = 1477, backend_unavailable = 7, deadline = 205, predicted_deadline_miss = 195.

External cloud endpoint: **not configured**. Cloud cost and local–cloud speedups require a measured cloud run.

## Failures and scope

- heldout-061 (complete): expected feasible, observed interpreted_only.
- heldout-064 (complete): expected feasible, observed needs_information.
- heldout-066 (missing_window): expected needs_information, observed interpreted_only.
- heldout-071 (complete): expected feasible, observed needs_information.
- heldout-078 (soft_equipment): expected feasible, observed needs_information.
- heldout-081 (missing_duration): expected needs_information, observed interpreted_only.
- heldout-089 (complete): expected feasible, observed needs_information.

The final scope is English creation requests on a fixed snapshot. The evaluation does not cover simultaneous bookings, student-written requests, external calendars or a production identity provider.

Raw rows are in the quality, clarification, burst, sustained and tight_deadline folders. Each load row identifies its backend, decision, attempts and elapsed time. The environment file records prompt, dataset and source hashes. The model manifest lists the verified SHA-256 of each downloaded file.

![Burst load performance](burst-performance.png)
