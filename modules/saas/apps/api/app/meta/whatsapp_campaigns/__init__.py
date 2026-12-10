"""WhatsApp campaigns and outreach health (Phase D, step D2c).

Importing this package registers the campaign jobs (`meta_whatsapp_campaign_start`,
`meta_whatsapp_campaign_dispatch`, `meta_whatsapp_health_poll`, `meta_whatsapp_template_sync`),
the schedules (health poll, template sync, stale-send reaper, roll-up, watchdog) and the WABA
processors (`whatsapp/template_status`, `whatsapp/phone_quality`, `whatsapp/account_update`)
and the "template in use by an unfinished campaign" delete guard.
No network and no database work happens at import.
"""

from app.meta.whatsapp_campaigns import engine, template_use, waba
from app.meta.whatsapp_campaigns import models as models

engine.register_engine()
waba.register_waba_processors()
template_use.register_template_use_check()
