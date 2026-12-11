# Running hy3dforge in Docker

The container removes the fiddly part of the native install - the CUDA toolchain, the
Python version, the per-backend virtualenvs - but it cannot remove the hardware
requirement.

## What works where

| Host | Supported | How |
| --- | --- | --- |
| **Linux + NVIDIA** | Yes | Install the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html), then the commands below. |
| **Windows + NVIDIA** | Yes | Docker Desktop with the WSL2 backend and a current NVIDIA driver. CUDA is passed through to WSL2; nothing extra to install inside it. |
| **macOS** | **No** | Apple silicon has no CUDA, and Docker cannot pass a GPU through on any Mac. |
| **No NVIDIA GPU** | No | Shape generation would run on the CPU, about 31x slower, but texturing cannot - the rasterizer is a CUDA extension - and no CPU backend is wired up. See [Running without an NVIDIA GPU](../README.md#running-without-an-nvidia-gpu). |

A Mac is not shut out of the workflow - only out of hosting the backend. Run the backend on
a Linux or Windows machine, publish the port on your LAN, and point the Unity client at it.
That is also the better arrangement for a team: one GPU box, everyone else's Unity pointed
at the same URL.

Minimum **16 GB of VRAM** for Hunyuan3D 2.0, **22 GB** for the 2.1 PBR backend. A card
smaller than 16 GB cannot run either.

## Install

Installing Docker itself - the NVIDIA driver, WSL2 and Docker Desktop on Windows, Docker
Engine and the NVIDIA Container Toolkit on Linux - is step by step in the main
[README](../README.md#install). This page assumes `docker run --rm --gpus all
nvidia/cuda:12.6.3-base-ubuntu22.04 nvidia-smi` already prints your card.

```bash
git clone https://github.com/Alpsource/hy3d-forge
cd hy3d-forge

# Build the image (~8 GB, a few minutes).
docker compose -f docker/compose.yaml build

# Install the backends. Shows each one's licence and asks you to accept it, then clones
# the repository and builds its virtualenv. Allow most of an hour.
docker compose -f docker/compose.yaml run --rm hy3dforge setup

# Download the weights now rather than during the first generation. Optional, ~15 GB,
# resumable; add --with-optional for the 14.5 GB text-to-image model.
docker compose -f docker/compose.yaml run --rm hy3dforge fetch

# Serve.
docker compose -f docker/compose.yaml up -d
```

Check it:

```bash
curl http://127.0.0.1:8070/health
# {"status":"ok","version":"1.2.0"}
```

Then set the Unity client's **URL** to `http://127.0.0.1:8070`.

Only one backend is needed. To skip the 22 GB PBR one:

```bash
docker compose -f docker/compose.yaml run --rm hy3dforge setup --backend hy3d2
```

## What lives where

Everything that must survive a rebuild is in the `hy3dforge-workspace` volume:

| Path in the container | What | Rough size |
| --- | --- | --- |
| `/workspace/config.yaml` | Your config. Written on first run, never overwritten after. | - |
| `/workspace/backends/` | The cloned backends and their virtualenvs. | 8 GB each |
| `/workspace/cache/` | Model weights, by `fetch` or on first generation. | 20-35 GB |
| `/workspace/artifacts/` | Generated meshes, swept by the retention policy. | up to `max_total_gib` |

`docker volume inspect hy3dforge_hy3dforge-workspace` prints the host path. Editing
`config.yaml` there and restarting is how you change settings - **set `gpu_total_gib` to
your card's real VRAM**, because backend selection trusts that number and an optimistic
value picks a backend that cannot fit.

## Exposing it to other machines

`compose.yaml` publishes to `127.0.0.1:8070` - reachable from the host and nothing else.
To serve a LAN:

1. Change the port mapping to `"0.0.0.0:8070:8070"`.
2. Either set `HY3DFORGE_API_KEYS` to one or more comma-separated keys and leave
   `allow_insecure: false`, or - on a LAN you control - set `allow_insecure: true` and use
   no keys.

The service refuses to start on a non-loopback bind until one of those two is true, which is
the point: an open port is an open GPU, on your electricity bill.

Which of the two depends on the client. **The Hy3dForge Unity package sends no credentials**,
so a backend serving it over a LAN wants `allow_insecure: true` on a network you trust - an
office LAN or a VPN, not an address the internet can reach. API keys are there for anything
else that talks to the API directly, and for a bind you cannot fully trust; if people need to
work from outside, give them a VPN or an SSH tunnel rather than a public port.

## Common problems

| Symptom | Cause |
| --- | --- |
| `No NVIDIA device is visible inside the container` | The NVIDIA Container Toolkit is missing, or you ran plain `docker run` without `--gpus all`. |
| `setup` fails compiling `custom_rasterizer` | Out of disk in the volume. Each backend needs ~20 GB including weights. |
| Backend starts, every job fails with CUDA OOM | `gpu_total_gib` is higher than the card really has, so a backend too large for it was selected. |
| First generation hangs for many minutes | Weights are downloading. Watch `docker compose -f docker/compose.yaml logs -f`, or run `fetch` beforehand next time. |
| `up -d` says *Started* but nothing answers on 8070 | The container exited and `restart: unless-stopped` keeps retrying it, so `docker compose ps` still looks busy. `docker compose -f docker/compose.yaml logs --tail 30` has the reason. Note that `curl -s` prints nothing at all when the connection is refused - use `curl -i`. |
| `exec /usr/local/bin/entrypoint.sh: no such file or directory` | The repository was checked out with CRLF line endings on Windows. `.gitattributes` pins them to LF; a clone made before it was added needs `git rm --cached -r . && git reset --hard`. |
| A backend is killed without a message, on Windows | WSL2 defaults to half the host's RAM. Put `[wsl2]` / `memory=24GB` in `%UserProfile%\.wslconfig`, then `wsl --shutdown`. |
| `no space left on device` during `setup`, on Windows | The volume lives in the WSL2 disk on `C:`. Move it: Docker Desktop -> Settings -> Resources -> Advanced -> Disk image location. |

## Why the backends are not in the image

A prebuilt image would be convenient and is deliberately not offered. The backends are
Tencent's repositories under the Tencent Hunyuan 3D Community License, which does not
grant redistribution of the model code and weights - and that licence excludes the EU, the
UK and South Korea, including generated output. Building locally keeps the person who
installs a backend its licensee, which is how `hy3dforge setup` already treats it: it
shows each licence and will not clone until you accept.
