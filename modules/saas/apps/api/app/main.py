from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.routing import APIRoute

from app.agent.router import router as agent_router
from app.agent.store_router import router as agent_store_router
from app.agent.tickets.router import router as agent_tickets_router
from app.analytics.handoff import router as handoff_analytics_router
from app.analytics.router import router as analytics_router
from app.api.health import router as health_router
from app.assistant.router import router as assistant_router
from app.auth.router import router as auth_router
from app.billing.router import platform_router as billing_platform_router
from app.billing.router import router as billing_router
from app.billing.router import webhook_router as billing_webhook_router
from app.bots.capabilities import router as capabilities_router
from app.bots.router import router as bots_router
from app.channels.events import router as channel_events_router
from app.channels.router import router as channels_router
from app.chat.router import router as chat_router
from app.contacts.router import router as contacts_router
from app.conversations.router import router as conversations_router
from app.core.access_log import install_access_log_filter
from app.core.config import get_settings, validate_startup_settings
from app.core.errors import REQUEST_ID_HEADER, RequestIdMiddleware, install_error_handlers
from app.core.permissions import TENANT_ROUTE_ROLES
from app.embeddings.router import router as rag_router
from app.followups.router import router as followups_router
from app.identity.auth_router import router as identity_auth_router
from app.identity.many_router import router as many_proxy_router
from app.identity.router import router as sso_router
from app.identity.team_router import router as team_router
from app.inbox.listing import router as inbox_listing_router
from app.inbox.router import router as inbox_router
from app.knowledge.router import router as knowledge_router
from app.linking.client_router import router as linking_client_router
from app.linking.router import audit_router as linking_audit_router
from app.linking.router import router as linking_router
from app.mcp_access.approvals import router as mcp_approvals_router
from app.mcp_access.oauth_router import router as mcp_oauth_router
from app.mcp_access.router import router as mcp_access_router
from app.mcp_access.server import install_mcp
from app.meta.automations.router import router as meta_automations_router
from app.meta.compliance.router import router as meta_compliance_router
from app.meta.facebook.router import router as meta_facebook_router
from app.meta.instagram.router import router as meta_instagram_router
from app.meta.webhooks.router import router as meta_webhook_router
from app.meta.whatsapp.router import router as meta_whatsapp_router
from app.onboarding.router import router as onboarding_router
from app.platform.bots import router as platform_bots_router
from app.platform.router import router as platform_router
from app.platform.users import router as platform_users_router
from app.provisioning.router import router as provisioning_router
from app.tenants.changes import router as changes_router
from app.tenants.data import router as tenant_data_router
from app.tenants.router import router as tenants_router
from app.widget.router import router as widget_router

# Same-origin deployment (web + api under one gateway in production). Local dev uses
# localhost origins on the default port; a narrow allowlist, not a wildcard,
# because cookies carry authentication.
CORS_ALLOW_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]


