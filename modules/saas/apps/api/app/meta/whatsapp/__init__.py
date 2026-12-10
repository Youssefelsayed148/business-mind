"""Native WhatsApp lane (Phase D, step D2a): Embedded Signup connect, accounts, inbound
processors, the native sender and the opt-in welcome job.

Importing this package registers the processors (`whatsapp/message`, `whatsapp/status`,
`whatsapp/account_quality`), the `whatsapp` sender and the `meta_whatsapp_opt_in_welcome` job.
No network and no database work happens at import.
"""

from app.meta.whatsapp import models as models
from app.meta.whatsapp import processors, sender

processors.register()
sender.register()
