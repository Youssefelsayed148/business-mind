"""Native Facebook lane (Phase D, step D3a): Facebook Login for Business connect, Pages,
the Messenger inbound processor and the native Messenger sender.

Importing this package registers the `facebook/message` processor and the `messenger`
sender. No network and no database work happens at import.
"""

from app.meta.facebook import processors, sender

processors.register()
sender.register()
