from tortoise import fields
from tortoise.models import Model


class TrainRun(Model):
    """One executed train step (pre_start, install, a named action, ...)."""

    id = fields.IntField(primary_key=True)
    project_id = fields.CharField(max_length=64)
    service_id = fields.CharField(max_length=64)
    name = fields.CharField(max_length=64)  # stage (pre_start, ...) or named action
    reason = fields.CharField(max_length=16)  # manual | restart | crash | boot | deploy | action
    step = fields.IntField()  # 1-based position in the train
    steps = fields.IntField()  # train length
    command = fields.TextField()
    attempt = fields.IntField(default=1)
    ok = fields.BooleanField()
    exit_code = fields.IntField(null=True)
    error = fields.TextField(null=True)
    started_at = fields.DatetimeField()
    duration_s = fields.FloatField()

    class Meta:
        table = "train_runs"
        ordering = ["-id"]
        indexes = (("project_id", "service_id"),)
