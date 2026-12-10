"""Native Instagram lane (Phase D): Unified Login and Instagram Login connect, accounts, the
media picker and the daily token refresh schedule (D5a); DMs into the inbox and bot and the
native Instagram sender (D5b).

Importing this package registers the `meta_instagram_token_refresh` schedule, the
`instagram/message` processor and the `instagram` sender. The comment-to-DM pipeline and the
follow gate register from `app.meta.automations`. No network and no database work happens at
import.
"""

from app.meta.instagram import processors, sender, tokens

processors.register()
sender.register()

__all__ = ["processors", "sender", "tokens"]
