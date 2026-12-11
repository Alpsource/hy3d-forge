# hy3dforge

A self-hosted image-to-3D service. It puts one stable HTTP API in front of several
Hunyuan3D releases and picks the right one per job, so a client - a game engine, a script,
a web page - never has to know which model ran.

Free for individuals and companies under 100 people and $1M revenue; a commercial
licence above that. The optional Unity editor client is $4.99 on the Asset Store.
See [COMMERCIAL.md](COMMERCIAL.md).

```
POST /v1/jobs  (image + options)  ->  202 {"id": "...", "status": "queued"}
GET  /v1/jobs/{id}                ->  status, timings, backend used
GET  /v1/jobs/{id}/result         ->  the .glb
DELETE /v1/jobs/{id}              ->  forget a job and delete its files
```

## Why it is built this way

**The backends cannot share a process.** Hunyuan3D 2.0 needs diffusers 0.40 / transformers
5.17; 2.1 pins diffusers 0.30 / transformers 4.46. No single virtualenv satisfies both, so a
plain `import` switch is impossible. Each backend keeps its own checkout and its own venv, and
the router launches a small worker with *that venv's interpreter* and talks HTTP to it. This is
the standard answer to conflicting dependency trees: isolate at the process boundary, integrate
over a protocol.

**The repositories are referenced, not vendored.** `config.yaml` holds their paths. Nothing is
copied or submoduled in, so each stays an independent checkout you can fork, rebase on upstream
and update on its own schedule. The router depends on the worker protocol, not on model code.

**One backend is resident at a time.** 2.1's texture stage peaks at 21.8 GiB on a 24 GiB card,
so two backends cannot coexist. The registry stops the loaded backend before starting another;
terminating the process is what actually returns VRAM to the driver. An idle timer unloads the
last one so the GPU is free when nobody is generating.

**Jobs are asynchronous.** A run takes one to four minutes, far beyond any sensible HTTP
timeout, so submission returns an id immediately and the client polls. Work is serialised
through a single queue because the GPU is the scarce resource; a second request waits rather
than causing an out-of-memory failure for both.

**Workers use only the standard library.** They run inside the backend venvs, where the
installed web framework differs between releases. `http.server` is available everywhere, which
keeps the router from caring what each venv holds.

**Configuration over code.** Paths, ports, VRAM budget, quality ranking and per-backend worker
flags live in `config.yaml`. Adding a third backend is a config entry plus a worker script; no
router change.

**The API is versioned** (`/v1`) and backend-agnostic. Backend-specific knobs stay in
`config.yaml` or the optional `extra` field, so the contract a Unity client compiles against
does not move when a backend is swapped.

## Layout

```
Hunyuan3D-2/        backend checkout + its own env/      (independent git repo)
Hunyuan3D-2.1/      backend checkout + its own env/      (independent git repo)
hy3d-forge/         this service                          (independent git repo)
├── src/hy3dforge/  router: config, registry, queue, API
├── workers/        one adapter script per backend, run inside that backend's venv
├── config.yaml     paths, ports, VRAM budget, selection policy
├── docker/         image, compose file and container config
└── artifacts/      per-job input and output files
```

## Requirements

