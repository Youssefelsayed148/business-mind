"""Message templates: validation, drafts, submit, sync, delete and rendering
(Many `whatsapp_template_service.py`). Meta calls go through `WhatsappManagementClient`;
a failed Meta call changes nothing locally.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.db.models import MetaChannelAccount
from app.meta.graph import WhatsappManagementClient, WhatsappManagementResult
from app.meta.whatsapp_outreach.models import TEMPLATE_CATEGORIES, WhatsappTemplate

_NAME = re.compile(r"^[a-z0-9_]{1,512}$")
_LANGUAGE = re.compile(r"^[A-Za-z]{2,3}(_[A-Za-z0-9]{2,8})?$")
_VARIABLE = re.compile(r"{{\s*(\d+)\s*}}")
_SYNCED_STATUSES = {"pending", "approved", "rejected", "paused", "disabled"}
EDITABLE_STATUSES = frozenset({"draft", "rejected"})
MAX_COMPONENTS = 10
MAX_COMPONENT_TEXT = 1024

Variables = Sequence[object] | Mapping[Any, object]

# Campaign lanes register a check "is this template used by an unfinished campaign?"
# (D2c owns campaigns); without one, nothing blocks a delete.
TemplateInUseCheck = Callable[[OrmSession, WhatsappTemplate], bool]
in_use_checks: list[TemplateInUseCheck] = []


class TemplateValidationError(ValueError):
    pass


class TemplateInUseError(ValueError):
    pass


@dataclass(frozen=True)
class TemplateSyncResult:
    success: bool
    created: int = 0
    updated: int = 0
    error_message: str | None = None


def _placeholders(components: Sequence[Mapping[str, Any]], *, renderable: bool) -> set[int]:
    found: set[int] = set()
    for component in components:
        if renderable and str(component.get("type", "")).lower() not in {"header", "body"}:
            continue
        found.update(int(value) for value in _VARIABLE.findall(str(component.get("text", ""))))
    return found


def template_placeholder_indexes(template: WhatsappTemplate) -> set[int]:
    return _placeholders(template.components, renderable=True)


def _variable_map(variables: Variables) -> dict[int, object]:
    if isinstance(variables, Mapping):
        try:
            return {int(str(key)): value for key, value in variables.items()}
        except (TypeError, ValueError) as exc:
            raise TemplateValidationError("template_variable_keys_invalid") from exc
    if isinstance(variables, (list, tuple)):
        return {index: value for index, value in enumerate(variables, start=1)}
    raise TemplateValidationError("template_variables_invalid")


def validate_template_variables(template: WhatsappTemplate, variables: Variables) -> None:
    placeholders = template_placeholder_indexes(template)
    if placeholders and placeholders != set(range(1, max(placeholders) + 1)):
        raise TemplateValidationError("template_variables_not_sequential")
    values = _variable_map(variables)
    if set(values) != placeholders:
        raise TemplateValidationError("template_variable_count_mismatch")
    if any(
        value is None or (isinstance(value, str) and not value.strip()) for value in values.values()
    ):
        raise TemplateValidationError("template_variable_value_empty")


def render_template_components(
    template: WhatsappTemplate, variables: Variables
) -> list[dict[str, Any]]:
    validate_template_variables(template, variables)
    values = _variable_map(variables)
    rendered: list[dict[str, Any]] = []
    for component in template.components:
        kind = str(component.get("type", "")).lower()
        if kind not in {"header", "body"}:
            continue
        indexes = sorted({int(v) for v in _VARIABLE.findall(str(component.get("text", "")))})
        if indexes:
            rendered.append(
                {
                    "type": kind,
                    "parameters": [{"type": "text", "text": str(values[i])} for i in indexes],
                }
            )
    return rendered


def validate_template(
    name: str, language: str, category: str, components: Sequence[Mapping[str, Any]]
) -> None:
    if not _NAME.fullmatch(name):
        raise TemplateValidationError("template_name_invalid")
    if not _LANGUAGE.fullmatch(language):
        raise TemplateValidationError("template_language_invalid")
    if category not in TEMPLATE_CATEGORIES:
        raise TemplateValidationError("template_category_invalid")
    if len(components) > MAX_COMPONENTS:
        raise TemplateValidationError("template_components_invalid")
    example_values = 0
    for component in components:
        if not isinstance(component, Mapping) or not isinstance(component.get("type"), str):
            raise TemplateValidationError("template_components_invalid")
        if len(str(component.get("text", ""))) > MAX_COMPONENT_TEXT:
            raise TemplateValidationError("template_component_text_too_long")
        examples = component.get("example")
        if isinstance(examples, Mapping):
            example_values += sum(len(v) for v in examples.values() if isinstance(v, list))
    variables = _placeholders(components, renderable=False)
    if variables and variables != set(range(1, max(variables) + 1)):
        raise TemplateValidationError("template_variables_not_sequential")
    if variables and example_values < len(variables):
        raise TemplateValidationError("template_variable_examples_required")


def create_draft(
    db: OrmSession,
    *,
    account: MetaChannelAccount,
    name: str,
    language: str,
    category: str,
    components: list[dict[str, Any]],
) -> WhatsappTemplate:
    category = category.lower()
    validate_template(name, language, category, components)
    template = WhatsappTemplate(
        tenant_id=account.tenant_id,
        connection_id=account.connection_id,
        name=name,
        language=language,
        category=category,
        components=components,
        status="draft",
    )
    db.add(template)
    db.flush()
    return template


def submit(
    db: OrmSession,
    *,
    template: WhatsappTemplate,
    account: MetaChannelAccount,
    access_token: str,
    client: WhatsappManagementClient,
) -> WhatsappManagementResult:
    validate_template(template.name, template.language, template.category, template.components)
    result = client.create_template(
        access_token,
        account.parent_external_id or "",
        template.name,
        template.language,
        template.category.upper(),
        template.components,
    )
    if result.success:
        template.status = "pending"
        template.rejection_reason = None
        if isinstance(result.data, Mapping) and result.data.get("id") is not None:
            template.meta_template_id = str(result.data["id"])
        db.flush()
    return result


def sync_status(template: WhatsappTemplate, meta_row: Mapping[str, Any]) -> WhatsappTemplate:
    status = str(meta_row.get("status", "")).lower()
    if status in _SYNCED_STATUSES:
        template.status = status
    reason = meta_row.get("rejected_reason") or meta_row.get("rejection_reason")
    template.rejection_reason = str(reason)[:1000] if reason else None
    quality = meta_row.get("quality_score")
    if isinstance(quality, Mapping):
        quality = quality.get("score")
    template.quality_score = str(quality)[:20] if quality else None
    template.last_synced_at = datetime.now(UTC)
    return template


def sync_templates(
    db: OrmSession,
    *,
    account: MetaChannelAccount,
    access_token: str,
    client: WhatsappManagementClient,
) -> TemplateSyncResult:
    result = client.list_templates(access_token, account.parent_external_id or "")
    if not result.success:
        return TemplateSyncResult(False, error_message=result.error_message)
    created = updated = 0
    rows = result.data if isinstance(result.data, list) else []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        name, language = row.get("name"), row.get("language")
        if not isinstance(name, str) or not isinstance(language, str):
            continue
        template = db.scalar(
            select(WhatsappTemplate).where(
                WhatsappTemplate.tenant_id == account.tenant_id,
                WhatsappTemplate.connection_id == account.connection_id,
                WhatsappTemplate.name == name,
                WhatsappTemplate.language == language,
            )
        )
        components = row.get("components")
        if template is None:
            category = str(row.get("category", "utility")).lower()
            template = WhatsappTemplate(
                tenant_id=account.tenant_id,
                connection_id=account.connection_id,
                name=name,
                language=language,
                category=category if category in TEMPLATE_CATEGORIES else "utility",
                components=list(components) if isinstance(components, list) else [],
                status="pending",
            )
            db.add(template)
            db.flush()
            created += 1
        else:
            category = str(row.get("category", "")).lower()
            if category in TEMPLATE_CATEGORIES:
                template.category = category
            if isinstance(components, list):
                template.components = list(components)
            updated += 1
        if row.get("id") is not None:
            template.meta_template_id = str(row["id"])
        sync_status(template, row)
    db.flush()
    return TemplateSyncResult(True, created=created, updated=updated)


def template_in_use(db: OrmSession, template: WhatsappTemplate) -> bool:
    return any(check(db, template) for check in in_use_checks)


def delete_template_by_name(
    db: OrmSession,
    *,
    account: MetaChannelAccount,
    template: WhatsappTemplate,
    access_token: str,
    client: WhatsappManagementClient,
) -> WhatsappManagementResult:
    """Meta deletes a template by name, so every language of that name is marked deleted."""
    siblings = list(
        db.scalars(
            select(WhatsappTemplate).where(
                WhatsappTemplate.tenant_id == account.tenant_id,
                WhatsappTemplate.connection_id == account.connection_id,
                WhatsappTemplate.name == template.name,
            )
        )
    )
    if any(template_in_use(db, row) for row in siblings):
        raise TemplateInUseError("template_in_use_by_active_campaign")
    result = client.delete_template_by_name(
        access_token, account.parent_external_id or "", template.name
    )
    if result.success:
        for row in siblings:
            row.status = "deleted"
        db.flush()
    return result
