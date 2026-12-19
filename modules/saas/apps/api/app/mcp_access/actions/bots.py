"""Acting tools: bots, their knowledge, and the organization's team.

Direct tools only prepare things. Whatever customers would see, a file's removal or a change of
who has access waits for a person.
"""

from typing import Any

from app.mcp_access.actions.base import BOT, ORG, Action

_TEXT: dict[str, Any] = {"type": "string"}
_NAME: dict[str, Any] = {"type": "string", "minLength": 1, "maxLength": 100}
_LANGUAGE: dict[str, Any] = {"type": "string", "enum": ["en", "ar"]}
_ROLE: dict[str, Any] = {"type": "string", "enum": ["owner", "admin", "manager", "agent", "viewer"]}
_LOCATION_SCOPE: dict[str, Any] = {"type": "string", "enum": ["all", "limited"]}
_IDS: dict[str, Any] = {"type": "array", "items": _TEXT, "maxItems": 100}
_CONFIG: dict[str, Any] = {
    "type": "object",
    "description": "Only the settings to change; get_bot shows the current ones.",
    "properties": {
        "assistant_name": _NAME,
        "business_name": _NAME,
        "business_description": {"type": "string", "maxLength": 1000},
        "welcome_message": {"type": "object", "properties": {"en": _TEXT, "ar": _TEXT}},
        "opening_questions": {"type": "array", "items": _TEXT, "maxItems": 10},
        "default_language": _LANGUAGE,
        "knowledge_language": _LANGUAGE,
        "support_email": _TEXT,
        "support_phone": _TEXT,
        "colour": {"type": "string", "description": "Hex, for example #1a2b3c."},
        "avatar": {"type": "string", "description": "A public http(s) URL."},
        "position": {"type": "string", "enum": ["left", "right"]},
        "handoff_enabled": {"type": "boolean"},
        "handoff_after_unanswered": {"type": "integer", "minimum": 1, "maximum": 3},
        "handoff_keywords_en": {"type": "array", "items": _TEXT, "maxItems": 20},
        "handoff_keywords_ar": {"type": "array", "items": _TEXT, "maxItems": 20},
        "allowed_domains": {"type": "array", "items": _TEXT, "maxItems": 50},
    },
    "additionalProperties": False,
}
_FILE_HELP = (
    "filename ends in .txt or .md for text, or .csv for Q&A with the columns "
    "question,answer,topic,priority; content is the file's text."
)

ACTIONS: tuple[Action, ...] = (
    Action(
        name="create_bot",
        area="bots",
        description="Create a draft bot. Customers do not see it until it is made live.",
        method="POST",
        route=ORG + "/bots",
        body={"name": _NAME},
        required=("name",),
    ),
    Action(
        name="update_bot",
        area="bots",
        description="Change a bot's name, settings or tone. bot_id comes from list_bots.",
        method="PATCH",
        route=BOT,
        body={
            "name": _NAME,
            "config": _CONFIG,
            "tone_and_rules": {"type": "string", "maxLength": 2000},
        },
        approval=True,
    ),
    Action(
        name="get_bot_readiness",
        area="bots",
        description="The launch checklist of a bot. bot_id comes from list_bots.",
        method="GET",
        route=BOT + "/readiness",
    ),
    Action(
        name="make_bot_live",
        area="bots",
        description="Make a bot answer customers; check get_bot_readiness first.",
        method="PATCH",
        route=BOT,
        fixed={"status": "active"},
        approval=True,
    ),
    Action(
        name="archive_bot",
        area="bots",
        description="Archive a bot for good. bot_id comes from list_bots.",
        method="DELETE",
        route=BOT,
        approval=True,
    ),
    Action(
        name="add_knowledge",
        area="bots",
        description=f"Add a knowledge file to a bot, then run start_ingestion. {_FILE_HELP}",
        method="POST",
        route=BOT + "/sources/files",
        upload_field="files",
    ),
    Action(
        name="replace_knowledge",
        area="bots",
        description=(
            "Overwrite a knowledge file; the old file is deleted. source_id comes from "
            f"list_knowledge. {_FILE_HELP}"
        ),
        method="POST",
        route=BOT + "/sources/{source_id}/replace",
        upload_field="file",
        approval=True,
    ),
    Action(
        name="start_ingestion",
        area="bots",
        description="Read added files into the draft knowledge. It is not published.",
        method="POST",
        route=BOT + "/ingestion",
        body={"source_ids": {**_IDS, "description": "From list_knowledge. Omit for all new."}},
    ),
    Action(
        name="list_knowledge_revisions",
        area="bots",
        description="Draft, published and earlier knowledge versions of a bot, with their IDs.",
        method="GET",
        route=BOT + "/revisions",
    ),
    Action(
        name="publish_knowledge",
        area="bots",
        description=(
            "Make a knowledge version the one customers get answers from. revision_id comes "
            "from list_knowledge_revisions."
        ),
        method="POST",
        route=BOT + "/revisions/{revision_id}/publish",
        approval=True,
    ),
    Action(
        name="delete_knowledge",
        area="bots",
        description="Delete a knowledge file from the draft. source_id comes from list_knowledge.",
        method="DELETE",
        route=BOT + "/sources/{source_id}",
        approval=True,
    ),
    Action(
        name="list_members",
        area="team",
        description="The people of an organization, with their user_id and role.",
        method="GET",
        route=ORG + "/team/members",
    ),
    Action(
        name="update_organization",
        area="team",
        description="Rename the organization.",
        method="PATCH",
        route=ORG,
        # The name shows in invitation emails and on the approval screen.
        approval=True,
        # The name must stay required: the route reads a missing one as a retention change.
        body={"name": _NAME},
        required=("name",),
    ),
    Action(
        name="invite_member",
        area="team",
        description="Email a person an invitation to the organization.",
        method="POST",
        route=ORG + "/team/invitations",
        body={
            "email": _TEXT,
            "role": _ROLE,
            "location_scope": _LOCATION_SCOPE,
            "location_ids": _IDS,
        },
        required=("email", "role"),
        approval=True,
    ),
    Action(
        name="change_role",
        area="team",
        description="Change a member's role. user_id comes from list_members.",
        method="PATCH",
        route=ORG + "/team/members/{user_id}",
        body={"role": _ROLE, "location_scope": _LOCATION_SCOPE, "location_ids": _IDS},
        required=("role",),
        approval=True,
    ),
    Action(
        name="remove_member",
        area="team",
        description="Remove a person's access. user_id comes from list_members.",
        method="DELETE",
        route=ORG + "/team/members/{user_id}",
        approval=True,
    ),
)
