"""Graph client construction for the Facebook lane (one place, so tests swap the transport)."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from app.meta.graph import GraphConfig, GraphTransport, HttpxGraphTransport
from app.meta.whatsapp.client import graph_config as graph_config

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
