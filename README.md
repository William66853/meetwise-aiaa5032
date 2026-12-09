# Meetwise
Meetwise is the AIAA 5032 team project for scheduling study sessions and campus meetings. Agent A reads the request and links fields to their evidence. Agent B checks room and timetable constraints and presents repair options. Agent C manages inference admission and records stage timings.

## Run locally

Use Python 3.11 or 3.12. From the repository root run these commands.

```sh
python3 -m pip install -r requirements.txt
python3 -m meetwise
```

Open http://127.0.0.1:8765/ for the planning desk. The demo timetable covers December 7–13, 2026. Try the two-evening study request, inspect the evidence, select a room, and confirm to save it to the demo calendar. The English meeting assistant and recorded GPU interaction are at http://127.0.0.1:8765/legacy.

On macOS, the two numbered launchers open the model selector and the inference monitor. For the cloud profile, set your own server-side `DEEPSEEK_API_KEY` in the launch environment. For local inference, configure a compatible Qwen endpoint. The default is `http://127.0.0.1:8190/v1`. For offline screenshot and audio recognition, install Tesseract with English and Simplified Chinese data, FFmpeg, whisper-cli and the whisper.cpp tiny model.

## Reproduce the evaluation

```sh
python3 -m pip install -r ModuleB/module_b/requirements-test.txt
python3 -m unittest discover -s tests
python3 -m unittest discover -s ModuleB/module_b
python3 -m unittest discover -s ModuleB/meeting_app
python3 -m experiments.spec_compare --out replay.json
```

The last command compares fixed and adaptive draft lengths on 60 archived outputs. The CPU replay measures verification rounds and scored positions. Historical single-GPU admission results are in [the evaluation report](evidence/gpu/RESULTS.md). The public evidence includes the synthetic test inputs, per-request results, aggregate load results and replay inputs. The original private machine snapshot is not required by the commands above.

## Source map

- [meetwise](meetwise) contains the integrated application, planner, model adapters and web UI.
- [ModuleB](ModuleB) contains the scheduling engine, independent baseline, evaluation scripts and tests.
- [contracts](contracts) defines the scheduling task passed between agents.
- [experiments](experiments) contains evaluation drivers. [evidence](evidence) holds the selected results.
- [examples/planner](examples/planner) contains a sample exam screenshot and spoken request.
- [deploy](deploy) contains setup and serving scripts for the GPU experiment environment.
