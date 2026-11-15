"""`hy3dforge fetch`: download the model weights before the first job needs them.

Neither backend downloads anything at install time - weights arrive the first time a
pipeline is loaded. That is a reasonable default for a library and a poor one for a
service: the first generation appears to hang for twenty minutes while fifteen gigabytes
come down, usually in front of whoever is being shown the thing for the first time.

So this runs the downloads deliberately, with progress on screen, as a step you can do
the evening before. It is optional - skipping it costs time, not correctness - and safe
to repeat, because every download resumes and already-complete files are left alone.

The work happens inside each backend's own virtualenv, for the same reason jobs do: that
is where huggingface_hub and rembg live, and where the cache locations are configured.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Iterable, List, Optional

from .config import BackendConfig, Settings

logger = logging.getLogger(__name__)

WORKER = Path(__file__).with_name("_fetch_worker.py")


def _selected(settings: Settings, only: Optional[Iterable[str]]) -> List[BackendConfig]:
    wanted = set(only) if only else None
    return [b for b in settings.backends if wanted is None or b.name in wanted]


def fetch_backend(backend: BackendConfig, include_optional: bool = False) -> int:
    """Download one backend's declared weights. Returns a process exit code."""
    specs = [s.model_dump() for s in backend.models
             if include_optional or not s.optional]
    skipped = [s for s in backend.models if s.optional and not include_optional]

    if not specs:
        logger.info("%s: no models declared in config.yaml, nothing to fetch. The "
                    "shipped config.example.yaml declares them per backend; a config "
                    "written before `fetch` existed will not have the block.",
                    backend.name)
        return 0
    if not backend.python.exists():
        logger.error("%s: no virtualenv at %s. Run `hy3dforge setup` first - the "
                     "download needs the backend's own huggingface_hub.",
                     backend.name, backend.python)
        return 1

    for spec in skipped:
        logger.info("%s: skipping optional %s (pass --with-optional to include it)",
                    backend.name, spec.repo)

    with tempfile.TemporaryDirectory() as workdir:
        manifest = Path(workdir) / "models.json"
        manifest.write_text(json.dumps(specs))
        # Same two precautions as a job worker: the backend's interpreter, and no
        # inherited PYTHONPATH leaking foreign site-packages into its virtualenv.
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        # Output is not captured. These downloads take tens of minutes, and a progress
        # bar nobody can see is indistinguishable from a hang.
        result = subprocess.run(
            [str(backend.python), str(WORKER), str(manifest)],
            cwd=str(backend.repo_path) if backend.repo_path.exists() else None,
            env=env,
        )
    return result.returncode


def fetch(settings: Settings, only: Optional[Iterable[str]] = None,
          include_optional: bool = False) -> int:
    """Download every selected backend's weights. Returns a process exit code."""
    selected = _selected(settings, only)
    if only:
        unknown = set(only) - {b.name for b in settings.backends}
        if unknown:
            logger.error("unknown backend(s): %s", ", ".join(sorted(unknown)))
            return 2
    if not selected:
        logger.error("no backends selected")
        return 2

    failures = []
    for backend in selected:
        logger.info("--- %s ---", backend.name)
        if fetch_backend(backend, include_optional) != 0:
            failures.append(backend.name)

    if failures:
        logger.error("fetch failed for: %s. Run it again - downloads resume. Anything "
                     "still missing is fetched on first use, unless a line above says "
                     "a directory has to be deleted first.", ", ".join(failures))
        return 1
    logger.info("weights are in place; the first job will not have to download them")
    return 0
