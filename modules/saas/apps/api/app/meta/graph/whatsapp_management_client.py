"""WhatsApp Business management calls (Many ``whatsapp_management_client.py``).

Templates (create, paged list, delete by name), phone-number health and message QR codes
(``message_qrdls``). Bearer-authenticated; failures come back as a result, never raised.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.meta.graph.errors import (
    GraphTimeoutError,
    GraphTransportError,
    error_object,
    optional_int,
    redact,
)
from app.meta.graph.transport import GraphResponse, GraphTransport, HttpMethod, QueryParams

logger = logging.getLogger(__name__)

TEMPLATE_FIELDS = "name,language,status,category,components,id"
PHONE_NUMBER_FIELDS = "id,verified_name,display_phone_number,quality_rating"
QR_CODE_FIELDS = "code,prefilled_message,deep_link_url"


@dataclass(frozen=True)
class WhatsappManagementResult:
    success: bool
    data: Any = None
    error_message: str | None = None
    meta_error_code: int | None = None
    meta_error_subcode: int | None = None


@dataclass(frozen=True)
class WhatsappPhoneNumberHealth:
    id: str | None
    verified_name: str | None
    display_phone_number: str | None
    quality_rating: str | None
    # Not in Meta's accessible field reference: parsed when returned, never requested.
    messaging_limit_tier: str | None = None
    status: str | None = None


def _str_or_none(row: Mapping[str, Any], key: str) -> str | None:
    value = row.get(key)
    return value if isinstance(value, str) else None


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


class WhatsappManagementClient:
    def __init__(self, transport: GraphTransport) -> None:
        self._transport = transport

    def _call(
        self,
        operation: str,
        method: HttpMethod,
        path: str,
        access_token: str,
        *,
        params: QueryParams | None = None,
        json: Any = None,
    ) -> WhatsappManagementResult:
        try:
            response = self._transport.request(
                method, path, params=params, json=json, token=access_token
            )
        except GraphTransportError as exc:
            logger.warning(
                "WhatsApp management API transport error",
                extra={"operation": operation, "error_type": type(exc).__name__},
            )
            message = "Request timed out" if isinstance(exc, GraphTimeoutError) else "Network error"
            return WhatsappManagementResult(success=False, error_message=message)
        return self._decode(response, operation, access_token)

    @staticmethod
    def _decode(
        response: GraphResponse, operation: str, access_token: str
    ) -> WhatsappManagementResult:
        if not response.is_json:
            logger.error(
                "WhatsApp management API returned invalid JSON",
                extra={"operation": operation, "status_code": response.status_code},
            )
            return WhatsappManagementResult(
                success=False,
                error_message=f"Invalid JSON response (HTTP {response.status_code})",
            )
        if response.is_error:
            error = error_object(response.body)
            meta_error_code = optional_int(error.get("code"))
            meta_error_subcode = optional_int(error.get("error_subcode"))
            logger.error(
                "WhatsApp management API error",
                extra={
                    "operation": operation,
                    "status_code": response.status_code,
                    "meta_error_code": meta_error_code,
                    "meta_error_subcode": meta_error_subcode,
                },
            )
            raw_message = error.get("message")
            message = (
                redact(raw_message, [access_token])
                if isinstance(raw_message, str)
                else "WhatsApp management API error"
            )
            return WhatsappManagementResult(
                success=False,
                error_message=message,
                meta_error_code=meta_error_code,
                meta_error_subcode=meta_error_subcode,
            )
        return WhatsappManagementResult(success=True, data=response.body)

    # --- Templates ------------------------------------------------------------------

    def create_template(
        self,
        access_token: str,
        waba_id: str,
        name: str,
        language: str,
        category: str,
        components: Sequence[Mapping[str, Any]],
    ) -> WhatsappManagementResult:
        payload = {
            "name": name,
            "language": language,
            "category": category,
            "components": [dict(component) for component in components],
        }
        return self._call(
            "create_template", "POST", f"/{waba_id}/message_templates", access_token, json=payload
        )

    def list_templates(
        self, access_token: str, waba_id: str, *, limit: int = 100
    ) -> WhatsappManagementResult:
        """Fetch every template page, following Graph's ``after`` cursor (loop-safe)."""
        after: str | None = None
        seen_cursors: set[str] = set()
        templates: list[dict[str, Any]] = []
        while True:
            params: dict[str, str | int] = {"fields": TEMPLATE_FIELDS, "limit": limit}
            if after is not None:
                params["after"] = after
            page_result = self._call(
                "list_templates",
                "GET",
                f"/{waba_id}/message_templates",
                access_token,
                params=params,
            )
            if not page_result.success:
                return page_result
            page = _mapping(page_result.data)
            rows = page.get("data")
            if isinstance(rows, list):
                templates.extend(dict(row) for row in rows if isinstance(row, Mapping))
            paging = _mapping(page.get("paging"))
            cursors = _mapping(paging.get("cursors"))
            next_after = cursors.get("after")
            if not paging.get("next") or not isinstance(next_after, str) or not next_after:
                break
            if next_after in seen_cursors:
                break
            seen_cursors.add(next_after)
            after = next_after
        return WhatsappManagementResult(success=True, data=templates)

    def delete_template_by_name(
        self, access_token: str, waba_id: str, name: str
    ) -> WhatsappManagementResult:
        return self._call(
            "delete_template_by_name",
            "DELETE",
            f"/{waba_id}/message_templates",
            access_token,
            params={"name": name},
        )

    # --- Phone numbers ----------------------------------------------------------------

    def get_phone_number_health(self, access_token: str, waba_id: str) -> WhatsappManagementResult:
        """Documented health fields for every number of a WABA, as typed rows."""
        result = self._call(
            "get_phone_number_health",
            "GET",
            f"/{waba_id}/phone_numbers",
            access_token,
            params={"fields": PHONE_NUMBER_FIELDS},
        )
        if not result.success:
            return result
        rows = _mapping(result.data).get("data")
        health = [
            WhatsappPhoneNumberHealth(
                id=_str_or_none(row, "id"),
                verified_name=_str_or_none(row, "verified_name"),
                display_phone_number=_str_or_none(row, "display_phone_number"),
                quality_rating=_str_or_none(row, "quality_rating"),
                messaging_limit_tier=_str_or_none(row, "messaging_limit_tier"),
                status=_str_or_none(row, "status"),
            )
            for row in (rows if isinstance(rows, list) else [])
            if isinstance(row, Mapping)
        ]
        return WhatsappManagementResult(success=True, data=health)

    # --- Message QR codes / short links (message_qrdls) ---------------------------------
    # Create and update are POSTs to the collection (update adds ``code``); list and get
    # return {"data": [...]}; delete returns {"success": true}. Meta caps the prefilled
    # text at 140 characters and a number at 2,000 codes, and offers no scan analytics.

    def create_qr_code(
        self,
        access_token: str,
        phone_number_id: str,
        prefilled_message: str,
        image_format: str = "SVG",
    ) -> WhatsappManagementResult:
        payload = {"prefilled_message": prefilled_message, "generate_qr_image": image_format}
        return self._call(
            "create_qr_code",
            "POST",
            f"/{phone_number_id}/message_qrdls",
            access_token,
            json=payload,
        )

    def update_qr_code(
        self, access_token: str, phone_number_id: str, code: str, prefilled_message: str
    ) -> WhatsappManagementResult:
        payload = {"code": code, "prefilled_message": prefilled_message}
        return self._call(
            "update_qr_code",
            "POST",
            f"/{phone_number_id}/message_qrdls",
            access_token,
            json=payload,
        )

    def list_qr_codes(self, access_token: str, phone_number_id: str) -> WhatsappManagementResult:
        return self._call("list_qr_codes", "GET", f"/{phone_number_id}/message_qrdls", access_token)

    def get_qr_code(
        self,
        access_token: str,
        phone_number_id: str,
        code: str,
        image_format: str | None = None,
    ) -> WhatsappManagementResult:
        fields = QR_CODE_FIELDS
        if image_format:
            fields += f",qr_image_url.format({image_format})"
        return self._call(
            "get_qr_code",
            "GET",
            f"/{phone_number_id}/message_qrdls/{code}",
            access_token,
            params={"fields": fields},
        )

    def delete_qr_code(
        self, access_token: str, phone_number_id: str, code: str
    ) -> WhatsappManagementResult:
        return self._call(
            "delete_qr_code", "DELETE", f"/{phone_number_id}/message_qrdls/{code}", access_token
        )
