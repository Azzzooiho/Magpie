"""Ways of sending alerts. This list is the only place that knows them all."""
from __future__ import annotations

from magpie.alerts.base import Channel
from magpie.alerts.discord import Discord
from magpie.alerts.ntfy import Ntfy
from magpie.config import Config


def channels(config: Config, transport=None) -> list[Channel]:
    return [Discord(config.discord_url, transport), Ntfy(config.ntfy_url, config.ntfy_token, transport)]
