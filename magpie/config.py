"""Settings that come from the machine: the product name, paths and .env values."""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

# The only place the product name is written. Change it here.
PRODUCT_NAME = "Magpie"
VERSION = "1.0.0"
DEFAULT_PORT = 6247  # also in scripts/common.sh
KEYS = ("STEAM_API_KEY", "DISCORD_WEBHOOK_URL", "NTFY_URL", "NTFY_TOKEN")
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


def write_env_file(path: Path, changes: dict[str, str]) -> None:
    """Change some values and keep every other line. The file is swapped in one step, readable only by the app."""
    if any(re.search(r"[\s\"'\x00-\x1f]", value) for value in changes.values()):
        raise ValueError("not a plain value")
    lines, left = path.read_text(encoding="utf-8").splitlines() if path.is_file() else [], dict(changes)
    for i, line in enumerate(lines):
        name = line.split("=", 1)[0].strip()
        if "=" in line and name in changes:
            lines[i] = f"{name}={changes[name]}"
            left.pop(name, None)
    lines += [f"{name}={value}" for name, value in left.items()]
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".env.")  # only the owner can read these
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write("\n".join(lines) + "\n")
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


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
    env_file: Path | None = None
    fixed: frozenset[str] = frozenset()  # set by the machine itself, so the .env file can't change them

    @property
    def keys_file(self) -> Path:
        return self.env_file or self.data_dir / ".env"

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
        env_file=env_file.resolve(), fixed=frozenset(k for k in KEYS if os.environ.get(k)),
    )
