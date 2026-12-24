"""What an approval is about.

A request stores only IDs, and the assistant can still edit the thing behind an ID while the
request waits. So the target is read when the request is made, shown to the approver, and read
again at approval: if it differs, nothing runs.
"""

import hashlib
import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from fastapi import FastAPI

from app.mcp_access.actions.base import BOT, ORG, Action, Request
from app.mcp_access.execute import perform

_SHOWN_TEXT = 2000
_SHOWN_ITEMS = 50


@dataclass(frozen=True)
class Look:
    label: str
    route: str  # a GET route; {names} come from the stored arguments
    keys: tuple[str, ...] | None = None  # None: everything except timestamps
    under: str | None = None  # read only this part of the answer
    pick: str | None = None  # argument naming the item wanted from a list
    query: tuple[tuple[str, str], ...] = ()


def _keys(names: str) -> tuple[str, ...]:
    return tuple(names.split())


_META = ORG + "/meta"
_BOT_LOOK = Look(
    "Bot",
    BOT,
    _keys("name status config tone_and_rules published_revision_id"),
)
_SOURCE = Look(
    "File",
    BOT + "/sources/{source_id}",
    _keys("original_name sha256 size_bytes"),
)
_AUTOMATION = Look(
    "Automation",
    _META + "/automations/{automation_id}",
    _keys(
        "name status account_id target_scope target_post_id target_post_url match_type keyword "
        "keywords message_template link_url cooldown_hours delivery_mode comment_reply_enabled "
        "comment_reply_text follow_prompt_title follow_prompt_description "
        "follow_prompt_profile_url follow_prompt_button_label follow_prompt_profile_label"
    ),
)
_CAMPAIGN = Look(
    "Campaign",
    _META + "/whatsapp/campaigns/{campaign_id}",
    _keys(
        "name status account_id template_name template_language variable_mapping "
        "throttle_per_minute scheduled_at total_recipients recipient_count"
    ),
)
_TEMPLATE = Look(
    "Template",
    _META + "/whatsapp/templates/{template_id}",
    _keys("name language category components status"),
)
_WHATSAPP_CONTACT = Look(
    "Customer",
    _META + "/whatsapp/contacts/{contact_id}",
    _keys("name display_name profile_name phone phone_number wa_id consent consent_status"),
)
_CONVERSATION = Look(
    "Conversation",
    ORG + "/conversations/{conversation_id}",
    _keys("channel contact_name visitor_name connection_name contact_id"),
    under="conversation",
)
_MEMBER = Look(
    "Member",
    ORG + "/team/members",
    _keys("user_id email name full_name role org_role location_scope"),
    pick="user_id",
)
_CONTACT = Look(
    "Contact",
    ORG + "/contacts/{contact_id}",
    _keys("display_name name email phone"),
)


def _account(platform: str, path: str) -> Look:
    return Look(
        "Channel",
        f"{_META}/{platform}/{path}/{{account_id}}",
        _keys(
            "name display_name page_name username display_phone_number verified_name "
            "ai_enabled opt_in_welcome_message opt_in_keywords opt_out_keywords"
        ),
    )


