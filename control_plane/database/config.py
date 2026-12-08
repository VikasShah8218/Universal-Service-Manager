from settings.settings import settings

APP_MODELS = [
    "app.auth.models",
    "app.nodes.models",
    "app.audit.models",
]

TORTOISE_ORM = {
    "connections": {"default": settings.db_url},
    "apps": {"models": {"models": APP_MODELS, "default_connection": "default"}},
    "use_tz": True,
    "timezone": "UTC",
}
