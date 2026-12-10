"""Native Meta webhook receiver (Phase D1b): verify, store, dedupe, enqueue, process.

Importing the package registers the `meta_webhook_process` job and the recovery and retention
schedules (no network, no database), as `app.meta.registry` expects.
"""

from app.meta.webhooks import processing, recovery, retention

__all__ = ["processing", "recovery", "retention"]