LOOKS: dict[str, tuple[Look, ...]] = {
    "update_bot": (_BOT_LOOK,),
    "make_bot_live": (_BOT_LOOK,),
    "archive_bot": (_BOT_LOOK,),
    "replace_knowledge": (_SOURCE,),
    "delete_knowledge": (_SOURCE,),
    "publish_knowledge": (
        Look(
            "Versions",
            BOT + "/revisions",
            _keys("revisions id status published_revision_id"),
        ),
        Look(
            "Draft contents",
            BOT + "/documents",
            _keys("title heading text language priority source_url"),
            query=(("revision", "draft"),),
        ),
    ),
    "update_organization": (Look("Organization", ORG, _keys("name")),),
    "change_role": (_MEMBER,),
    "remove_member": (_MEMBER,),
    "update_whatsapp_channel_ai_settings": (_account("whatsapp", "accounts"),),
    "disconnect_whatsapp_account": (_account("whatsapp", "accounts"),),
    "update_facebook_channel_ai_settings": (_account("facebook", "pages"),),
    "disconnect_facebook_page": (_account("facebook", "pages"),),
    "update_instagram_channel_ai_settings": (_account("instagram", "accounts"),),
    "disconnect_instagram_account": (_account("instagram", "accounts"),),
    "update_automation": (_AUTOMATION,),
    "activate_automation": (_AUTOMATION,),
    "delete_automation": (_AUTOMATION,),
    "update_campaign_draft": (_CAMPAIGN,),
    "start_campaign": (_CAMPAIGN,),
    "resume_campaign": (_CAMPAIGN,),
    "cancel_campaign": (_CAMPAIGN,),
    "submit_whatsapp_template": (_TEMPLATE,),
    "test_send_whatsapp_template": (_TEMPLATE, _WHATSAPP_CONTACT),
    "delete_whatsapp_template": (_TEMPLATE,),
    "create_follow_up": (_CONVERSATION,),
    "cancel_follow_up": (
        Look(
            "Follow-up",
            ORG + "/follow-ups",
            _keys("id conversation_id send_at text status"),
            pick="follow_up_id",
        ),
    ),
    "send_reply": (_CONVERSATION,),
    "take_over_conversation": (_CONVERSATION,),
    "return_conversation_to_ai": (_CONVERSATION,),
    "delete_contact": (_CONTACT,),
    "erase_customer": (
        Look(
            "Person",
            ORG + "/customer-links",
            _keys("id link_id display_name name email phone channel contacts members"),
            pick="link_id",
        ),
    ),
    "grant_whatsapp_consent": (_WHATSAPP_CONTACT,),
    "revoke_whatsapp_consent": (_WHATSAPP_CONTACT,),
}
# The arguments already say everything: there is nothing yet to read.
NOTHING_TO_READ = frozenset({"invite_member"})


def _only(data: Any, keys: tuple[str, ...] | None) -> Any:
    if isinstance(data, list):
        return [item for item in (_only(v, keys) for v in data) if item not in (None, {}, [])]
    if not isinstance(data, dict):
        return data
    kept: dict[str, Any] = {}
    for name, value in data.items():
        if keys is None:
            if not name.endswith("_at"):
                kept[name] = _only(value, keys)
        elif name in keys:
            kept[name] = value
        elif isinstance(value, dict | list):
            inner = _only(value, keys)
            if inner not in ({}, []):
                kept[name] = inner
    return kept


def _find(data: Any, wanted: str) -> Any:
    if isinstance(data, list):
        for item in data:
            found = _find(item, wanted)
            if found is not None:
                return found
    if isinstance(data, dict):
        if wanted in (data.get("id"), data.get("user_id"), data.get("link_id")):
            return data
        return _find(list(data.values()), wanted)
    return None


def _shorten(data: Any) -> Any:
    if isinstance(data, str) and len(data) > _SHOWN_TEXT:
        return data[:_SHOWN_TEXT] + "… (cut)"
    if isinstance(data, list):
        items = [_shorten(v) for v in data[:_SHOWN_ITEMS]]
        if len(data) > _SHOWN_ITEMS:
            items.append(f"… and {len(data) - _SHOWN_ITEMS} more")
        return items
    if isinstance(data, dict):
        return {k: _shorten(v) for k, v in data.items()}
    return data


async def snapshot(
    app: FastAPI, user_id: UUID, action: Action, tenant_id: UUID, args: dict[str, Any]
) -> tuple[dict[str, Any] | None, str | None]:
    """(what to show, fingerprint of the whole target), read as ``user_id``."""
    looks = LOOKS.get(action.name, ())
    if not looks:
        return None, None
    seen: dict[str, Any] = {}
    for look in looks:
        path = look.route.format(**{**args, "tenant_id": tenant_id})
        data = await perform(app, user_id, Request("GET", path, dict(look.query), None, None))
        if look.under is not None and isinstance(data, dict):
            data = data.get(look.under)
        if look.pick is not None:
            data = _find(data, str(args.get(look.pick)))
        seen[look.label] = _only(data, look.keys)
    canonical = json.dumps(seen, sort_keys=True, default=str)
    return _shorten(seen), hashlib.sha256(canonical.encode()).hexdigest()
