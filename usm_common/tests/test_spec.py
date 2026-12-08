from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from usm_common.spec import (
    AppSpec,
    ComponentSpec,
    ProjectSpec,
    Trains,
    TrainStep,
    find_secret_refs,
    image_name,
    is_pinned,
    resolve_secret_refs,
    stage_timeout,
)
from usm_common.spec.refs import MissingSecret
from usm_common.spec.sources import DockerImageSource

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def comp(**kw) -> dict:
    base = {"id": "web", "source": {"type": "directory", "path": "/srv/web"}, "command": ["python", "main.py"]}
    base.update(kw)
    return base


def app(*components: dict, **kw) -> AppSpec:
    return AppSpec.model_validate({"apiVersion": "usm/v3", "application": "demo", "components": list(components), **kw})


# ---------------------------------------------------------------- examples


def test_shah_nvr_app_example_is_valid():
    spec = AppSpec.model_validate(yaml.safe_load((EXAMPLES / "shah-nvr.usm.app.yaml").read_text(encoding="utf-8")))
    cm, media, client = spec.components
    assert spec.application == "shah-nvr"
    assert cm.executor == "process" and media.executor == "docker" and client.executor == "process"
    assert cm.env["TZ"] == "Asia/Kolkata"  # defaults merged
    assert media.env["PYTHONUTF8"] == "1" and media.env["CENTRAL_URL"].startswith("http://")
    assert cm.restart_policy.max == 5
    assert media.placement.replicas == "per_node"
    assert len(cm.trains.install) == 1 and cm.trains.pre_start[0].timeout_s == 30
    assert find_secret_refs(spec) == {"shah-nvr/database_url", "dockerhub"}


def test_local_project_example_still_valid():
    ProjectSpec.model_validate(yaml.safe_load((EXAMPLES / "shah-nvr.usm.yaml").read_text(encoding="utf-8")))


# ---------------------------------------------------------------- app / components


def test_defaults_do_not_override_component_values():
    spec = app(comp(env={"A": "component"}, restart_policy={"max": 9}),
               defaults={"env": {"A": "default", "B": "default"}, "restart_policy": {"max": 1}})
    c = spec.components[0]
    assert c.env == {"A": "component", "B": "default"}
    assert c.restart_policy.max == 9


def test_duplicate_unknown_and_cyclic_dependencies():
    with pytest.raises(ValidationError, match="duplicate component ids"):
        app(comp(), comp())
    with pytest.raises(ValidationError, match="unknown component 'db'"):
        app(comp(depends_on=["db"]))
    with pytest.raises(ValidationError, match="cycle"):
        app(comp(id="a", depends_on=["b"]), comp(id="b", depends_on=["a"]))


def test_container_only_fields_rejected_for_native():
    with pytest.raises(ValidationError, match="only supported for containers"):
        ComponentSpec.model_validate(comp(volumes=[{"name": "data", "target": "/data"}]))
    with pytest.raises(ValidationError, match="publish"):
        ComponentSpec.model_validate(comp(ports=[{"port": 80, "publish": 8080}]))


def test_native_only_fields_rejected_for_containers():
    docker = {"type": "docker_image", "image": "nginx:1.27"}
    with pytest.raises(ValidationError, match="runtime"):
        ComponentSpec.model_validate(comp(source=docker, runtime={"type": "python"}))
    with pytest.raises(ValidationError, match="cwd"):
        ComponentSpec.model_validate(comp(source=docker, cwd="app"))
    ok = ComponentSpec.model_validate({"id": "nginx", "source": docker})
    assert ok.executor == "docker" and ok.command is None


def test_string_command_needs_shell():
    with pytest.raises(ValidationError, match="shell"):
        ComponentSpec.model_validate(comp(command="python main.py"))
    assert ComponentSpec.model_validate(comp(command="python main.py", shell=True)).shell


def test_unknown_keys_are_errors():
    with pytest.raises(ValidationError):
        ComponentSpec.model_validate(comp(comand=["typo"]))


