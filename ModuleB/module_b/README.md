# Module B: permission-aware scheduling prototype

This independent prototype proposes one room and start time against a fixed synthetic snapshot. It does not book or modify anything. It uses only the Python standard library. It is a prototype interface for Module A, not the team's agreed integration contract.

Run with Python 3.9 or newer:

```text
python module_b/cli.py module_b/example.json
python -m pip install -r module_b/requirements-test.txt
python -m unittest discover -s module_b -v
python module_b/evaluate.py
python module_b/stress_evaluate.py
python module_b/evaluate_scenarios.py
```

The input JSON contains `task` and `context` objects; see the example. The caller must supply context through a trusted channel. A JSON file alone does not authenticate its contents. The prototype accepts explicitly offset ISO timestamps, converts them to UTC, and considers starts anchored at `task.start` in `slot_minutes` steps. The whole event must fit in a trusted working window and requested interval. Intervals are half-open. Participants are required; room capacity uses `attendees`. Confirmed events identify affected participants and room. A stale flag rejects the snapshot, but freshness must be established by the caller.

`ranked` orders candidates by an equal-weight sum of exact preferred start and preferred room matches. Missing preferences contribute zero. It returns the best feasible candidates on the finite grid; `first` uses chronological input room order, with the same constraints. Both return one by default; `--max-results 3` requests up to three. Infeasibility is asserted only after complete enumeration. A timeout can include partial validated candidates but is not an infeasibility claim or a completed top-k search. Evidence is a set of observed rule/resource failures with examples, not a minimal unsatisfiable core or proof that one individual constraint alone caused infeasibility.

Status values are `needs_information`, `feasible`, `infeasible_proven`, `timeout`, `system_error`. Permission denial is reported as `needs_information` with `permission_denied` evidence, preserving the proposed five-status vocabulary. Optional Python helpers implement a bounded, in-memory exact-retry cache and separately rechecked single-equipment relaxation suggestions. Recovery is connected to the demo web endpoint; the retry cache is not. There is no identity provider, live snapshot revalidation, actual explanation service, recurrence, or production security. Candidate generation and event checks cooperatively check the time budget and the materialized grid is capped at 100,000 options; validation, sorting, and individual operations are not preemptible, so the limit is not a strict wall-clock guarantee. The proposal's conflicting descriptions of Module C failure are resolved by leaving C unimplemented rather than asserting an integration. See `INTERFACE.md` for limitations.

`input.schema.json` and `output.schema.json` are proposed JSON Schema 2020-12 contracts. The schemas and representative valid/invalid exchanges are checked by `test_contract.py` using the independent `jsonschema` package. They describe structural shape; semantic cross-field rules (such as interval ordering and resource existence) are checked in the scheduler. Schema validation is not invoked by the CLI. The schema uses a narrower timestamp format than Python's general ISO parser. The separate interface document records the complete behavioral contract.

The experiment is synthetic and limited: 300 cases per seed with one participant, two rooms, fixed one-hour duration and a single working window. An independently coded small-grid oracle checks feasibility and optimal score for this distribution. Scores, execution time and checked candidates are saved to `results/evaluation_results.csv`; additional seed runs are in `results/evaluation_seed_*.csv`. Run another draw with `python module_b/evaluate.py --seed 11 --cases 300 --output results/evaluation_seed_11.csv`. Timings depend on the machine. Results are not evidence of production reliability, explanation quality, security, or successful team integration.

The updated evaluation checks status, candidate validity and score separately. The earlier checker could mistake timeout without a candidate for a correct infeasible result. `results/evaluation_verified_*.csv` contains stricter reruns for seeds 5032, 11, 29 and 47; the earlier CSV files are retained for provenance. All four reruns reproduced their earlier aggregate score and validity results.

`stress_evaluate.py` uses a second synthetic generator (seed 8327; 300 cases) varying one to five participants, one to six rooms, zero to twelve events and durations of 30–90 minutes. A separate minute-based oracle checks the status and exact top three. Raw results are in `results/stress_results.csv`. It is still a small simulated workload, not a real-world stress or latency benchmark.

`evaluate_scenarios.py` runs 11 manually specified acceptance scenarios for statuses, expected evidence rule presence, next actions and one equipment recovery. Results are in `results/scenario_acceptance.csv`. These cases are constructed by the implementer and do not constitute an independent human evaluation or a comprehensive explanation-quality score.
