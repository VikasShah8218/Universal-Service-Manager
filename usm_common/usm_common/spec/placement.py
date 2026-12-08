"""Where a component runs: replicas and node constraints.

Constraint syntax (one per string, all must match):

    os == windows
    arch in [amd64, arm64]
    label.role == nvr
    label.site != lab
    executor == docker          # list-valued facts match by membership
    hostname not in [old-box]

Node facts are a flat-ish dict:
    {"node_id": ..., "hostname": ..., "os": "windows", "arch": "amd64",
     "labels": {"role": "nvr"}, "executors": ["process", "docker"]}
"""

import re
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import Field, field_validator

from usm_common.spec.base import Strict

_CONSTRAINT = re.compile(
    r"^\s*(?P<key>[a-z_]+(?:\.[A-Za-z0-9_.-]+)?)\s*(?P<op>==|!=|not\s+in|in)\s*(?P<value>.+?)\s*$"
)
FACT_KEYS = {"node_id", "hostname", "os", "arch", "executor"}


@dataclass(frozen=True)
class Constraint:
    key: str
    op: str  # == | != | in | not in
    values: tuple[str, ...]

    def matches(self, facts: dict[str, Any]) -> bool:
        actual = _lookup(facts, self.key)
        actual_set = {str(a).lower() for a in actual} if isinstance(actual, list | tuple | set) else (
            set() if actual is None else {str(actual).lower()}
        )
        hit = bool(actual_set & {v.lower() for v in self.values})
        return hit if self.op in ("==", "in") else not hit

    def __str__(self) -> str:
        if self.op in ("in", "not in"):
            return f"{self.key} {self.op} [{', '.join(self.values)}]"
        return f"{self.key} {self.op} {self.values[0]}"


def _lookup(facts: dict[str, Any], key: str) -> Any:
    if key.startswith("label."):
        return (facts.get("labels") or {}).get(key[6:])
    if key == "executor":
        return facts.get("executors") or []
    return facts.get(key)


def parse_constraint(text: str) -> Constraint:
    m = _CONSTRAINT.match(text)
    if not m:
        raise ValueError(f"invalid constraint {text!r} (expected e.g. 'os == windows' or 'label.role in [a, b]')")
    key, op, raw = m["key"], re.sub(r"\s+", " ", m["op"]), m["value"]
    if key not in FACT_KEYS and not key.startswith("label."):
        raise ValueError(f"unknown constraint key {key!r} (use {sorted(FACT_KEYS)} or label.<name>)")
    if op in ("in", "not in"):
        if not (raw.startswith("[") and raw.endswith("]")):
            raise ValueError(f"constraint {text!r}: '{op}' needs a list like [a, b]")
        values = tuple(v.strip().strip("'\"") for v in raw[1:-1].split(",") if v.strip())
        if not values:
            raise ValueError(f"constraint {text!r}: empty list")
    else:
        values = (raw.strip("'\""),)
    return Constraint(key, op, values)


def explain_mismatch(constraints: list[str], facts: dict[str, Any]) -> list[str]:
    """Constraints the node does NOT satisfy (empty list = node is eligible)."""
    return [c for c in constraints if not parse_constraint(c).matches(facts)]


class Placement(Strict):
    # an int, or "per_node" = one instance on every matching node
    replicas: int | Literal["per_node"] = 1
    constraints: list[str] = Field(default_factory=list)
    pinned: list[str] = Field(default_factory=list)  # node ids/names: run exactly there

    @field_validator("replicas")
    @classmethod
    def check_replicas(cls, v: int | str) -> int | str:
        if isinstance(v, int) and not 0 <= v <= 1000:
            raise ValueError("replicas must be between 0 and 1000")
        return v

    @field_validator("constraints")
    @classmethod
    def check_constraints(cls, v: list[str]) -> list[str]:
        for c in v:
            parse_constraint(c)
        return v

    def matches(self, facts: dict[str, Any]) -> bool:
        if self.pinned and facts.get("node_id") not in self.pinned and facts.get("hostname") not in self.pinned:
            return False
        return not explain_mismatch(self.constraints, facts)
