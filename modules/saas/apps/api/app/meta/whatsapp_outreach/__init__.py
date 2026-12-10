"""WhatsApp outreach lane (Phase D, step D2b): contacts and the consent ledger, the public
opt-in link, message templates (draft, submit, sync, delete, preview, test send) and
message QR codes.

Importing this package registers the QR tag lookup used by keyword consent
(`app.meta.whatsapp.consent.qr_tag_resolver`). No network and no database work at import.
"""

from app.meta.whatsapp import consent as _consent
from app.meta.whatsapp_outreach import models as models
from app.meta.whatsapp_outreach import qr_service

_consent.qr_tag_resolver = qr_service.tag_is_active
