"""Blocks deleting a WhatsApp template while an unfinished campaign of the same number uses it.

Many's rule (``whatsapp_template_service.delete_template_by_name``): Meta deletes a template by
name, so any language of that name counts. Registered into the outreach template service's
``in_use_checks`` when the campaigns package is imported.
"""

from sqlalchemy import exists, select
from sqlalchemy.orm import Session as OrmSession

from app.db.models import MetaChannelAccount
from app.meta.whatsapp_campaigns.models import WhatsappCampaign
from app.meta.whatsapp_outreach import template_service
from app.meta.whatsapp_outreach.models import WhatsappTemplate

FINISHED_CAMPAIGN_STATUSES = ("completed", "cancelled", "failed")


def template_used_by_unfinished_campaign(db: OrmSession, template: WhatsappTemplate) -> bool:
    return bool(
        db.scalar(
            select(
                exists().where(
                    WhatsappCampaign.tenant_id == template.tenant_id,
                    WhatsappCampaign.account_id == MetaChannelAccount.id,
                    MetaChannelAccount.tenant_id == template.tenant_id,
                    MetaChannelAccount.connection_id == template.connection_id,
                    WhatsappCampaign.template_name == template.name,
                    WhatsappCampaign.status.notin_(FINISHED_CAMPAIGN_STATUSES),
                )
            )
        )
    )


def register_template_use_check() -> None:
    if template_used_by_unfinished_campaign not in template_service.in_use_checks:
        template_service.in_use_checks.append(template_used_by_unfinished_campaign)