def test_file_and_volume_one_of():
    with pytest.raises(ValidationError, match="exactly one"):
        ComponentSpec.model_validate(comp(files=[{"path": "a.txt"}]))
    c = ComponentSpec.model_validate(comp(files=[{"path": "a.txt", "from": "./a.txt"}]))
    assert c.files[0].from_ == "./a.txt"
    assert c.model_dump(by_alias=True)["files"][0]["from"] == "./a.txt"


def test_compose_takes_settings_from_files():
    src = {"type": "compose", "context": {"type": "directory", "path": "/srv/stack"}}
    assert ComponentSpec.model_validate({"id": "stack", "source": src}).executor == "docker"
    with pytest.raises(ValidationError, match="compose"):
        ComponentSpec.model_validate({"id": "stack", "source": src, "ports": [{"port": 80}]})


# ---------------------------------------------------------------- trains


def test_train_shorthand_and_validation():
    t = Trains.model_validate({"pre_start": [["python", "check.py"], {"run": "echo hi", "shell": True}]})
    assert t.pre_start[0].run == ["python", "check.py"]
    assert t.pre_start[1].display == "echo hi"
    with pytest.raises(ValidationError, match="shell"):
        TrainStep.model_validate({"run": "echo hi"})
    with pytest.raises(ValidationError, match="empty"):
        TrainStep.model_validate({"run": []})
    with pytest.raises(ValidationError, match="run_on"):
        Trains.model_validate({"install": [{"run": ["x"], "run_on": ["crash"]}]})


def test_train_run_on_and_timeouts():
    step = TrainStep.model_validate({"run": ["x"], "run_on": ["deploy", "manual"]})
    assert step.applies_to("manual") and not step.applies_to("crash")
    assert TrainStep.model_validate(["x"]).applies_to("crash")
    assert stage_timeout("install", TrainStep.model_validate(["x"])) == 300
    assert stage_timeout("pre_start", TrainStep.model_validate(["x"])) == 60
    assert stage_timeout("pre_start", TrainStep.model_validate({"run": ["x"], "timeout_s": 5})) == 5
    assert Trains().is_empty()
    with pytest.raises(ValueError):
        Trains().stage("bogus")


# ---------------------------------------------------------------- sources


@pytest.mark.parametrize("image,name", [
    ("nginx:1.27", "nginx"),
    ("ghcr.io/acme/app:2.0", "ghcr.io/acme/app"),
    ("registry.local:5000/acme/app", "registry.local:5000/acme/app"),
    ("registry.local:5000/acme/app:3", "registry.local:5000/acme/app"),
    ("acme/app@sha256:" + "a" * 64, "acme/app"),
])
def test_image_name(image, name):
    assert image_name(image) == name


def test_docker_pinning():
    digest = "sha256:" + "b" * 64
    src = DockerImageSource(type="docker_image", image="acme/app:1.0", digest=digest)
    assert src.pinned_ref == f"acme/app@{digest}"
    assert is_pinned(src)
    assert not is_pinned(DockerImageSource(type="docker_image", image="acme/app:latest"))
    with pytest.raises(ValidationError):
        DockerImageSource(type="docker_image", image="x", digest="sha256:nothex")


def test_git_and_bundle_pinning():
    c = ComponentSpec.model_validate(comp(source={"type": "git", "repo": "https://x/y.git"}))
    assert not is_pinned(c.source)
    c = ComponentSpec.model_validate(comp(source={"type": "git", "repo": "https://x/y.git", "commit": "abc1234"}))
    assert is_pinned(c.source)
    with pytest.raises(ValidationError):
        ComponentSpec.model_validate(comp(source={"type": "bundle", "sha256": "123"}))


# ---------------------------------------------------------------- secrets


def test_secret_refs():
    assert find_secret_refs({"A": "${secret:x}", "B": ["pre ${secret:a/b} ${secret:c}"]}) == {"x", "a/b", "c"}
    assert resolve_secret_refs("u=${secret:user} p=${secret:pw}", {"user": "me", "pw": "s3"}) == "u=me p=s3"
    with pytest.raises(MissingSecret):
        resolve_secret_refs("${secret:nope}", {})
