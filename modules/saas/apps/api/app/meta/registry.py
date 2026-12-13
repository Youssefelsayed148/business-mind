"""Import every Meta lane module once so its schedules, job handlers and processors register.

Lanes add their module to `_MODULES`; importing must have no side effect other than
registration (no network, no database).
"""

import importlib

_MODULES: tuple[str, ...] = (
    "app.meta.webhooks",
    "app.meta.whatsapp",
    "app.meta.compliance.service",
    "app.meta.facebook",
    "app.meta.whatsapp_outreach",
    "app.meta.whatsapp_campaigns",
    "app.meta.automations",
    "app.meta.instagram",
    "app.meta.instagram.comment_poll",
)

_loaded = False


def load_meta_engine() -> None:
    global _loaded
    if _loaded:
        return
    for name in _MODULES:
        importlib.import_module(name)
    _loaded = True
