#!/usr/bin/env bash
# Run from the project root. The optional AutoDL poweroff applies only when explicitly enabled.
set -euo pipefail
root="${MEETWISE_RUNTIME:-/root/autodl-tmp/meetwise-runtime}"
export PATH="$root/venv/bin:$PATH" MEETWISE_MODE=local PYTHONUNBUFFERED=1
dest="${1:-evidence/gpu}"
mkdir -p "$dest"
job_token="$(date +%s)-$$"
watch_power() {
  nohup bash -c 'sleep "$1"; if test "$(cat "$2" 2>/dev/null)" = "$3"; then /usr/bin/shutdown; fi' \
    bash "$1" "$root/current_gpu_job" "$job_token" </dev/null >>"$dest/poweroff.log" 2>&1 &
}
if test "${MEETWISE_AUTODL_POWEROFF:-no}" = yes; then
  echo "$job_token" > "$root/current_gpu_job"
  watch_power 2700
fi
cleanup() {
  rc=$?
  if test -n "${server_pid:-}"; then kill "$server_pid" 2>/dev/null || true; fi
  if test -n "${telemetry_pid:-}"; then kill "$telemetry_pid" 2>/dev/null || true; fi
  echo "$rc" > "$dest/job.exit"
  if test "${MEETWISE_AUTODL_POWEROFF:-no}" = yes && test -x /usr/bin/shutdown; then
    # Brief transfer window for the controlling workstation. Result files also persist on disk.
    watch_power 120
  fi
}
trap cleanup EXIT
date -u +%FT%TZ > "$dest/started_utc.txt"
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv > "$dest/gpu.csv"
nvidia-smi --query-gpu=timestamp,memory.used,utilization.gpu --format=csv -l 5 > "$dest/telemetry.csv" 2>/dev/null &
telemetry_pid=$!
cp "$root/runtime-freeze.txt" "$dest/runtime-freeze.txt"
cp "$root/Qwen3-14B-AWQ/verified_manifest.json" "$dest/model-manifest.json"
if test "${MEETWISE_EXISTING_SERVER:-no}" != yes; then
  bash deploy/serve_gpu.sh > "$dest/server.log" 2>&1 &
  server_pid=$!
fi
for i in $(seq 1 120); do
  if curl -fsS --max-time 2 http://127.0.0.1:8190/health >/dev/null 2>&1; then break; fi
  if test -n "${server_pid:-}"; then kill -0 "$server_pid" || { tail -30 "$dest/server.log"; exit 1; }; fi
  sleep 3
done
curl -fsS --max-time 5 http://127.0.0.1:8190/v1/models > "$dest/served-models.json"
python - > "$dest/warmup.json" <<'PY'
import json
from meetwise.inference import InferenceAgent
from meetwise.language import mock_backend, validate_slots
router=InferenceAgent.from_env(mock_backend)
text="Schedule a short meeting."
try:
    value,trace=router.call("extract_intent",{"text":text},lambda v:validate_slots(v,text,just_intent=True),timeout=120,tokens=64)
    print(json.dumps({"value":value,"trace":trace}))
finally:
    router.close()
PY
python -B -m meetwise --demo > "$dest/demo.jsonl"
python - "$dest/demo.jsonl" <<'PY'
import json,sys
rows=[json.loads(line) for line in open(sys.argv[1])]
print("Real demo:", [row["status"] for row in rows], flush=True)
if [row["status"] for row in rows] != ["needs_information","infeasible_proven","feasible"]:
    raise SystemExit("GPU demo did not pass; inspect its recorded validation outcomes")
PY
python -B -m experiments.http_smoke --out "$dest/live_http.json"
python -B -m experiments.bench quality --mode local --split heldout --out "$dest/quality"
python -B -m experiments.dialogues --mode local --out "$dest/clarification"
python -B -m experiments.bench load --mode local --out "$dest/burst" --levels 1,10,30,100 --repeats 3 --requests 12 --deadline 12
python -B -m experiments.bench load --mode local --out "$dest/sustained" --levels 10 --repeats 3 --requests 30 --arrival sustained --rate 3 --deadline 12
python -B -m experiments.bench load --mode local --out "$dest/tight_deadline" --levels 30,100 --repeats 3 --requests 12 --deadline 2.5
mkdir -p "$dest/direct-control"
if python -B -m experiments.direct_schema_control --out "$dest/direct-control" > "$dest/direct-control/run.log" 2>&1; then
  echo 0 > "$dest/direct-control/run.exit"
else
  rc=$?
  echo "$rc" > "$dest/direct-control/run.exit"
  exit "$rc"
fi
date -u +%FT%TZ > "$dest/finished_utc.txt"

