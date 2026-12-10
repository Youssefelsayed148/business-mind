"""Graph transport construction for the Instagram lane (one place, so tests swap the transport).

Instagram talks to three Meta hosts (Many `oauth.py`, `oauth_unified.py`, `accounts.py`,
`token_refresh.py`): `graph.facebook.com/{version}` for Unified Login, `api.instagram.com`
for the Instagram Login code exchange and `graph.instagram.com` (with or without the version)
for the long-lived token, its refresh, the profile and the media list. Every host is fixed
here; nothing from a request or a Meta answer chooses one. All other transport rules (no
redirects, no proxy environment, timeout, safe paths, token placement) are the shared
`HttpxGraphTransport` ones.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Literal

import httpx
from pydantic import SecretStr

from app.core.config import Settings
from app.meta.graph import GraphConfig, GraphTransport, HttpxGraphTransport
from app.meta.whatsapp.client import graph_config as graph_config

Host = Literal["facebook", "instagram", "instagram_versioned", "instagram_api"]

_HOSTS: dict[Host, tuple[str, bool]] = {
    "facebook": ("graph.facebook.com", True),
    "instagram": ("graph.instagram.com", False),
    "instagram_versioned": ("graph.instagram.com", True),
    "instagram_api": ("api.instagram.com", False),
}


def base_url(config: GraphConfig, host: Host) -> str:
    name, versioned = _HOSTS[host]
    return f"https://{name}/{config.api_version}" if versioned else f"https://{name}"


def instagram_login_config(settings: Settings) -> GraphConfig:
    """Instagram Login (legacy) uses the Instagram app; blank falls back to the Meta app."""
    meta = graph_config(settings)
    secret = (
        settings.instagram_app_secret.get_secret_value() if settings.instagram_app_secret else ""
    )
    return GraphConfig(
        api_version=meta.api_version,
        timeout_seconds=meta.timeout_seconds,
        app_id=settings.instagram_app_id.strip() or meta.app_id,
        app_secret=SecretStr(secret.strip()) if secret.strip() else meta.app_secret,
    )


class InstagramHttpxTransport(HttpxGraphTransport):
    """`HttpxGraphTransport` pinned to one of the fixed Instagram hosts above."""

    def __init__(
        self,
        config: GraphConfig,
        host: Host,
        *,
        http_transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(config, http_transport=http_transport)
        self._base_url = base_url(config, host)


TransportFactory = Callable[[GraphConfig, Host], GraphTransport]

# Tests replace this with a factory returning a MockGraphTransport.
transport_factory: TransportFactory = InstagramHttpxTransport


@contextmanager
def graph_transport(config: GraphConfig, host: Host) -> Iterator[GraphTransport]:
    transport = transport_factory(config, host)
    try:
        yield transport
    finally:
        close = getattr(transport, "close", None)
        if callable(close):
            close()
