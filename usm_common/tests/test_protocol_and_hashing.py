import json
from datetime import UTC, datetime

import pytest

from usm_common import protocol as p
from usm_common.hashing import canonical_json, spec_hash
from usm_common.ids import new_ulid, ulid_timestamp_ms
from usm_common.spec import ComponentSpec

COMPONENT = {"id": "web", "source": {"type": "directory", "path": "/srv/web"}, "command": ["python", "main.py"],
             "env": {"B": "2", "A": "1"}}


# ---------------------------------------------------------------- hashing


def test_hash_ignores_key_order_and_model_vs_dict():
    a = ComponentSpec.model_validate(COMPONENT)
    b = ComponentSpec.model_validate({**COMPONENT, "env": {"A": "1", "B": "2"}})
    assert spec_hash(a) == spec_hash(b) == spec_hash(a.model_dump(mode="json", by_alias=True))


def test_hash_changes_with_meaning():
    a = ComponentSpec.model_validate(COMPONENT)
    b = ComponentSpec.model_validate({**COMPONENT, "env": {"A": "1", "B": "3"}})
    assert spec_hash(a) != spec_hash(b)
    assert spec_hash(a, {"secret": 1}) != spec_hash(a, {"secret": 2})


def test_canonical_json_is_compact_and_utf8():
    assert canonical_json({"b": 1, "a": "ü"}) == '{"a":"ü","b":1}'
    with pytest.raises(ValueError):
        canonical_json({"x": float("nan")})


# ---------------------------------------------------------------- ids


def test_ulid_sorts_by_time():
    a, b = new_ulid(1_700_000_000_000), new_ulid(1_700_000_000_001)
    assert len(a) == 26 and a < b
    assert ulid_timestamp_ms(a) == 1_700_000_000_000
    assert new_ulid() != new_ulid()


# ---------------------------------------------------------------- protocol


def hello(**kw) -> p.Hello:
    base = dict(agent_version="3.0.0", protocol_versions=[1], node_id="n1", boot_id="b1",
                hostname="shah-ho-1", os="windows")
    base.update(kw)
    return p.Hello(**base)


def test_roundtrip_typed_payload():
    env = p.make(hello(labels={"role": "nvr"}))
    back = p.decode(p.encode(env))
    assert back.type == "hello" and back.id == env.id
    msg = back.parsed()
    assert isinstance(msg, p.Hello) and msg.labels == {"role": "nvr"}
    assert not back.reliable


def test_desired_state_roundtrip_and_reliability():
    ds = p.DesiredState(node_id="n1", generation=7, components=[
        p.DesiredComponent(key="demo/web/0", application="demo", release=3, spec_hash="h",
                           spec=ComponentSpec.model_validate(COMPONENT),
                           secrets=[p.SecretValue(name="pw", version=1, value="x")]),
    ])
    env = p.decode(p.encode(p.make(ds)))
    assert env.reliable
    parsed = env.parsed()
    assert parsed.generation == 7 and parsed.components[0].executor == "process"
    assert parsed.components[0].spec.command == ["python", "main.py"]


def test_every_payload_type_is_registered_once():
    assert set(p.PAYLOAD_TYPES) == {
        "hello", "welcome", "heartbeat", "ack", "desired_state", "command", "command_result",
        "status_report", "event", "metrics", "log_subscribe", "log_unsubscribe", "log_chunk",
        "http_request", "http_response",
    }


def test_newer_peer_fields_are_ignored():
    raw = json.loads(p.encode(p.make(p.Heartbeat(uptime_s=1))))
    raw["payload"]["something_new"] = 42
    assert p.decode(json.dumps(raw)).parsed().uptime_s == 1


@pytest.mark.parametrize("raw,match", [
    ("not json", "not JSON"),
    ("[1, 2]", "JSON object"),
    ('{"v": 99, "type": "hello"}', "unsupported protocol version"),
    ('{"v": 1}', "invalid envelope"),
])
def test_decode_errors(raw, match):
    with pytest.raises(p.ProtocolError, match=match):
        p.decode(raw)


def test_unknown_type_and_bad_payload():
    with pytest.raises(p.ProtocolError, match="unknown message type"):
        p.Envelope(type="nope").parsed()
    with pytest.raises(p.ProtocolError, match="invalid hello payload"):
        p.Envelope(type="hello", payload={"node_id": "x"}).parsed()


def test_frame_size_limit():
    big = p.LogChunk(subscription_id="s", lines=[p.LogLine(text="x" * 1024)] * (p.MAX_FRAME_BYTES // 1000))
    with pytest.raises(p.ProtocolError, match="larger than"):
        p.encode(p.make(big))


def test_negotiate():
    assert p.negotiate([1, 2]) == 1
    with pytest.raises(p.ProtocolError):
        p.negotiate([5])


def test_reply_to_and_event():
    cmd = p.make(p.Command(command_id="c1", action="restart", target="demo/web/0", actor="user:admin"))
    res = p.make(p.CommandResult(command_id="c1", ok=True), reply_to=cmd.id)
    assert res.reply_to == cmd.id
    ev = p.Event(event_id=new_ulid(), ts=datetime.now(UTC), kind="crash", severity="error", message="exit 1")
    assert p.decode(p.encode(p.make(ev))).parsed().severity == "error"
