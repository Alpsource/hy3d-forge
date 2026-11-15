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
| **GPU** | An **NVIDIA** card. 16 GB of VRAM for Hunyuan3D 2.0, 22 GB for the 2.1 PBR backend. See [Running without an NVIDIA GPU](#running-without-an-nvidia-gpu) before concluding you are shut out. |
| **OS** | Linux or Windows. A Mac cannot host a backend; it can drive one over the network, which is the arrangement to prefer anyway. |
| **Toolchain** | `git`, and `nvcc` plus a C++ compiler, because the backends build CUDA extensions on first install. Docker supplies all of this. |
| **Disk** | About 40 GB for both backends' virtualenvs and weights. |

## Setup

```bash
git clone https://github.com/Alpsource/hy3d-forge && cd hy3d-forge
python3 -m venv env && source env/bin/activate
pip install -e ".[dev]"
cp config.example.yaml config.yaml

hy3dforge setup          # clones and installs the backends declared in config.yaml
hy3dforge serve
```

`setup` first checks the machine: without `git` or a GPU that `nvidia-smi` can see it stops
immediately rather than part-way through a download, and it warns about a missing `nvcc`, too
little disk, or a `gpu_total_gib` larger than the card actually has. That last one is the
common mistake - the shipped config says 24, and backend selection trusts it, so leaving it
alone on a smaller card picks a backend that cannot load.

It then clones each backend at its pinned `repo_ref`, runs that repo's own installer to build
its virtualenv and compile its CUDA extensions, and verifies the result. Existing checkouts
are detected and left untouched, so an already-working tree keeps working. Install a subset
with `--backend hy3d2`, which is worth doing if you only have VRAM for the smaller model.

### Docker

A container removes the toolchain problem - the CUDA version, the Python version, the
per-backend virtualenvs - on both Linux and Windows:

```bash
docker compose -f docker/compose.yaml build
docker compose -f docker/compose.yaml run --rm hy3dforge setup   # shows the licences
docker compose -f docker/compose.yaml up -d
curl http://127.0.0.1:8070/healthz
```

It cannot remove the hardware requirement. **An NVIDIA card with 16 GB of VRAM is the
floor** - Linux needs the NVIDIA Container Toolkit, Windows needs Docker Desktop on WSL2,
and macOS cannot host a backend at all, because there is no CUDA on Apple silicon and no
GPU passthrough. A Mac can still drive one over the network, which is the right shape for
a team anyway: one GPU box, everyone else pointed at it.

The image carries the router and a toolchain, about 8 GB. The backends install into a
mounted volume on first run rather than being baked in, so a rebuild does not discard
40 GB of virtualenvs and weights - and so no image of this project contains anyone else's
model code. [docker/README.md](docker/README.md) has the detail.

### The backends' licences are not this project's to grant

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
constant time. `/healthz` stays open so load balancers can probe it.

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
