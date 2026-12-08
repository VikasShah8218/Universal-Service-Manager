"""Canonical JSON and spec hashes.

The agent redeploys a component only when its spec hash changes, so the hash must
be stable: same meaning -> same bytes (sorted keys, no whitespace, UTF-8,
pydantic models dumped in JSON mode with aliases).
"""

import hashlib
import json
from typing import Any

from pydantic import BaseModel


def _plain(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json", by_alias=True)
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    if isinstance(value, set | frozenset):
        return sorted(_plain(v) for v in value)
    return value


def canonical_json(value: Any) -> str:
    return json.dumps(_plain(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def spec_hash(*parts: Any) -> str:
    """Hash of one or more spec parts, e.g. spec_hash(component, resolved_env, secret_versions)."""
    return sha256_hex(canonical_json(list(parts)))
