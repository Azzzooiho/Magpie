"""Settings that come from the machine: the product name, paths and .env values."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# The only place the product name is written. Change it here.
PRODUCT_NAME = "Magpie"
VERSION = "0.6.0"
DEFAULT_PORT = 6247  # also in scripts/common.sh
OLD_PORT = 8420      # the default before 0.3.1
USER_AGENT = f"{PRODUCT_NAME}/{VERSION} (self-hosted game price watcher)"


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def keep_old_port() -> bool:
    """An install from before the default changed stays where its owner expects it."""
    path = Path(os.environ.get("MAGPIE_ENV_FILE", ".env"))
    if "MAGPIE_PORT" in os.environ or not path.is_file() or read_env_file(path).get("MAGPIE_PORT"):
        return False
    with path.open("a", encoding="utf-8") as file:
        file.write(f"\nMAGPIE_PORT={OLD_PORT}\n")
    return True


@dataclass(frozen=True)
class Config:
    data_dir: Path
    steam_api_key: str = field(default="", repr=False)  # repr=False keeps it out of logs
    discord_url: str = field(default="", repr=False)
    ntfy_url: str = field(default="", repr=False)
    ntfy_token: str = field(default="", repr=False)
    host: str = "0.0.0.0"
    port: int = DEFAULT_PORT
    allow_public: bool = False
    secure_cookie: bool = False
    run_worker: bool = True

    @property
    def db_path(self) -> Path:
        return self.data_dir / "magpie.db"

    @property
    def backup_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def cover_dir(self) -> Path:
        return self.data_dir / "covers"


def load_config() -> Config:
    """Real environment variables win over the .env file."""
    env_file = Path(os.environ.get("MAGPIE_ENV_FILE", ".env"))
    values = {**read_env_file(env_file), **os.environ}

    def flag(name: str) -> bool:
        return values.get(name, "").strip().lower() in {"1", "true", "yes", "on"}

    return Config(
        data_dir=Path(values.get("MAGPIE_DATA_DIR") or "data").resolve(),
        steam_api_key=values.get("STEAM_API_KEY", "").strip(),
        discord_url=values.get("DISCORD_WEBHOOK_URL", "").strip(),
        ntfy_url=values.get("NTFY_URL", "").strip(),
        ntfy_token=values.get("NTFY_TOKEN", "").strip(),
        host=values.get("MAGPIE_HOST") or "0.0.0.0",
        port=int(values.get("MAGPIE_PORT") or DEFAULT_PORT),
        allow_public=flag("MAGPIE_ALLOW_PUBLIC"),
        secure_cookie=flag("MAGPIE_SECURE_COOKIE"),
    )
