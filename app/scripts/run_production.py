from dataclasses import dataclass
import os
from typing import Mapping

import uvicorn


@dataclass(frozen=True)
class ProductionServerConfig:
    host: str
    port: int
    workers: int
    forwarded_allow_ips: str


def _bounded_integer(
    environment: Mapping[str, str],
    name: str,
    *,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    raw_value = environment.get(name, str(default))
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise RuntimeError(f"{name} 必须是整数。") from exc
    if value < minimum or value > maximum:
        raise RuntimeError(f"{name} 必须在 {minimum} 至 {maximum} 之间。")
    return value


def read_production_server_config(
    environment: Mapping[str, str] | None = None,
) -> ProductionServerConfig:
    values = environment if environment is not None else os.environ
    return ProductionServerConfig(
        host=values.get("APP_HOST", "0.0.0.0"),
        port=_bounded_integer(values, "PORT", default=8000, minimum=1, maximum=65535),
        workers=_bounded_integer(values, "WEB_CONCURRENCY", default=1, minimum=1, maximum=16),
        forwarded_allow_ips=values.get("FORWARDED_ALLOW_IPS", "127.0.0.1"),
    )


def main() -> None:
    config = read_production_server_config()
    uvicorn.run(
        "app.main:app",
        host=config.host,
        port=config.port,
        workers=config.workers,
        proxy_headers=True,
        forwarded_allow_ips=config.forwarded_allow_ips,
        timeout_graceful_shutdown=30,
    )


if __name__ == "__main__":
    main()
