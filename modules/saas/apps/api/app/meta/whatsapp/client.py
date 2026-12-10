"""Graph client construction for the WhatsApp lane (one place, so tests swap the transport)."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from pydantic import SecretStr

from app.core.config import Settings
from app.meta.graph import GraphConfig, GraphTransport, HttpxGraphTransport


def graph_config(settings: Settings) -> GraphConfig:
    """GraphConfig from settings; the FIRST META_APP_SECRETS entry is the active app secret."""
    secrets = settings.meta_app_secrets.get_secret_value() if settings.meta_app_secrets else ""
    first = next((part.strip() for part in secrets.split(",") if part.strip()), "")
    return GraphConfig(
        api_version=settings.meta_graph_api_version,
        timeout_seconds=settings.meta_graph_timeout_seconds,
        app_id=settings.meta_app_id,
        app_secret=SecretStr(first),
    )


TransportFactory = Callable[[GraphConfig], GraphTransport]

# Tests replace this with a factory returning a MockGraphTransport.
transport_factory: TransportFactory = HttpxGraphTransport


@contextmanager
def graph_transport(config: GraphConfig) -> Iterator[GraphTransport]:
    transport = transport_factory(config)
    try:
        yield transport
    finally:
        close = getattr(transport, "close", None)
        if callable(close):
            close()