| What | Which |
| --- | --- |
| **Python** | **3.10 or newer.** Developed and tested on **3.10.12**; the Docker image uses Ubuntu 22.04's `python3.10`. The backends' own installers want 3.10+ as well, so one interpreter serves both. `pip` refuses an older one, and running from a checkout stops with a message naming the version rather than an ImportError from some dependency. |
| **GPU** | An **NVIDIA** card. 16 GB of VRAM for Hunyuan3D 2.0, 22 GB for the 2.1 PBR backend. Whatever you have, [tell the config about it](#tell-it-how-much-vram-you-have) before the first job. See [Running without an NVIDIA GPU](#running-without-an-nvidia-gpu) before concluding you are shut out. |
| **OS** | Linux, or Windows through Docker or WSL2 - the backends ship Linux installers only, and `hy3dforge setup` says so rather than failing halfway. A Mac cannot host a backend; it can drive one over the network, which is the arrangement to prefer anyway. |
| **Toolchain** | `git`, and `nvcc` plus a C++ compiler, because the backends build CUDA extensions on first install. Docker supplies all of this. |
| **Disk** | About 50 GB for both backends' virtualenvs and weights. [Where it goes](#the-weights-and-getting-them-in-advance), and how to put it somewhere else. |

## Install

Two routes to the same service.

| Host | Docker | Native |
| --- | --- | --- |
| **Linux + NVIDIA** | works | works |
| **Windows + NVIDIA** | works | no - see below |
| **macOS** | no, there is no CUDA on Apple silicon | no |

Docker is the shorter road on both systems: the CUDA toolchain, the Python version and the
two incompatible virtualenvs are all inside the image, and the only thing you install by
hand is Docker. Go native if you mean to edit the backends.

On Windows, Docker is not merely the recommendation. Both backend repositories ship a
single `scripts/install_linux.sh` and expect a Unix virtualenv layout (`env/bin/python`),
so `hy3dforge setup` stops on native Windows with that explanation instead of failing
halfway through with `bash: not found`. Inside Docker or WSL2 they are ordinary Linux
installs, which is why those are the two supported ways to run this on Windows.

### Docker on Windows

1. **Update the NVIDIA driver** from nvidia.com. The driver is the only CUDA component
   Windows needs - WSL2 gets CUDA through it, and installing a CUDA toolkit on the host
   does nothing for containers.

2. **Enable WSL2.** In PowerShell as Administrator:

   ```powershell
   wsl --install
   ```

   Reboot when it asks.

3. **Install Docker Desktop** from docker.com, leaving *Use WSL 2 based engine* ticked.
   Start it and wait for the whale icon to say **Engine running**.

4. **Check the GPU reaches a container.** Nothing after this works if this does not:

   ```powershell
   docker run --rm --gpus all nvidia/cuda:12.6.3-base-ubuntu22.04 nvidia-smi
   ```

   It should print your card. If it prints an error about the NVIDIA driver, fix that
   before going on - the problem is the host, not this project.

5. **Install Git for Windows** from git-scm.com, then, in PowerShell:

   ```powershell
   git clone https://github.com/Alpsource/hy3d-forge
   cd hy3d-forge

   docker compose -f docker/compose.yaml build                        # ~8 GB, a few minutes
   docker compose -f docker/compose.yaml run --rm hy3dforge setup     # shows the licences
   docker compose -f docker/compose.yaml run --rm hy3dforge fetch     # weights, ~15 GB
   docker compose -f docker/compose.yaml up -d

   curl.exe http://127.0.0.1:8070/health
   # {"status":"ok","version":"1.2.0"}
   ```

   `setup` takes most of an hour: it clones each backend and builds its virtualenv,
   compiling CUDA extensions on the way. `fetch` is optional and downloads the model
   weights now rather than during your first generation - see
   [The weights](#the-weights-and-getting-them-in-advance).

Then set [`gpu_total_gib`](#tell-it-how-much-vram-you-have) to your card's VRAM - the
shipped value is 24 and selection believes it - and point the Unity client's **URL** at
`http://127.0.0.1:8070`.

Two things that catch people on Windows and nowhere else:

- **Disk.** Everything lands in a Docker volume inside the WSL2 virtual disk on `C:`, and
  it wants about 50 GB for both backends - nearer 31 GB for the 2.0 backend alone, which
  is what `setup --backend hy3d2` installs. To put it elsewhere: Docker Desktop →
  Settings → Resources → Advanced → *Disk image location*.
- **Memory.** WSL2 helps itself to half your RAM, which is not always enough to load these
  models. If a backend dies without a message, create `%UserProfile%\.wslconfig`:

  ```ini
  [wsl2]
  memory=24GB
  ```

  then `wsl --shutdown` and start Docker Desktop again.

### Docker on Linux

Install **Docker Engine** with your distribution's instructions at
[docs.docker.com/engine/install](https://docs.docker.com/engine/install) - take them from
there rather than from `apt install docker.io`, because the official packages include the
`docker compose` plugin this project's commands use. Then:

```bash
sudo usermod -aG docker "$USER" && newgrp docker    # so docker needs no sudo
```

Then the
[NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html),
which is what lets a container see the card. On Debian or Ubuntu:

```bash
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
  | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
  | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
  | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
sudo apt update && sudo apt install -y nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker && sudo systemctl restart docker

# the same check as on Windows
docker run --rm --gpus all nvidia/cuda:12.6.3-base-ubuntu22.04 nvidia-smi
```

Then:

```bash
git clone https://github.com/Alpsource/hy3d-forge && cd hy3d-forge
docker compose -f docker/compose.yaml build
docker compose -f docker/compose.yaml run --rm hy3dforge setup
docker compose -f docker/compose.yaml run --rm hy3dforge fetch
docker compose -f docker/compose.yaml up -d
curl http://127.0.0.1:8070/health
```

[docker/README.md](docker/README.md) covers what lives in the volume, how to serve a LAN
and what the usual failures mean.

### Tell it how much VRAM you have

**Do this before the first job, whichever route you took.** The shipped config says
`gpu_total_gib: 24.0`, and backend selection trusts that number instead of asking the
driver, so on a smaller card it picks a backend that cannot load and you find out as an
out-of-memory error several minutes into a generation. `setup` warns when `nvidia-smi`
disagrees with the config, but a warning is all it is.

Which file the service actually reads depends on how you installed:

| Route | The config that is read |
| --- | --- |
| Docker, either OS | `/workspace/config.yaml`, **inside the volume**. It is written from `docker/config.docker.yaml` on the first run, so editing the `config.yaml` in your clone changes nothing. |
| Native | `config.yaml` in the checkout, the copy you made from `config.example.yaml`. |

Under Docker, with the service stopped:

```bash
docker compose -f docker/compose.yaml run --rm --entrypoint sh hy3dforge \
  -c "sed -i 's/^gpu_total_gib: .*/gpu_total_gib: 12.0/' /workspace/config.yaml"
```

#### Cards below 16 GB

Hunyuan3D 2.0 declares 16 GB and 2.1 declares 22 GB, so a 12 GB card has nothing it is
allowed to pick: selection answers `no backend fits 12 GiB of VRAM` and stops before
anything loads. That refusal is deliberate - it beats an out-of-memory error twenty
minutes into a job.

To try anyway, lower the 2.0 backend's own declaration to match the card:

```yaml
gpu_total_gib: 12.0
backends:
  - name: hy3d2
    vram_required_gib: 12.0   # shipped as 16.0
```

Leave `hy3d21` at `22.0`. It has no chance on a small card, and at 22 > 12 it stays
excluded, which is what makes `auto` resolve to 2.0 rather than to the wrong thing.

You do not have to install it either. `setup --backend hy3d2` installs the one backend,
and the service starts with whatever is there, naming in the log what is declared but
missing. That saves an hour of compiling and about 20 GB for a backend the card cannot
run.

What to expect - **measured on nothing, so treat it as an experiment**: shape generation
alone is around 6 GB and should be comfortable, so turn *Texture* off in the Unity window
or send `texture=false`. Texturing is the open question. The 2.0 worker runs with
`enable_model_cpu_offload()`, which keeps the paint weights in system RAM and streams them
onto the card a module at a time, so the peak is far below the resident footprint and it
may well fit. Every job reports `peak_vram_gib` in its stats, so you will have a number
rather than an opinion.

Offloading moves the pressure onto system RAM, which is the other figure to set. A machine
with 32 GB of RAM and a 12 GB card wants all three of these:

```yaml
gpu_total_gib: 12.0           # /workspace/config.yaml
vram_required_gib: 12.0       # on hy3d2 only
```

```ini
[wsl2]
memory=24GB                   # %UserProfile%\.wslconfig, Windows only
```

24 GB leaves Windows 8 GB and gives the offloaded paint weights somewhere to live; the
default of half your RAM is 16 GB, which is the usual reason a backend dies without
printing anything.

### Native, on Linux

Needs `git`, Python 3.10+, a C++ toolchain and `nvcc` matching your driver, because the
backends compile CUDA extensions during install.

```bash
git clone https://github.com/Alpsource/hy3d-forge && cd hy3d-forge
python3 -m venv env && source env/bin/activate
pip install -e ".[dev]"
cp config.example.yaml config.yaml

hy3dforge setup          # clones and installs the backends declared in config.yaml
hy3dforge fetch          # optional: download the weights now instead of mid-job
hy3dforge serve
```

`setup` first checks the machine: without `git` or a GPU that `nvidia-smi` can see it stops
immediately rather than part-way through a download, and it warns about a missing `nvcc`,
too little disk, or a `gpu_total_gib` larger than the card actually has. That last one is
the common mistake - the shipped config says 24, and backend selection trusts it, so
leaving it alone on a smaller card picks a backend that cannot load.

It then clones each backend at its pinned `repo_ref`, runs that repo's own installer to
build its virtualenv and compile its CUDA extensions, and verifies the result. Existing
checkouts are detected and left untouched, so an already-working tree keeps working.
Install a subset with `--backend hy3d2`, which is worth doing if you only have VRAM for
the smaller model.

### Native, inside WSL2 on Windows

An Ubuntu WSL2 distribution is Linux, so the steps above are the steps. Install the
CUDA toolkit *for WSL* rather than the normal Linux one, keep the repository inside the
Linux filesystem (`~/hy3d-forge`, not `/mnt/c/...`, where the I/O is far slower), and
reach the service from Windows at `http://127.0.0.1:8070` as usual - WSL2 forwards
localhost both ways.

## The weights, and getting them in advance

**Nothing is downloaded into the repository.** The checkouts hold code; the weights go to
caches in your home directory, so deleting and re-cloning a backend does not cost you
another 15 GB. One exception: Hunyuan3D 2.1's installer puts `RealESRGAN_x4plus.pth`
(67 MB) inside its own checkout, because that is where its code looks for it.

| What | Where it lands | Rough size |
| --- | --- | --- |
| 2.0 shape, delighting, paint | `~/.cache/hy3dgen/tencent/Hunyuan3D-2/` | 15 GB |
| 2.1 shape | `~/.cache/hy3dgen/tencent/Hunyuan3D-2.1/` | 7 GB |
| 2.1 PBR paint, DINOv2 | `~/.cache/huggingface/` | 11 GB |
| Background removal (u2net) | `~/.u2net/` | 176 MB |
| Text-to-image, only for prompt jobs | `~/.cache/huggingface/` | 14.5 GB |

On Windows that home directory is the one inside the container or WSL2, not `C:\Users`.
Under Docker all of it is in the `hy3dforge-workspace` volume, which is why a rebuild of
the image does not re-download anything. Elsewhere, `HY3DGEN_MODELS` and `HF_HOME` move
the first two and the third: set both if your home partition is small.

By default a backend fetches its weights the first time it loads a pipeline, which means
the first generation sits there for twenty minutes with no progress to show for it -
usually in front of whoever you are demonstrating it to. So:

```bash
hy3dforge fetch                       # both backends
hy3dforge fetch --backend hy3d2       # just one
hy3dforge fetch --with-optional       # include the 14.5 GB text-to-image model
```

It runs inside each backend's own virtualenv, prints real progress bars, resumes what was
interrupted, and is safe to repeat - already-complete files are left alone. It also checks
that what it asked for actually arrived, because a half-finished checkpoint directory is
worse than an empty one: the loader takes the directory's existence as proof the weights
are there and will not download the rest.

What it fetches is declared per backend in `config.yaml`, which is what makes it exact:
the paint subfolder a worker loads is set by that backend's `args`, so only the config
knows which of the several checkpoints in a repository this install actually needs.

A machine that has already generated something has these weights in the Hugging Face cache
rather than under `HY3DGEN_MODELS`, and `fetch` will pull the 2.0 ones again to put them
where loading finds them without a network call. Fresh machines - the case this is for -
download once.

## The backends' licences are not this project's to grant

Before cloning a backend, `setup` prints that backend's licence, its URL and the restrictions
worth knowing, and will not continue until you type `accept`. A scripted install must pass
`--accept-licenses`; with no terminal to prompt, setup refuses rather than let a pipeline
accept a licence by not noticing it was asked. An existing checkout is never gated - whoever
put it there already obtained it.

This matters because **hy3dforge sublicenses nothing**. This repository contains no model code;
the backends are separate checkouts fetched from their own upstreams, so whoever installs one
is that licence's licensee. For both Hunyuan3D backends that licence is Tencent's Community
License, and two of its terms decide what you can build on it:

- **It does not apply in the EU, the UK or South Korea**, and the exclusion covers *Output*,
  not just the weights. Generating for a user in those territories is outside the grant, and
  hosting elsewhere does not change where the output is used.
- **Above 1 million monthly active users** you must request a separate licence from
  `hunyuan3d@tencent.com` before exercising any rights.

Commercial use is otherwise permitted. If you are building something that serves those
territories, that is a reason to add a permissively licensed backend rather than a reason to
read the clause more creatively - the declaration lives in `config.yaml`, so a backend under
MIT simply says so and the prompt reflects it.

**Why not git submodules.** They pin a commit, which is the one thing they do well, but the
backends here are forks you push branches from, and submodules check out a detached HEAD -
every change becomes "cd in, checkout a branch, commit, push, go back, update the pointer".
They also force every user to fetch every backend, when most people want one. And since a
virtualenv, compiled extensions and ~15 GB of weights are needed regardless, an installer has
to exist either way - so it may as well do the cloning. `config.yaml` is the manifest, and
`repo_ref` gives the same reproducibility a submodule pointer would.

## Running without an NVIDIA GPU

Short answer: the **Unity client** never needs a GPU, only the backend does. If you have a
Mac, or a laptop with no NVIDIA card, point it at a backend running somewhere else and
everything works normally. That is the arrangement to reach for first.

If you want to run the model on the machine in front of you and it has no NVIDIA card, here
is what is actually true, measured rather than assumed.

**Shape generation runs on the CPU.** The pipeline takes a `device` argument and the volume
decoders and surface extractors contain no CUDA code, so `device="cpu"` works. Measured on
this project's sample barrel, 30 steps at octree 256, on a 32-core Xeon Gold 6246R:

| Device | Time | Faces | Volume |
| --- | --- | --- | --- |
| Quadro RTX 6000 | **30 s** | 524,120 | 3.2877 |
| CPU, Xeon Gold 6246R | **903 s** (15 minutes) | 524,392 | 3.2843 |

About **31x slower** for a mesh that is the same to within 0.1% - the small
difference is the GPU running fp16 where the CPU runs fp32. Rendered side by side they are
indistinguishable. So this is a speed difference, not a quality one.

Two caveats on that number. Torch used 16 threads, not all 32 cores, so a laptop with 8
cores lands perhaps twice as slow again rather than four times. And the CPU mesh came out
non-watertight where the GPU's was watertight, which is a marching-cubes tie-breaking
difference rather than a visible one, but it is the sort of thing that matters if something
downstream insists on a closed surface.

**Texture generation does not run on the CPU, and cannot be made to without new code.**
Both backends bake through `custom_rasterizer`, which is a `CUDAExtension` with a `.cu`
kernel - it needs `nvcc` to build and a CUDA device to run. `mesh_render.py` implements
exactly one raster mode and raises on anything else. There is no fallback to write around;
somebody would have to write a rasterizer.

So a CPU-only machine could produce untextured shape meshes, slowly. Whether that is worth
having depends on what you are doing: for blocking out proportions it is fine, and for
finished assets it is not.

**This is not wired up today.** `hy3dforge` has no CPU backend: the workers read
`torch.cuda` for their memory figures, backend selection filters on `vram_required_gib`
against `gpu_total_gib`, and `setup` stops when `nvidia-smi` finds nothing. The measurement
above says the path exists, not that the service offers it.

### Apple silicon

A Mac cannot host a backend as this project ships.

PyTorch does have an `mps` device, and community forks of Hunyuan3D
([Brainkeys](https://github.com/Brainkeys/Hunyuan3D-2.1-mac),
[VladimirTalyzin](https://github.com/VladimirTalyzin/hunyuan3d-2.1-mac-rocm)) add
`--device mps` and swap the CUDA rasterizer for a torch one, which is the part that
otherwise makes texturing impossible. Those are third-party modifications of the model code,
not tested here, and adopting one means taking on its maintenance.

The **Neural Engine** is not a route to this. PyTorch's `mps` backend targets the GPU
through Metal; reaching the ANE means converting a model with Core ML and accepting its
layer and precision restrictions, which nobody has done for these checkpoints. Using a Mac's
GPU through MPS is the only plausible path, and it is not the Neural Engine.

## Using it

```bash
# fastest backend that fits, albedo texture
curl -X POST http://127.0.0.1:8070/v1/jobs \
     -F image=@cat.png -F target_face_num=8000

# require PBR maps; picks 2.1 automatically
curl -X POST http://127.0.0.1:8070/v1/jobs \
     -F image=@cat.png -F require_pbr=true

# pin a backend explicitly
curl -X POST http://127.0.0.1:8070/v1/jobs -F image=@cat.png -F backend=hy3d2

# text instead of an image
curl -X POST http://127.0.0.1:8070/v1/jobs -F prompt="a ceramic teapot"

curl http://127.0.0.1:8070/v1/jobs/<id>
curl -o model.glb http://127.0.0.1:8070/v1/jobs/<id>/result
```

Options: `backend` (`auto` | a name), `prompt`, `require_pbr`, `texture`,
`remove_background` (`auto` | `always` | `never`), `target_face_num`, `steps`,
`guidance_scale`, `octree_resolution`, `seed`.

A job takes an image or a `prompt`, not both.

`remove_background=auto` runs the cutout unless the image already carries transparency.
That check only inspects the alpha channel, so an image with an alpha channel but a
background still painted in is wrongly treated as finished; `always` forces the cutout.

`backend=auto` picks the highest `quality` backend whose `vram_required_gib` fits
`gpu_total_gib`, filtered by `require_pbr` and by whether a `prompt` was given. Lower the VRAM
budget and it degrades to a smaller backend rather than failing.

### Text to 3D

A `prompt` is served only by a backend declaring the `text` capability, which today means
`hy3d2` alone - 2.1 ships no text-to-image model. It is text to image to 3D rather than native
text to 3D: the backend renders one image from the prompt, saves it beside the mesh as
`prompt_image.png`, and meshes that. Three consequences are worth knowing before reaching for
it:

- no PBR, since the only backend that can do it is the albedo-only one;
- the underlying `HunyuanDiTPipeline` truncates the prompt to **60 characters** and appends its
  own style suffix, so a long description is cut off before generation;
- the text-to-image model is a further ~14.5 GB download on first use, loaded per request and
  released again - it would not fit alongside the shape and paint pipelines on a 24 GiB card;
- the backend venv needs `sentencepiece`, without which the model dies in its tokenizer with an
  error that blames tiktoken. The Hunyuan3D-2 fork lists it; an older checkout may not.

Generating the concept image in a tool you control and submitting that gives the same pipeline
with far more say over what gets meshed.

## Measured on a Quadro RTX 6000 (24 GiB)

| backend | job | peak VRAM | time |
|---|---|---|---|
| hy3d2 | albedo, 8k faces, 30 steps | ~6.5 GiB | 54 s |
| hy3d2 | the same, from a text prompt | ~14.5 GiB | 97 s |
| hy3d21 | PBR, 8k faces | 22.7 GiB | 219 s |

A text job peaks where it does because the text-to-image model is on the card at the same
time as the resident shape and paint pipelines. It is released as soon as the image exists,
and a worker that has run text jobs settles back to the same resting usage as one that has
not - measured across consecutive runs, 5.0 GiB allocated after each.

Every job reports `peak_vram_gib` in its stats. That figure is torch's own peak allocation,
so it is lower than the nvidia-smi column above, which also counts the CUDA context and what
the rasterizer allocates outside torch. Use it as a relative measure: a peak that climbs run
after run is the signature of something being held that should have been released.

A cold backend adds its model load to the first job - about 10 s to the first VRAM
allocation. It then stays resident for `backend_idle_timeout`, so later jobs skip that.

2.1 is slower here because shape and paint cannot be resident together on 24 GiB, so each job
loads and releases them in turn. On a larger card, pass `--keep-resident` to the 2.1 worker and
that cost disappears.

## Unity

A Unity 6 editor package generates assets straight into a project - pick an image or type
a prompt, press Generate, and the mesh is imported as a prefab. It is sold separately on
the Unity Asset Store for $4.99; see [COMMERCIAL.md](COMMERCIAL.md).

It is a convenience, not a requirement. The API below is the whole contract, it is plain
HTTP with multipart uploads, and a client is a few dozen lines in any language. If you
would rather write your own, nothing here is in your way.

## Retention

Artifacts are swept on a timer so a long-running instance cannot fill the disk:

```yaml
retention:
  max_age_days: 7      # 0 disables
  max_total_gib: 20    # 0 disables; oldest go first
  sweep_interval: 600
```

Queued and running jobs are never swept. The sweep also removes orphaned directories left by
a previous run, which matters because the job registry is in memory and a restart forgets
every job while its files remain. `DELETE /v1/jobs/{id}` removes one immediately.

## Authentication

```yaml
api_keys: ["a-long-random-string"]
```

or, keeping secrets out of the file, `HY3DFORGE_API_KEYS=key1,key2` which overrides it.
Clients send `X-API-Key: <key>` or `Authorization: Bearer <key>`. Keys are compared in
constant time. `/health` stays open so load balancers can probe it.

With no keys configured the API is unauthenticated, which is fine on loopback. **Binding to a
non-loopback address without keys is refused** - an open generate endpoint is a free GPU for
whoever finds it. Override with `allow_insecure: true` if you really mean it, and put a
reverse proxy with TLS in front before exposing it.

## Licence

hy3dforge is under the [PolyForm Small Business License 1.0.0](LICENSE). If your company has
fewer than 100 people and made less than $1,000,000 last tax year, you may use it for
anything, including games you sell, at no cost. Above either threshold it needs a commercial
licence - [COMMERCIAL.md](COMMERCIAL.md) has the terms and the price.

The Unity editor client is not part of this repository and not under this licence. It is
sold on the Asset Store under Unity's standard EULA, where any company of any size can
buy it - though a company past the thresholds above still needs a licence for the backend
it talks to, which is a separate thing.

The licence is PolyForm's published text rather than a bespoke one, so a buyer's lawyers are
reading something other companies already use instead of auditing an invented document.

This covers **this repository only**: the router, the workers and the CLI. The model
backends are separate projects under their own terms, which `setup` makes you accept
directly - see above, and [THIRD-PARTY.md](THIRD-PARTY.md) for the full dependency list.

Copyright 2026 Alp Demirel (Binary Brain), Ankara. <https://binarybrain.tech>

## Notes

Run `pytest` for the selection, API, auth, retention and bootstrap tests; they need no GPU.

If your shell exports `PYTHONPATH` - ROS does - the router strips it when launching workers so
foreign site-packages cannot shadow a backend's pinned dependencies. Run the router itself with
`env -u PYTHONPATH` for the same reason.

The service binds `127.0.0.1` by default. It has no authentication, so put it behind a reverse
proxy with TLS and auth before exposing it beyond localhost.
