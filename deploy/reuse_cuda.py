"""Seed an empty venv with the image's CUDA 12.4 wheels before dependency resolution."""

import importlib.metadata as meta
import os
from pathlib import Path
import shutil
import sys

target = Path(sys.argv[1])
marker = target / ".meetwise-cu124-seeded"
if marker.exists() or (target / "nvidia").exists() and not (target / ".meetwise-seeding").exists():
    sys.exit(0)
try:
    if meta.version("nvidia-cuda-runtime-cu12") != "12.4.127":
        sys.exit(0)
except meta.PackageNotFoundError:
    sys.exit(0)
(target / ".meetwise-seeding").touch()
for dist in meta.distributions():
    if not dist.metadata["Name"].lower().startswith("nvidia-"):
        continue
    for rel in dist.files or []:
        if ".." in rel.parts or rel.is_absolute() or "__pycache__" in rel.parts:
            continue
        src = Path(dist.locate_file(rel))
        dst = target / rel
        if not src.is_file():
            continue
        if dst.exists() and dst.stat().st_size == src.stat().st_size:
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        temp = dst.with_name(dst.name + ".copying")
        shutil.copy2(src, temp)
        os.replace(temp, dst)
    print("Reused", dist.metadata["Name"], dist.version, flush=True)
marker.touch()
(target / ".meetwise-seeding").unlink()
