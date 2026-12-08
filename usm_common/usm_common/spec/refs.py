"""`${secret:name}` references inside specs.

Secrets are never stored in specs: a value like "${secret:nvr/db_password}" is
resolved on the node, at start time, from what central delivered.
"""

import re
from typing import Any

from pydantic import BaseModel

SECRET_REF = re.compile(r"\$\{secret:(?P<name>[A-Za-z0-9_./-]{1,200})\}")


def find_secret_refs(value: Any) -> set[str]:
    """All secret names referenced anywhere in a spec / dict / list / string."""
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json", by_alias=True)
    found: set[str] = set()
    if isinstance(value, str):
        found.update(m["name"] for m in SECRET_REF.finditer(value))
    elif isinstance(value, dict):
        for k, v in value.items():
            found |= find_secret_refs(k)
            found |= find_secret_refs(v)
    elif isinstance(value, list | tuple):
        for v in value:
            found |= find_secret_refs(v)
    return found


class MissingSecret(KeyError):
    pass


def resolve_secret_refs(text: str, secrets: dict[str, str]) -> str:
    def sub(m: re.Match) -> str:
        name = m["name"]
        if name not in secrets:
            raise MissingSecret(name)
        return secrets[name]

    return SECRET_REF.sub(sub, text)
