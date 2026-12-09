#!/usr/bin/env bash
set -euo pipefail
root="${MEETWISE_RUNTIME:-/root/autodl-tmp/meetwise-runtime}"
test -s "$root/Qwen3-14B-AWQ/verified_manifest.json"
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv
export VLLM_USE_FLASHINFER_SAMPLER=0
export HF_HUB_OFFLINE=1
export CUDA_HOME="${CUDA_HOME:-/usr/local/cuda}"
export PATH="$root/venv/bin:$CUDA_HOME/bin:$PATH"
exec "$root/venv/bin/vllm" serve "$root/Qwen3-14B-AWQ" --host 127.0.0.1 \
  --port "${MEETWISE_PORT:-8190}" --served-model-name qwen3-14b-awq \
  --max-model-len 3072 --max-num-seqs 16 --max-num-batched-tokens 4096 \
  --gpu-memory-utilization 0.85 --dtype half --enforce-eager --generation-config vllm
