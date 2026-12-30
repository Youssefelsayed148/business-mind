"""Every acting tool, by name. One module per group of areas, each exporting ``ACTIONS``."""

from importlib import import_module

from app.mcp_access.actions.base import AREAS, Action

_MODULES = ("bots", "channels", "inbox")


def _load() -> dict[str, Action]:
    found: dict[str, Action] = {}
    for module in _MODULES:
        for action in import_module(f"{__name__}.{module}").ACTIONS:
            if action.name in found or action.area not in AREAS:
                raise RuntimeError(f"Bad MCP action: {action.name}")
            found[action.name] = action
    return found


ACTIONS = _load()
