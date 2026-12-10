"""Explicit configuration for the Graph clients.

Graph code never reads ``get_settings()``: the caller builds one ``GraphConfig`` from its
settings and passes it in. That keeps the clients pure and lets tests pin every value.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from pydantic import SecretStr

GRAPH_HOST = "graph.facebook.com"
_API_VERSION = re.compile(r"^v\d{1,3}\.\d{1,3}$")
MAX_TIMEOUT_SECONDS = 120.0


def _empty_secret() -> SecretStr:
    return SecretStr("")


@dataclass(frozen=True)
class GraphConfig:
    """Graph API version, request timeout and the Facebook app credentials.

    ``mock_sends`` mirrors Many's ``META_MOCK_PRIVATE_REPLIES``: message sends return a
    fake success without any HTTP call. Management and OAuth calls are never mocked by it.
    """

    api_version: str
    timeout_seconds: float = 30.0
    app_id: str = ""
    app_secret: SecretStr = field(default_factory=_empty_secret, repr=False)
    mock_sends: bool = False

    def __post_init__(self) -> None:
        if not _API_VERSION.fullmatch(self.api_version):
            raise ValueError("api_version must look like 'v26.0'")
        if not 0 < self.timeout_seconds <= MAX_TIMEOUT_SECONDS:
            raise ValueError(f"timeout_seconds must be in (0, {MAX_TIMEOUT_SECONDS:g}]")

    @property
    def base_url(self) -> str:
        return f"https://{GRAPH_HOST}/{self.api_version}"

    @property
    def has_app_credentials(self) -> bool:
        return bool(self.app_id) and bool(self.app_secret.get_secret_value())

    def app_access_token(self) -> str:
        """``{app_id}|{app_secret}``, the app token Graph accepts for ``debug_token``."""
        return f"{self.app_id}|{self.app_secret.get_secret_value()}"
