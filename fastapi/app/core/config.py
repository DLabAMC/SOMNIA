import os

ALGORITHM = "HS256"


def _require_env(name: str) -> str:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        raise RuntimeError(
            f"Required environment variable {name} is not set. "
            "Copy .env.example to .env and fill in values."
        )
    return value


SECRET_KEY = _require_env("SECRET_KEY")
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "300"))

REDIS_HOST = os.getenv("REDIS_HOST", "redis")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
REDIS_PASSWORD = _require_env("REDIS_PASSWORD")


def redis_url() -> str:
    return f"redis://:{REDIS_PASSWORD}@{REDIS_HOST}:{REDIS_PORT}"
