"""Acting tools: channels and automations, WhatsApp campaigns and templates.

There is no connect-link tool: the connect routes return values for a Meta login that only
the web page that started it can finish, not a link a person can open.
"""

from collections.abc import Mapping
from typing import Any

from app.mcp_access.actions.base import ORG, Action

_META = ORG + "/meta"
_AUTOMATIONS = _META + "/automations"
_AUTOMATION = _AUTOMATIONS + "/{automation_id}"
_WHATSAPP = _META + "/whatsapp"
_CAMPAIGNS = _WHATSAPP + "/campaigns"
_CAMPAIGN = _CAMPAIGNS + "/{campaign_id}"
_TEMPLATES = _WHATSAPP + "/templates"
_TEMPLATE = _TEMPLATES + "/{template_id}"

Properties = Mapping[str, Mapping[str, Any]]

_TEXT = {"type": "string"}
_BOOL = {"type": "boolean"}
_WORDS = {"type": "array", "items": _TEXT, "maxItems": 20}
_OBJECT = {"type": "object"}

# No status or enabled field: a new automation is always a draft.
_AUTOMATION_FIELDS: Properties = {
    "name": _TEXT,
    "description": _TEXT,
    "target_scope": {"type": "string", "enum": ["any_post", "specific_post"]},
    "target_post_id": _TEXT,
    "target_post_label": _TEXT,
    "target_post_url": _TEXT,
    "match_type": {"type": "string", "enum": ["contains", "exact", "starts_with"]},
    "message_template": {
        "type": "string",
        "description": "The direct message. May use {{username}} and {{link}}.",
    },
    "link_url": _TEXT,
    "cooldown_hours": {"type": "integer", "minimum": 0, "maximum": 8760},
    "delivery_mode": {"type": "string", "enum": ["instant", "follow_prompt"]},
    "comment_reply_enabled": _BOOL,
    "comment_reply_text": _TEXT,
    "follow_prompt_title": {"type": "string", "maxLength": 80},
    "follow_prompt_description": {"type": "string", "maxLength": 80},
    "follow_prompt_profile_url": _TEXT,
    "follow_prompt_button_label": {"type": "string", "maxLength": 20},
    "follow_prompt_profile_label": {"type": "string", "maxLength": 20},
}

# No scheduled_at: setting it would schedule the campaign.
_CAMPAIGN_FIELDS: Properties = {
    "name": _TEXT,
    "template_name": _TEXT,
    "template_language": {"type": "string", "description": "For example en_US or ar."},
    "throttle_per_minute": {"type": "integer", "minimum": 1, "maximum": 1000},
    "variable_mapping": _OBJECT,
}

_TEMPLATE_FIELDS: Properties = {
    "name": {"type": "string", "description": "Lower case letters, digits and underscores."},
    "language": {"type": "string", "description": "For example en_US or ar."},
    "category": {"type": "string", "enum": ["marketing", "utility", "authentication"]},
    "components": {"type": "array", "items": _OBJECT, "maxItems": 10},
}

_VARIABLES = {
    "type": ["array", "object"],
    "description": "Values for the template's placeholders.",
}

_AUTOMATION_ID = "automation_id comes from list_automations."
_CAMPAIGN_ID = "campaign_id comes from list_campaigns."
_TEMPLATE_ID = "template_id comes from list_whatsapp_templates."
_ACCOUNT_ID = "account_id is a Meta account ID from list_channels."


def _channel(platform: str, path: str, extra: Properties) -> tuple[Action, Action]:
    """AI settings and disconnect for one platform. Both change what customers receive."""
    route = f"{_META}/{platform}/{path}/{{account_id}}"
    name = f"{platform}_{'page' if platform == 'facebook' else 'account'}"
    return (
        Action(
            name=f"update_{platform}_channel_ai_settings",
            area="channels",
            description=f"Change the bot's replies on one {platform} channel. {_ACCOUNT_ID}",
            method="PATCH",
            route=route + "/ai-settings",
            body={"ai_enabled": _BOOL, **extra},
            approval=True,
        ),
        Action(
            name=f"disconnect_{name}",
            area="channels",
            description=f"Disconnect one {platform} channel; it stops receiving and sending. "
            + _ACCOUNT_ID,
            method="DELETE",
            route=route,
            approval=True,
        ),
    )


