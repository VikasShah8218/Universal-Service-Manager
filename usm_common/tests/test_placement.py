import pytest
from pydantic import ValidationError

from usm_common.spec import Placement, explain_mismatch, parse_constraint

WIN = {"node_id": "n1", "hostname": "shah-ho-1", "os": "windows", "arch": "amd64",
       "labels": {"role": "nvr", "site": "office"}, "executors": ["process"]}
LINUX = {"node_id": "n2", "hostname": "edge-7", "os": "linux", "arch": "arm64",
         "labels": {"role": "media"}, "executors": ["process", "docker"]}


@pytest.mark.parametrize("text,win,linux", [
    ("os == windows", True, False),
    ("os != windows", False, True),
    ("OS == Windows".lower(), True, False),
    ("arch in [amd64, arm64]", True, True),
    ("arch not in [arm64]", True, False),
    ("label.role == media", False, True),
    ("label.site != lab", True, True),       # missing label counts as "not lab"
    ("label.gpu == true", False, False),
    ("executor == docker", False, True),     # list facts: membership
    ("hostname in ['shah-ho-1']", True, False),
])
def test_constraints(text, win, linux):
    c = parse_constraint(text)
    assert c.matches(WIN) is win
    assert c.matches(LINUX) is linux


@pytest.mark.parametrize("bad", ["os windows", "colour == red", "arch in amd64", "arch in []", ""])
def test_invalid_constraints(bad):
    with pytest.raises(ValueError):
        parse_constraint(bad)


def test_placement_validation_and_matching():
    with pytest.raises(ValidationError):
        Placement(constraints=["nonsense"])
    with pytest.raises(ValidationError):
        Placement(replicas=-1)
    p = Placement(constraints=["os == linux", "executor == docker"])
    assert p.matches(LINUX) and not p.matches(WIN)
    assert explain_mismatch(p.constraints, WIN) == ["os == linux", "executor == docker"]
    pinned = Placement(pinned=["shah-ho-1"])
    assert pinned.matches(WIN) and not pinned.matches(LINUX)
    assert str(parse_constraint("arch in [a,b]")) == "arch in [a, b]"
