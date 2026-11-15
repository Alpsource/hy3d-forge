"""Downloads one backend's weights. Runs under *that backend's* interpreter.

It is launched by `hy3dforge fetch` the same way the job workers are: with the backend's
own python, because the backend venv is where `huggingface_hub` and `rembg` are installed
and where their cache environment is already set up. The router's venv has neither.

Only the standard library and huggingface_hub are imported, so this file is safe to run
under any of the backends' incompatible dependency stacks.

Takes one argument: a JSON file holding a list of specs, each
{"repo": str, "patterns": [str], "into": "hub"|"hy3dgen", "note": str}.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import List


def _hy3dgen_root() -> Path:
    """Where both backends' smart_load_model looks before it downloads anything."""
    return Path(os.path.expanduser(os.environ.get("HY3DGEN_MODELS", "~/.cache/hy3dgen")))


def fetch(spec: dict) -> str:
    from huggingface_hub import snapshot_download

    repo = spec["repo"]
    patterns = spec.get("patterns") or None
    kwargs = {"repo_id": repo, "allow_patterns": patterns}
    if spec.get("into") == "hy3dgen":
        # Mirrors what Hunyuan3D 2.1's loader does for its shape checkpoint: put the files
        # at the path the loader checks first, and loading never touches the network.
        kwargs["local_dir"] = str(_hy3dgen_root() / repo)
    return snapshot_download(**kwargs)


def verify(spec: dict, root: str) -> List[str]:
    """Confirm the files a pattern asked for actually arrived.

    This is not belt and braces. `smart_load_model` decides whether to download by asking
    whether the checkpoint *directory* exists, not whether it holds a checkpoint - so an
    interrupted fetch leaves a directory that stops the backend downloading the rest, and
    the failure surfaces much later as a missing file during model load. Catching it here,
    while the person who ran fetch is still watching, costs one stat per pattern.
    """
    base = Path(root)
    missing = []
    for pattern in spec.get("patterns") or ["*"]:
        if any(ch in pattern for ch in "*?["):
            if not any(base.glob(pattern)):
                missing.append(pattern)
        elif not (base / pattern).exists():
            missing.append(pattern)
    return missing


def prime_rembg() -> None:
    """Pull the background-removal model, which is not on Hugging Face.

    rembg fetches u2net.onnx from a GitHub release on first use, into $U2NET_HOME (or
    ~/.u2net). Every image job runs it, so leaving it out would make "everything is
    downloaded" false by 176 MB on the one code path nobody can avoid.
    """
    try:
        from rembg import new_session
    except Exception as error:  # the 2.1 venv does not install rembg
        print(f"    rembg not installed here, skipping u2net ({error.__class__.__name__})")
        return
    new_session("u2net")
    where = os.environ.get("U2NET_HOME") or os.path.expanduser("~/.u2net")
    print(f"    u2net ready in {where}")


def main() -> int:
    specs = json.loads(Path(sys.argv[1]).read_text())
    failed = 0
    for spec in specs:
        label = spec["repo"]
        if spec.get("patterns"):
            label += "  " + " ".join(spec["patterns"])
        print(f"--> {label}", flush=True)
        if spec.get("note"):
            print(f"    {spec['note']}", flush=True)
        try:
            where = fetch(spec)
            print(f"    into {where}", flush=True)
        except Exception as error:
            print(f"    FAILED: {error}", file=sys.stderr, flush=True)
            failed += 1
            continue

        missing = verify(spec, where)
        if missing:
            print(f"    INCOMPLETE: {', '.join(missing)} did not arrive.",
                  file=sys.stderr, flush=True)
            if spec.get("into") == "hy3dgen":
                print(f"    Run fetch again to resume. Until it completes, delete {where} "
                      f"- the backend treats that directory as proof the weights are "
                      f"already there and will not download them itself.",
                      file=sys.stderr, flush=True)
            failed += 1

    print("--> background removal (u2net)", flush=True)
    try:
        prime_rembg()
    except Exception as error:
        print(f"    FAILED: {error}", file=sys.stderr, flush=True)
        failed += 1

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
