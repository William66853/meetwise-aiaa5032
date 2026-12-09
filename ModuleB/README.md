# AIAA5032 Project — File Guide

This workspace contains the supplied course and proposal documents, the Module B scheduling prototype, and the local Meetwise demonstration. The implementation uses synthetic data and does not make real bookings. Modules A and C are not yet connected.

## Starting the demo

1. Run `meeting_app/start.bat` on this computer, or run `python meeting_app/server.py` from the project folder.
2. Open <http://127.0.0.1:8765/>. Keep the server window open.
3. The demo snapshot covers December 1, 2026, Asia/Shanghai. See `meeting_app/README.md` for a recovery scenario and integration details.

## Directory map

```text
Project/
├── AIAA5032_Course_Project_Requirements.pdf  Course requirements
├── AIAA5032_Proposal.pdf                     Individual Module B proposal
├── Group_Project_Proposal.docx               Team proposal (workspace copy)
├── proposal.docx                             Existing proposal document
├── B_Module_Proposal_Template_zh.docx        Existing proposal template
├── meeting_app/                              Web demo and local server
│   ├── start.bat, server.py, index.html      Startup, backend and page
│   ├── app.js, style.css                     Front-end behavior and styling
│   ├── test_app.py                           HTTP integration tests
│   └── README.md                             Run instructions and A/B/C endpoints
└── module_b/                                 Individual Module B work
    ├── scheduler.py                          Constraint checks and search
    ├── recovery.py, agent_policy.py           Recovery and next-action policy
    ├── agent_flow.py                         Local user-confirmation demo flow
    ├── integration.py, upstream_bridge.py    Provisional integration hooks
    ├── cli.py                                Command line entry point
    ├── example.json, *.schema.json           Synthetic input and interface schemas
    ├── evaluate*.py, stress_evaluate.py      Reproducible experiment runners
    ├── evaluation_checks.py                  Independent result assessment
    ├── results/                              Per-case experiment CSV files
    ├── test_*.py                             Automated tests
    ├── INTERFACE.md, README.md               Contracts and technical instructions
    ├── requirements-test.txt                 Schema-validation test dependency
    ├── vendor/                               Locally installed test dependencies
    └── __pycache__/                          Python-generated cache
```

The original documents remain in the project root so existing references continue to work. Source code, schemas and tests remain together because the scripts currently import them by path. `vendor/` is for test dependencies and can be recreated from `requirements-test.txt`; it includes platform-specific components. The website itself uses the Python standard library. `__pycache__` folders are generated automatically.

## Tests and experiments

Run from the project directory:

```text
python -m unittest discover -s module_b -v
python -m unittest discover -s meeting_app -v
python module_b/evaluate.py
python module_b/stress_evaluate.py
python module_b/evaluate_scenarios.py
```

The web test opens a local loopback port. Experiment scripts write CSV files into `module_b/results/` and may overwrite files with the same names. The results and report describe synthetic experiments; they do not demonstrate real A/C integration or production reliability.
