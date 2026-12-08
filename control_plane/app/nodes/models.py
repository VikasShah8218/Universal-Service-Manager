from tortoise import fields
from tortoise.models import Model


class Node(Model):
    """A server running the USM agent, enrolled to this Central Manager."""

    id = fields.CharField(max_length=26, primary_key=True)  # ULID
    name = fields.CharField(max_length=64, unique=True)
    hostname = fields.CharField(max_length=255, default="")
    os = fields.CharField(max_length=16, default="")
    os_version = fields.CharField(max_length=64, default="")
    arch = fields.CharField(max_length=32, default="")
    agent_version = fields.CharField(max_length=32, default="")
    labels = fields.JSONField(default=dict)
    facts = fields.JSONField(default=dict)  # last `hello` from the agent
    secret_hash = fields.CharField(max_length=64)
    enrolled_at = fields.DatetimeField(auto_now_add=True)
    last_seen_at = fields.DatetimeField(null=True)
    last_heartbeat = fields.JSONField(null=True)
    last_status = fields.JSONField(null=True)  # agent's /status document (projects + services)
    last_status_at = fields.DatetimeField(null=True)

    class Meta:
        table = "nodes"
        ordering = ["name"]


class EnrollmentToken(Model):
    """Single-use token that lets one agent enroll. Only its SHA-256 is stored."""

    id = fields.IntField(primary_key=True)
    token_hash = fields.CharField(max_length=64, unique=True)
    name = fields.CharField(max_length=64, null=True)  # node name to use (default: agent hostname)
    labels = fields.JSONField(default=dict)
    created_by = fields.CharField(max_length=64)
    created_at = fields.DatetimeField(auto_now_add=True)
    expires_at = fields.DatetimeField()
    used_at = fields.DatetimeField(null=True)
    node_id = fields.CharField(max_length=26, null=True)

    class Meta:
        table = "enrollment_tokens"
        ordering = ["-id"]