ACTIONS: tuple[Action, ...] = (
    *_channel(
        "whatsapp",
        "accounts",
        {
            "opt_in_welcome_message": _TEXT,
            "opt_in_keywords": _WORDS,
            "opt_out_keywords": _WORDS,
        },
    ),
    *_channel("facebook", "pages", {}),
    *_channel("instagram", "accounts", {}),
    Action(
        name="get_automation",
        area="channels",
        description=f"One comment automation with its keywords and results. {_AUTOMATION_ID}",
        method="GET",
        route=_AUTOMATION,
    ),
    Action(
        name="create_automation",
        area="channels",
        description=f"Create a draft comment automation; it sends nothing. {_ACCOUNT_ID}",
        method="POST",
        route=_AUTOMATIONS,
        body={
            "account_id": _TEXT,
            "keywords": {"type": "array", "items": _TEXT, "maxItems": 50},
            **_AUTOMATION_FIELDS,
        },
        required=("account_id", "name"),
    ),
    Action(
        name="update_automation",
        area="channels",
        description=f"Edit an automation, which may be live. {_AUTOMATION_ID}",
        method="PATCH",
        route=_AUTOMATION,
        body=_AUTOMATION_FIELDS,
        approval=True,
    ),
    Action(
        name="simulate_automation",
        area="channels",
        description=f"Test a sample comment against an automation; nothing is sent. "
        f"{_AUTOMATION_ID}",
        method="POST",
        route=_AUTOMATION + "/simulate",
        body={"comment_text": _TEXT, "username": _TEXT, "post_id": _TEXT},
        required=("comment_text",),
    ),
    Action(
        name="pause_automation",
        area="channels",
        description=f"Turn an automation off. {_AUTOMATION_ID}",
        method="POST",
        route=_AUTOMATION + "/pause",
    ),
    Action(
        name="activate_automation",
        area="channels",
        description=f"Turn an automation on so it messages commenters. {_AUTOMATION_ID}",
        method="POST",
        route=_AUTOMATION + "/activate",
        approval=True,
    ),
    Action(
        name="delete_automation",
        area="channels",
        description=f"Delete an automation and its keywords. {_AUTOMATION_ID}",
        method="DELETE",
        route=_AUTOMATION,
        approval=True,
    ),
    Action(
        name="get_campaign",
        area="campaigns",
        description=f"One WhatsApp campaign. {_CAMPAIGN_ID}",
        method="GET",
        route=_CAMPAIGN,
    ),
    Action(
        name="create_campaign_draft",
        area="campaigns",
        description=f"Create an unscheduled WhatsApp campaign draft. {_ACCOUNT_ID} "
        "Template names come from list_whatsapp_templates.",
        method="POST",
        route=_CAMPAIGNS,
        body={"account_id": _TEXT, **_CAMPAIGN_FIELDS},
        required=("account_id", "name", "template_name", "template_language"),
    ),
    Action(
        name="update_campaign_draft",
        area="campaigns",
        # The route also edits a scheduled campaign, or one whose start is already queued.
        description=f"Edit a campaign that is a draft or scheduled. {_CAMPAIGN_ID}",
        method="PATCH",
        route=_CAMPAIGN,
        body=_CAMPAIGN_FIELDS,
        approval=True,
    ),
    Action(
        name="dry_run_campaign",
        area="campaigns",
        description=f"Count who would receive a campaign; nothing is sent. {_CAMPAIGN_ID}",
        method="POST",
        route=_CAMPAIGN + "/dry-run",
        body={"variable_mapping": _OBJECT},
    ),
    Action(
        name="pause_campaign",
        area="campaigns",
        description=f"Pause a running campaign. {_CAMPAIGN_ID}",
        method="POST",
        route=_CAMPAIGN + "/pause",
    ),
    Action(
        name="start_campaign",
        area="campaigns",
        description=f"Send a campaign to its audience. {_CAMPAIGN_ID}",
        method="POST",
        route=_CAMPAIGN + "/start",
        approval=True,
    ),
    Action(
        name="resume_campaign",
        area="campaigns",
        description=f"Resume a paused campaign. {_CAMPAIGN_ID}",
        method="POST",
        route=_CAMPAIGN + "/resume",
        body={"note": {"type": "string", "description": "Why it is safe to resume."}},
        required=("note",),
        approval=True,
    ),
    Action(
        name="cancel_campaign",
        area="campaigns",
        description=f"Cancel a campaign for good. {_CAMPAIGN_ID}",
        method="POST",
        route=_CAMPAIGN + "/cancel",
        approval=True,
    ),
    Action(
        name="list_whatsapp_templates",
        area="campaigns",
        description=f"WhatsApp message templates and their Meta status. {_ACCOUNT_ID}",
        method="GET",
        route=_TEMPLATES,
        query={"account_id": _TEXT, "template_status": _TEXT},
    ),
    Action(
        name="get_whatsapp_template",
        area="campaigns",
        description=f"One WhatsApp template with its content. {_TEMPLATE_ID}",
        method="GET",
        route=_TEMPLATE,
    ),
    Action(
        name="create_whatsapp_template",
        area="campaigns",
        description=f"Save a template draft; it is not sent to Meta. {_ACCOUNT_ID}",
        method="POST",
        route=_TEMPLATES,
        body={"account_id": _TEXT, **_TEMPLATE_FIELDS},
        required=("account_id", "name", "language", "category"),
    ),
    Action(
        name="update_whatsapp_template",
        area="campaigns",
        description=f"Edit a draft or rejected template. {_TEMPLATE_ID}",
        method="PATCH",
        route=_TEMPLATE,
        body=_TEMPLATE_FIELDS,
    ),
    Action(
        name="submit_whatsapp_template",
        area="campaigns",
        description=f"Submit a template to Meta for review. {_TEMPLATE_ID}",
        method="POST",
        route=_TEMPLATE + "/submit",
        approval=True,
    ),
    Action(
        name="test_send_whatsapp_template",
        area="campaigns",
        description=f"Send a template to one contact. {_TEMPLATE_ID} "
        "contact_id comes from list_whatsapp_contacts (inbox area).",
        method="POST",
        route=_TEMPLATE + "/test-send",
        body={"contact_id": _TEXT, "variables": _VARIABLES},
        required=("contact_id",),
        approval=True,
    ),
    Action(
        name="delete_whatsapp_template",
        area="campaigns",
        description=f"Delete a template, also at Meta if it was submitted. {_TEMPLATE_ID}",
        method="DELETE",
        route=_TEMPLATE,
        approval=True,
    ),
)
