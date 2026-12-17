from __future__ import annotations

from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


def _compose_services() -> dict[str, dict]:
    data = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = data.get("services")
    assert isinstance(services, dict) and services, "docker-compose.yml must define services"
    return services


def test_every_compose_service_restarts_after_reboot() -> None:
    services = _compose_services()
    missing = {
        name: config.get("restart") if isinstance(config, dict) else config
        for name, config in services.items()
        if not (isinstance(config, dict) and config.get("restart") == "unless-stopped")
    }
    assert not missing, (
        "every service in docker-compose.yml must set restart: unless-stopped "
        f"so it comes back after a server reboot; got: {missing}"
    )
