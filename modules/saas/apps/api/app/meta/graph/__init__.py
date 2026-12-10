"""Meta Graph API clients ported from Many (``backend/app/integrations/meta``).

All HTTP goes through one ``GraphTransport`` (``HttpxGraphTransport`` in production,
``testing.MockGraphTransport`` in tests); configuration arrives as an explicit
``GraphConfig``. Instagram clients are not part of this package yet (Wave 5).
"""

from app.meta.graph.config import GRAPH_HOST, GraphConfig
from app.meta.graph.errors import (
    ErrorClassification,
    GraphError,
    GraphNetworkError,
    GraphOAuthError,
    GraphTimeoutError,
    GraphTransportError,
    UnsafeGraphPath,
    classify_meta_error,
)
from app.meta.graph.facebook_client import FacebookPageClient
from app.meta.graph.facebook_oauth import FacebookOAuthClient
from app.meta.graph.results import GraphSendResult
from app.meta.graph.transport import GraphResponse, GraphTransport, HttpxGraphTransport
from app.meta.graph.whatsapp_client import WhatsappCloudClient
from app.meta.graph.whatsapp_ids import mask_wa_id, normalize_wa_id
from app.meta.graph.whatsapp_management_client import (
    WhatsappManagementClient,
    WhatsappManagementResult,
    WhatsappPhoneNumberHealth,
)
from app.meta.graph.whatsapp_oauth import WhatsappOAuthClient

__all__ = [
    "GRAPH_HOST",
    "ErrorClassification",
    "FacebookOAuthClient",
    "FacebookPageClient",
    "GraphConfig",
    "GraphError",
    "GraphNetworkError",
    "GraphOAuthError",
    "GraphResponse",
    "GraphSendResult",
    "GraphTimeoutError",
    "GraphTransport",
    "GraphTransportError",
    "HttpxGraphTransport",
    "UnsafeGraphPath",
    "WhatsappCloudClient",
    "WhatsappManagementClient",
    "WhatsappManagementResult",
    "WhatsappOAuthClient",
    "WhatsappPhoneNumberHealth",
    "classify_meta_error",
    "mask_wa_id",
    "normalize_wa_id",
]
