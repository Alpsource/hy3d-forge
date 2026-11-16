"""Self-hosted image-to-3D service routing jobs across Hunyuan3D backends."""

import sys

__version__ = "1.2.0"

# Minimum supported interpreter. pyproject's requires-python stops pip from installing on
# anything older, but it says nothing about running from a source checkout - and there the
# failure is a confusing ImportError from some dependency rather than a sentence naming the
# cause. This is the first code any entry point runs, so it is the place to say it plainly.
MIN_PYTHON = (3, 10)

if sys.version_info < MIN_PYTHON:
    raise SystemExit(
        f"hy3dforge needs Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer; this is "
        f"{sys.version.split()[0]} at {sys.executable}.\n"
        "Create the virtualenv with a newer interpreter, for example "
        "`python3.10 -m venv env`."
    )
