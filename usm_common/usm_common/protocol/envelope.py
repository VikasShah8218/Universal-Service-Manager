"""Message envelope: every frame on the channel is one JSON object.

    {"v": 1, "id": "01JDX...", "type": "desired_state", "ts": "...", "reply_to": null, "payload": {...}}
"""

import json
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from usm_common.ids import new_ulid
from usm_common.protocol.messages import PAYLOAD_TYPES, Payload

PROTOCOL_VERSION = 1
SUPPORTED_VERSIONS = frozenset({1})
MAX_FRAME_BYTES = 4 * 1024 * 1024  # bulk data goes over HTTPS, not the channel


class ProtocolError(ValueError):
    pass


class Envelope(BaseModel):
    v: int = PROTOCOL_VERSION
    id: str = Field(default_factory=new_ulid)
    type: str
    ts: datetime = Field(default_factory=lambda: datetime.now(UTC))
    reply_to: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)

    @property
    def reliable(self) -> bool:
        cls = PAYLOAD_TYPES.get(self.type)
        return bool(cls and cls.RELIABLE)

    def parsed(self) -> Payload:
        """The payload as its typed model."""
        cls = PAYLOAD_TYPES.get(self.type)
        if cls is None:
            raise ProtocolError(f"unknown message type {self.type!r}")
        try:
            return cls.model_validate(self.payload)
        except ValidationError as e:
            raise ProtocolError(f"invalid {self.type} payload: {e.error_count()} error(s): {e.errors()[0]['msg']}") from e


def make(payload: Payload, reply_to: str | None = None, id: str | None = None) -> Envelope:
    kwargs = {"id": id} if id else {}
    return Envelope(type=payload.TYPE, reply_to=reply_to, payload=payload.model_dump(mode="json"), **kwargs)


def encode(envelope: Envelope) -> str:
    text = envelope.model_dump_json()
    if len(text.encode("utf-8")) > MAX_FRAME_BYTES:
        raise ProtocolError(f"{envelope.type} frame larger than {MAX_FRAME_BYTES} bytes")
    return text


def decode(raw: str | bytes) -> Envelope:
    if len(raw) > MAX_FRAME_BYTES:
        raise ProtocolError("frame too large")
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ProtocolError(f"not JSON: {e}") from e
    if not isinstance(data, dict):
        raise ProtocolError("frame must be a JSON object")
    try:
        env = Envelope.model_validate(data)
    except ValidationError as e:
        raise ProtocolError(f"invalid envelope: {e.errors()[0]['msg']}") from e
    if env.v not in SUPPORTED_VERSIONS:
        raise ProtocolError(f"unsupported protocol version {env.v} (supported: {sorted(SUPPORTED_VERSIONS)})")
    return env


def negotiate(peer_versions: list[int]) -> int:
    """Highest protocol version both sides speak."""
    common = SUPPORTED_VERSIONS & set(peer_versions)
    if not common:
        raise ProtocolError(f"no common protocol version (peer {peer_versions}, us {sorted(SUPPORTED_VERSIONS)})")
    return max(common)
