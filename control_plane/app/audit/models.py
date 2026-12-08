from tortoise import fields
from tortoise.models import Model


class AuditLog(Model):
    """Who did what: logins, node enrollment/connections, every change sent to a node."""

    id = fields.IntField(primary_key=True)
    ts = fields.DatetimeField(auto_now_add=True, db_index=True)
    actor = fields.CharField(max_length=128)  # user:admin | node:shah-ho-1 | system
    action = fields.CharField(max_length=64)  # auth.login | node.enroll | node.connect | node.request ...
    target = fields.CharField(max_length=512)
    outcome = fields.CharField(max_length=16, default="ok")
    detail = fields.TextField(null=True)

    class Meta:
        table = "audit_log"
        ordering = ["-id"]
