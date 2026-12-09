#!/usr/bin/env bash
set -euo pipefail
root="${MEETWISE_RUNTIME:-/root/autodl-tmp/meetwise-runtime}"
mkdir -p "$root/logs" "$root/cache"
export TMPDIR="$root/cache"
"${PYTHON_BOOTSTRAP:-/root/miniconda3/bin/python}" -m venv "$root/venv"
site_dir=$("$root/venv/bin/python" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
"${PYTHON_BOOTSTRAP:-/root/miniconda3/bin/python}" "$(dirname "$0")/reuse_cuda.py" "$site_dir"
index="${MEETWISE_PYPI:-https://mirrors.cloud.tencent.com/pypi/simple}"
if ! test -x "$root/bootstrap/bin/uv"; then
  "${PYTHON_BOOTSTRAP:-/root/miniconda3/bin/python}" -m pip install --no-cache-dir \
    -i "$index" --target "$root/bootstrap" 'uv==0.8.18'
fi
export UV_CACHE_DIR="$root/cache/uv" UV_HTTP_TIMEOUT=180 UV_CONCURRENT_DOWNLOADS=10 UV_CONCURRENT_INSTALLS=2
"$root/bootstrap/bin/uv" --native-tls pip install --python "$root/venv/bin/python" --index-url "$index" \
  'vllm==0.8.5.post1' 'transformers==4.51.3' 'huggingface-hub==0.34.4' 'numpy<2.3' 'setuptools<81'
"$root/venv/bin/python" -m pip check
"$root/venv/bin/python" -m pip list --format=freeze > "$root/runtime-freeze.txt"