def create_app() -> FastAPI:
    # Startup guard (P4-00): refuse a forbidden configuration, e.g. the
    # offline stub model with environment=production.
    settings = get_settings()
    validate_startup_settings(settings)
    install_access_log_filter()
    # A6: the route map is not published to anonymous callers in production unless
    # API_DOCS_ENABLED=true says so (unset: on in development and test, off in production).
    docs_on = (
        settings.api_docs_enabled
        if settings.api_docs_enabled is not None
        else settings.environment != "production"
    )
    application = FastAPI(
        title="Website Chatbot SaaS API",
        version="0.2.0",
        openapi_url="/openapi.json" if docs_on else None,
        docs_url="/docs" if docs_on else None,
        redoc_url="/redoc" if docs_on else None,
    )
    application.add_middleware(RequestIdMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ALLOW_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[REQUEST_ID_HEADER, "Content-Type", "X-CSRF-Token"],
    )
    # Phase D: every native Meta router with tenant routes (roles in TENANT_ROUTE_ROLES).
    from app.meta.accounts import router as meta_accounts_router
    from app.meta.overview import router as meta_overview_router
    from app.meta.staff import router as meta_staff_router
    from app.meta.whatsapp_campaigns.router import router as meta_whatsapp_campaigns_router
    from app.meta.whatsapp_outreach.public import router as meta_wa_opt_in_router
    from app.meta.whatsapp_outreach.router import router as meta_wa_outreach_router

    meta_tenant_routers = (
        meta_accounts_router,
        meta_whatsapp_router,
        meta_wa_outreach_router,
        meta_whatsapp_campaigns_router,
        meta_facebook_router,
        meta_automations_router,
        meta_overview_router,
        meta_instagram_router,
    )
    tenant_routers = (
        changes_router,
        linking_client_router,
        team_router,
        mcp_access_router,
        mcp_approvals_router,
        tenants_router,
        tenant_data_router,
        bots_router,
        knowledge_router,
        rag_router,
        chat_router,
        conversations_router,
        followups_router,
        contacts_router,
        inbox_router,
        inbox_listing_router,
        analytics_router,
        handoff_analytics_router,
        widget_router,
        channels_router,
        *meta_tenant_routers,
        # Phase B: entitlement read (404 while ENTITLEMENTS_ENFORCED is off).
        billing_router,
    )
    # Every tenant endpoint must have an explicit reviewed declaration. Missing
    # entries fail startup, rather than silently granting the lowest role.
    for source_router in tenant_routers:
        for route in source_router.routes:
            if not isinstance(route, APIRoute) or not route.path.startswith("/api/v1/tenants"):
                continue
            minimums = {TENANT_ROUTE_ROLES[(method, route.path)] for method in route.methods or ()}
            if len(minimums) != 1:
                raise RuntimeError(f"Inconsistent route roles: {route.path}")
            route.openapi_extra = {**(route.openapi_extra or {}), "x-minimum-role": minimums.pop()}

    for source_router in (
        platform_router,
        platform_users_router,
        platform_bots_router,
        changes_router,
        channels_router,
        linking_router,
        linking_audit_router,
        meta_staff_router,
        billing_platform_router,
    ):
        for route in source_router.routes:
            if isinstance(route, APIRoute) and route.path.startswith("/api/v1/platform"):
                route.openapi_extra = {
                    **(route.openapi_extra or {}),
                    "x-minimum-role": "platform_staff_only",
                }

    application.include_router(changes_router)
    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(identity_auth_router)
    application.include_router(sso_router)
    application.include_router(many_proxy_router)
    application.include_router(linking_router)
    application.include_router(linking_audit_router)
    application.include_router(linking_client_router)
    application.include_router(team_router)
    application.include_router(mcp_access_router)
    application.include_router(mcp_oauth_router)
    application.include_router(mcp_approvals_router)
    application.include_router(tenants_router)
    application.include_router(tenant_data_router)
    application.include_router(bots_router)
    application.include_router(knowledge_router)
    application.include_router(rag_router)
    application.include_router(chat_router)
    application.include_router(conversations_router)
    application.include_router(followups_router)
    application.include_router(contacts_router)
    application.include_router(inbox_router)
    application.include_router(inbox_listing_router)
    application.include_router(analytics_router)
    application.include_router(handoff_analytics_router)
    application.include_router(widget_router)
    application.include_router(channels_router)
    application.include_router(channel_events_router)
    application.include_router(meta_webhook_router)
    application.include_router(platform_router)
    application.include_router(platform_users_router)
    application.include_router(platform_bots_router)
    application.include_router(provisioning_router)
    application.include_router(onboarding_router)
    application.include_router(assistant_router)
    application.include_router(agent_router)
    application.include_router(agent_tickets_router)
    application.include_router(agent_store_router)
    application.include_router(capabilities_router)
    for meta_router in meta_tenant_routers:
        application.include_router(meta_router)
    application.include_router(meta_wa_opt_in_router)
    application.include_router(meta_compliance_router)
    application.include_router(meta_staff_router)
    application.include_router(billing_router)
    application.include_router(billing_platform_router)
    application.include_router(billing_webhook_router)
    install_error_handlers(application)
    install_mcp(application)
    return application


app = create_app()
