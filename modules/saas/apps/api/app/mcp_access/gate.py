"""Flag gate for every MCP route: flag off answers like an unknown route."""

from typing import Annotated

from fastapi import Depends
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import Settings, get_settings


def mcp_only(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    """404 {"detail":"Not Found"} while MCP_ENABLED is off, before auth or validation."""
    if not settings.mcp_enabled:
        raise StarletteHTTPException(status_code=404, detail="Not Found")


McpOn = Annotated[None, Depends(mcp_only)]
