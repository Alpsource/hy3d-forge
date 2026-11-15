#!/usr/bin/env bash
# Put the config in place on first run, install any missing backend, then serve.
set -euo pipefail

CONFIG=${HY3DFORGE_CONFIG:-/workspace/config.yaml}

if [ ! -f "$CONFIG" ]; then
    echo "==> first run: writing $CONFIG"
    cp /opt/hy3dforge/config.docker.yaml "$CONFIG"
    echo "    Edit it on the host (it is in the mounted volume) if your card is not 24 GiB."
fi

if [ ! -c /dev/nvidiactl ] && ! command -v nvidia-smi >/dev/null; then
    cat >&2 <<'MSG'
No NVIDIA device is visible inside the container.

  Linux    install the NVIDIA Container Toolkit, then run with `--gpus all`
           (docker-compose does this through the `deploy.resources` block).
  Windows  Docker Desktop with the WSL2 backend and a current NVIDIA driver.
  macOS    not possible - there is no CUDA on Apple silicon and Docker cannot
           pass a GPU through. Run the backend on a Linux or Windows machine
           and point the Unity client at it over the network.
MSG
    exit 1
fi

case "${1:-serve}" in
    serve)
        # Only touch setup when a backend is actually missing. Running it on every start
        # would make an ordinary restart depend on setup's exit code, and `up` after a
        # reboot would fail for a reason that has nothing to do with serving.
        missing=$(python - "$CONFIG" <<'PY'
import pathlib, sys, yaml
cfg = yaml.safe_load(pathlib.Path(sys.argv[1]).read_text()) or {}
print(" ".join(b["name"] for b in cfg.get("backends", [])
                if not pathlib.Path(b["python"]).exists()))
PY
)
        if [ -n "$missing" ]; then
            if [ "${HY3DFORGE_ACCEPT_LICENSES:-0}" = "1" ]; then
                # Makes `docker compose up` on a fresh volume the whole install.
                hy3dforge setup --config "$CONFIG" --accept-licenses
            else
                cat >&2 <<MSG
These backends are not installed yet: $missing

They are third-party repositories under their own licences, and those have to be
accepted by a person rather than by a container starting up. Either:

    docker compose run --rm hy3dforge setup        # shows each licence, asks

or, if you have already read them, set HY3DFORGE_ACCEPT_LICENSES=1 in your
environment or in compose.yaml and start again.
MSG
                exit 2
            fi
        fi
        exec hy3dforge serve --config "$CONFIG"
        ;;

    setup)
        shift
        exec hy3dforge setup --config "$CONFIG" "$@"
        ;;
    fetch)
        shift
        exec hy3dforge fetch --config "$CONFIG" "$@"
        ;;
    shell)
        exec /bin/bash
        ;;
    *)
        exec hy3dforge "$@"
        ;;
esac
