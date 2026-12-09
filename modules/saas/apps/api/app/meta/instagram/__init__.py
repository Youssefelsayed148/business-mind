"""Native Instagram lane (Phase D, step D5a): Unified Login and Instagram Login connect,
accounts, the media picker and the daily token refresh schedule.

Importing this package registers the `meta_instagram_token_refresh` schedule. No network and
no database work happens at import. Messaging and comment-to-DM come in D5b.
"""

from app.meta.instagram import tokens

__all__ = ["tokens"]
