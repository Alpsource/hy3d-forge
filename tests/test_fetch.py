"""Pre-downloading weights: where each file is sent, and what happens when one is missing.

`into` is the whole point of these tests. Sending a checkpoint to the Hugging Face cache
when the backend looks for it under HY3DGEN_MODELS downloads fifteen gigabytes that the
first job then downloads again, and nothing in the output would say so.
"""

import json
import sys
import types

import pytest

from hy3dforge.config import BackendConfig, ModelSpec, Settings, load_settings
from hy3dforge.fetch import fetch, fetch_backend


@pytest.fixture
def worker(monkeypatch, tmp_path):
    """Import _fetch_worker with a stub huggingface_hub, recording what it was asked for."""
    calls = []

    def snapshot_download(**kwargs):
        calls.append(kwargs)
        target = tmp_path / "hub" / kwargs["repo_id"]
        if kwargs.get("local_dir"):
            target = tmp_path / kwargs["local_dir"].lstrip("/")
        for pattern in kwargs.get("allow_patterns") or []:
            if any(ch in pattern for ch in "*?["):
                pattern = pattern.replace("*", "a_file")
            path = target / pattern
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("weights")
        target.mkdir(parents=True, exist_ok=True)
        return str(target)

    monkeypatch.setitem(sys.modules, "huggingface_hub",
                        types.SimpleNamespace(snapshot_download=snapshot_download))
    monkeypatch.setenv("HY3DGEN_MODELS", str(tmp_path / "hy3dgen"))
    from hy3dforge import _fetch_worker
    return _fetch_worker, calls


def test_hub_models_go_to_the_hugging_face_cache(worker):
    module, calls = worker
    module.fetch({"repo": "facebook/dinov2-giant", "patterns": ["*.safetensors"]})
    assert "local_dir" not in calls[0]


def test_hy3dgen_models_go_where_the_loader_looks_first(worker, tmp_path):
    """smart_load_model checks $HY3DGEN_MODELS/<repo>/<subfolder> before any download."""
    module, calls = worker
    module.fetch({"repo": "tencent/Hunyuan3D-2", "into": "hy3dgen",
                  "patterns": ["hunyuan3d-dit-v2-0/config.yaml"]})
    assert calls[0]["local_dir"] == str(tmp_path / "hy3dgen" / "tencent/Hunyuan3D-2")


def test_an_exact_file_that_did_not_arrive_is_reported(worker, tmp_path):
    module, _ = worker
    missing = module.verify({"patterns": ["dit/model.safetensors"]}, str(tmp_path))
    assert missing == ["dit/model.safetensors"]


def test_a_glob_is_satisfied_by_any_match(worker, tmp_path):
    module, _ = worker
    (tmp_path / "dit").mkdir()
    (tmp_path / "dit" / "model.safetensors").write_text("w")
    assert module.verify({"patterns": ["dit/*"]}, str(tmp_path)) == []


def test_a_complete_fetch_verifies(worker, tmp_path):
    module, _ = worker
    spec = {"repo": "tencent/Hunyuan3D-2", "into": "hy3dgen",
            "patterns": ["hunyuan3d-dit-v2-0/config.yaml", "hunyuan3d-delight-v2-0/*"]}
    assert module.verify(spec, module.fetch(spec)) == []


def make_backend(tmp_path, models):
    return BackendConfig(
        name="b", repo_path=tmp_path, python=tmp_path / "env" / "bin" / "python",
        worker=tmp_path / "w.py", port=1, models=models,
    )


def test_nothing_declared_is_not_a_failure(tmp_path):
    assert fetch_backend(make_backend(tmp_path, [])) == 0


def test_fetching_before_setup_says_to_run_setup(tmp_path, caplog):
    backend = make_backend(tmp_path, [ModelSpec(repo="x")])
    with caplog.at_level("ERROR"):
        assert fetch_backend(backend) == 1
    assert "setup" in caplog.text


def test_optional_models_are_skipped_unless_asked_for(tmp_path, monkeypatch):
    sent = {}

    def record(command, **kwargs):
        sent["specs"] = json.loads(open(command[2]).read())
        return types.SimpleNamespace(returncode=0)

    monkeypatch.setattr("hy3dforge.fetch.subprocess.run", record)
    backend = make_backend(tmp_path, [ModelSpec(repo="needed"),
                                      ModelSpec(repo="huge", optional=True)])
    backend.python.parent.mkdir(parents=True)
    backend.python.touch()

    fetch_backend(backend)
    assert [s["repo"] for s in sent["specs"]] == ["needed"]

    fetch_backend(backend, include_optional=True)
    assert [s["repo"] for s in sent["specs"]] == ["needed", "huge"]


def test_an_unknown_backend_name_is_an_error(tmp_path):
    settings = Settings(artifacts_dir=tmp_path, backends=[make_backend(tmp_path, [])])
    assert fetch(settings, ["nope"]) == 2


def test_the_shipped_config_declares_weights_for_every_backend(tmp_path):
    """A backend with no models silently makes `fetch` a no-op for it."""
    import shutil
    config = tmp_path / "config.yaml"
    shutil.copy("config.example.yaml", config)
    settings = load_settings(config)
    for backend in settings.backends:
        required = [m for m in backend.models if not m.optional]
        assert required, backend.name
        assert all(m.patterns or m.repo for m in required)
