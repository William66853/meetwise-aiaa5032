"""Fetch and verify the official Qwen checkpoint on the persistent data disk."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

MODEL = "Qwen/Qwen3-14B-AWQ"
BASE = f"https://www.modelscope.cn/api/v1/models/{MODEL}/repo"


def readable_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run(destination, manifest_path=None):
    destination.mkdir(parents=True, exist_ok=True)
    if manifest_path:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        with urlopen(BASE + "/files?Revision=master&Recursive=true", timeout=45) as response:
            files = json.load(response)["Data"]["Files"]
        manifest = [
            {"file": f["Path"], "bytes": f["Size"], "sha256": f["Sha256"], "revision": f["Revision"]}
            for f in files
            if f["Type"] == "blob" and not f["Path"].startswith(".") and "/" not in f["Path"]
        ]
    for item in manifest:
        name = item["file"]
        if Path(name).name != name or name.startswith(".") or "\\" in name:
            raise ValueError("Expected a file in the checkpoint root")
        path = destination / name
        size, digest = item["bytes"], item["sha256"]
        if not (path.exists() and path.stat().st_size == size and readable_digest(path) == digest):
            url = BASE + "?" + urlencode({"Revision": item["revision"], "FilePath": name})
            partial = path.with_suffix(path.suffix + ".part")
            if partial.is_file() and partial.stat().st_size >= size:
                if partial.stat().st_size == size and readable_digest(partial) == digest:
                    partial.replace(path)
                    print("Verified", name, size, flush=True)
                    continue
                partial.unlink()
            subprocess.run(
                [
                    "curl",
                    "-fsSL",
                    "--connect-timeout",
                    "20",
                    "--retry",
                    "5",
                    "--retry-all-errors",
                    "--speed-limit",
                    "4096",
                    "--speed-time",
                    "90",
                    "-C",
                    "-",
                    "-o",
                    str(partial),
                    url,
                ],
                check=True,
            )
            if partial.stat().st_size != size or readable_digest(partial) != digest:
                partial.unlink()
                raise ValueError(f"Size or SHA-256 mismatch for {name}")
            partial.replace(path)
        print("Verified", name, size, flush=True)
    index = json.loads((destination / "model.safetensors.index.json").read_text(encoding="utf-8"))
    assert set(index["weight_map"].values()).issubset({entry["file"] for entry in manifest})
    (destination / "verified_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", type=Path)
    parser.add_argument("--manifest", type=Path, help="Use the exact recorded file revisions and SHA-256 values")
    args = parser.parse_args()
    run(args.destination, args.manifest)
