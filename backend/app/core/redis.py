from arq.connections import ArqRedis

from app.core.config import Settings


def make_redis(settings: Settings) -> ArqRedis:
    return ArqRedis.from_url(
        settings.redis_url.get_secret_value(),
        socket_connect_timeout=2,
        socket_timeout=2,
    )
