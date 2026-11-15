# hy3dforge in a container.
#
# The image carries the router, a CUDA toolchain and nothing else. The backends - which
# are other people's repositories, several gigabytes of virtualenv each - are installed
# into a mounted volume on first run, not baked in. Two reasons:
#
#   * the image stays under 8 GB instead of 40, and a rebuild does not throw the
#     backends and their weights away;
#   * an image with Tencent's model code inside it would be a redistribution of that
#     code, which their licence does not grant. Built here, on your machine, the person
#     who installs a backend is its licensee - which is exactly how `hy3dforge setup`
#     already treats it.
#
# It is a `devel` base rather than `runtime` because the backends compile CUDA extensions
# during that first-run install, which needs nvcc.

ARG CUDA_IMAGE=nvidia/cuda:12.6.3-devel-ubuntu22.04
FROM ${CUDA_IMAGE}

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# python3.10 is Ubuntu 22.04's default, which is what the backends are pinned against.
# libgl1/libglib2.0-0 are OpenCV's, libgomp1 is used by the mesh libraries, and
# libsm6/libxext6 are pulled in by trimesh's viewers even when nothing displays.
#
# wget is not for this image's own use: Hunyuan3D-2.1's installer fetches the RealESRGAN
# weights with it, under `set -e`, so without wget that install dies at the last step
# having already built an eight-gigabyte virtualenv.
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-venv python3-dev python3-pip \
        git git-lfs build-essential ninja-build cmake curl wget ca-certificates \
        libgl1 libglib2.0-0 libgomp1 libsm6 libxext6 \
    && rm -rf /var/lib/apt/lists/*

# A virtualenv rather than the system python: the backends install their own torch into
# their own virtualenvs, and nothing should be able to reach into the router's.
ENV VIRTUAL_ENV=/opt/hy3dforge-venv
RUN python3 -m venv "$VIRTUAL_ENV"
ENV PATH="$VIRTUAL_ENV/bin:$PATH"
RUN pip install --no-cache-dir -U pip setuptools wheel

WORKDIR /opt/hy3dforge
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY workers ./workers
RUN pip install --no-cache-dir .

# Everything that must survive a rebuild lives here, and docker-compose mounts it.
#   backends/  the cloned repositories and their virtualenvs
#   cache/     model weights, tens of gigabytes, downloaded on first use
#   artifacts/ generated meshes
# U2NET_HOME is here with the rest: rembg downloads its 176 MB background-removal model
# on first use, and its default is $HOME/.u2net, which is in the container layer rather
# than the volume - so every rebuild would fetch it again.
ENV HY3DFORGE_HOME=/workspace \
    HY3DGEN_MODELS=/workspace/cache/hy3dgen \
    HF_HOME=/workspace/cache/huggingface \
    TORCH_HOME=/workspace/cache/torch \
    U2NET_HOME=/workspace/cache/u2net \
    HY3DFORGE_CONFIG=/workspace/config.yaml
RUN mkdir -p /workspace/backends /workspace/cache /workspace/artifacts

COPY docker/config.docker.yaml /opt/hy3dforge/config.docker.yaml
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

EXPOSE 8070
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8070/healthz || exit 1

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["serve"]
