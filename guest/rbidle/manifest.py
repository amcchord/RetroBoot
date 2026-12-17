"""Record the built RetroBoot Idle extension version for image staging."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "apps"))
from rbapps.resfork import parse_resource_fork  # noqa: E402


def make_manifest(build: Path) -> dict:
    tree = build / "tree"
    fork = tree / "rsrc" / "RetroBoot Idle"
    resources = parse_resource_fork(fork.read_bytes())
    version = next(data for kind, num, _, _, data in resources if (kind, num) == ("vers", 1))
    files = [build / "RetroBootIdle.bin", tree / "manifest.json", tree / "data" / fork.name, fork]
    return {
        "version": 1,
        "init_version": int.from_bytes(version[:2], "big"),
        "source": {
            "path": "guest/rbidle",
            "files_sha256": {name: hashlib.sha256((HERE / name).read_bytes()).hexdigest()
                             for name in ("rbidle.c", "rbidle.r", "CMakeLists.txt", "build.sh")},
        },
        "files_sha256": {path.relative_to(build).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                         for path in files},
    }


if __name__ == "__main__":
    root = Path(sys.argv[1])
    (root / "manifest.json").write_text(json.dumps(make_manifest(root), indent=2) + "\n")
