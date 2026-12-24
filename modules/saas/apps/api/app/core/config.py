import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.quotas.rag_contracts import RagLimits


class KeywordGate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_fts_match: float = Field(gt=0)
    min_matched_terms: int = Field(ge=1)


# Default storage root: relative to the API directory (apps/api), not the
# working directory, so host runs and container runs resolve the same place.
_DEFAULT_STORAGE_ROOT = Path(__file__).resolve().parents[2] / ".data" / "storage"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: SecretStr | None = None
    database_connect_timeout: int = Field(default=3, ge=1, le=10)
    # Deployment environment. `production` enforces hard guards (see
    # validate_startup_settings): the offline stub model and other dev-only
    # affordances must never run there.
    environment: str = Field(default="development", pattern="^(development|production|test)$")
    self_serve_signup: bool = False
    org_deletion_grace_days: int = Field(default=30, ge=1, le=365)
    # G-05: a stuck erasure case keeps the raw channel id this many days, then it is removed.
    erasure_stuck_case_days: int = Field(default=30, ge=1, le=365)
    # Phase 3 identity (docs/IDENTITY-DESIGN.md). Off: the legacy admin/editor/viewer
    # checks are the only authorization. On: the role/permission table, location scope
    # and agency grants apply. Off is byte-for-byte the previous behavior.
    identity_v2_enabled: bool = False
    # SSO issuing (design 2, 9). Off: /api/v1/sso/* answers 404 and nothing is minted.
    # The private key and its id come from the environment only (never git); Many holds
    # the public key. Return URLs are exact callback URLs (design 10, open redirect).
    sso_issuer_enabled: bool = False
    sso_issuer: str = "business-mind-saas"
    sso_audience: str = "many-api"
    sso_signing_kid: str = ""
    sso_signing_key_pem: SecretStr | None = Field(default=None, repr=False)
    sso_return_allowlist: list[str] = Field(default_factory=list)
    sso_mint_rate_limit_attempts: int = Field(default=30, ge=1, le=1000)
    sso_mint_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    # Server-side proxy to the Many API (Phase 4A, decision P1). Off by default: with it off every
    # /api/v1/many/* path answers like an unknown route. It needs identity v2 and SSO issuing.
    many_proxy_enabled: bool = False
    # Phase 5: link Many leads to SaaS contacts (docs/DATA-UNIFICATION.md). Off: every route 404.
    data_unification_enabled: bool = False
    many_api_base_url: str = ""
    # One-step "connect to SaaS" for Facebook and WhatsApp channels (default off: the route
    # answers 404). Needs the Many proxy and the public https URL Many uses to reach this API.
    channel_auto_delegate_enabled: bool = False
    channel_saas_public_url: str = ""
    # --- Phase D: native Meta channel engine (docs/PHASE-D-PLAN.md) ---
    # Off = behaviour identical to today: no native Meta route answers, no Meta schedule runs.
    meta_native_enabled: bool = False
    # Comma-separated Fernet keys for Meta access tokens, newest first (D0 decision 2).
    meta_token_encryption_keys: SecretStr | None = Field(default=None, repr=False)
    meta_app_id: str = ""
    # Comma-separated app secrets; webhook signatures are accepted from any of them.
    meta_app_secrets: SecretStr | None = Field(default=None, repr=False)
    meta_webhook_verify_token: SecretStr | None = Field(default=None, repr=False)
    meta_graph_api_version: str = "v26.0"
    meta_graph_timeout_seconds: float = Field(default=15.0, gt=0, le=60)
    meta_oauth_state_ttl_seconds: int = Field(default=600, ge=60, le=3600)
    meta_public_base_url: str = ""
    whatsapp_embedded_signup_config_id: str = ""
    facebook_login_config_id: str = ""
    # Instagram (D5a). Unified Login = Facebook Login for Business with this config id on the
    # Meta app above; Instagram Login (legacy) uses the Instagram app id/secret below (blank
    # falls back to META_APP_ID / the first META_APP_SECRETS entry). The redirect URI is the
    # web page Meta sends the browser back to; it must be registered in the Meta app.
    instagram_unified_config_id: str = ""
    instagram_app_id: str = ""
    instagram_app_secret: SecretStr | None = Field(default=None, repr=False)
    instagram_oauth_redirect_uri: str = ""
    # Read new comments from the API while the app lacks Advanced Access (no comment webhooks).
    instagram_comment_poll_enabled: bool = False
    # Seconds between scheduler checks in the worker loop.
    scheduler_poll_seconds: float = Field(default=5.0, ge=0.5, le=300)
    scheduler_lease_seconds: int = Field(default=600, ge=30, le=7200)
    # How long a Many session token is reused; Many's own token lives 10 minutes by default.
    many_proxy_token_cache_seconds: int = Field(default=420, ge=30, le=540)
    # Per user, per minute, across every proxied Many call (G-06). 0 turns the limit off.
    many_proxy_rate_limit_per_minute: int = Field(default=600, ge=0, le=100000)
    many_proxy_timeout_seconds: float = Field(default=30.0, ge=1.0, le=120.0)
    many_proxy_max_body_bytes: int = Field(default=20 * 1024 * 1024, ge=1024, le=128 * 1024 * 1024)
    many_proxy_max_response_bytes: int = Field(
        default=10 * 1024 * 1024, ge=1024, le=64 * 1024 * 1024
    )
    # Outgoing identity email (design 6.1, 6.3). D4 (provider) is open: console only, which
    # sends nothing. Links are built from this base URL, never from a request Host header.
    mailer_backend: Literal["console"] = "console"
    # W1.2 email verification (docs/W1-ONBOARDING-DESIGN.md section 2). Both flags are off by
    # default, and off is byte-for-byte the previous behavior. ``enabled`` issues and sends
    # tokens and opens the two verify endpoints; ``required`` also blocks the costly actions of
    # an unverified user (knowledge writes, playground, invitations, the public widget).
    email_verification_enabled: bool = False
    email_verification_required: bool = False
    email_verification_ttl_seconds: int = Field(default=86400, ge=300, le=7 * 86400)
    email_resend_cooldown_seconds: int = Field(default=60, ge=1, le=3600)
    email_resend_user_daily_limit: int = Field(default=5, ge=1, le=100)
    email_resend_ip_hourly_limit: int = Field(default=10, ge=1, le=1000)
    email_verify_ip_attempts: int = Field(default=10, ge=1, le=1000)
    # W1.3 signup guards (docs/W1-ONBOARDING-DESIGN.md section 3), all off by default. They apply
    # only to self-service signup (self_serve_signup on, no invitation): per-IP and per-email
    # limits, a platform-wide breaker, the free plan on POST /tenants. Placeholder numbers.
    signup_guards_enabled: bool = False
    signup_ip_hourly_limit: int = Field(default=5, ge=1, le=1000)
    signup_email_hourly_limit: int = Field(default=3, ge=1, le=1000)
    signup_global_hourly_limit: int = Field(default=200, ge=1, le=100000)
    provision_ip_hourly_limit: int = Field(default=5, ge=1, le=1000)
    # Decision D3 (docs/BUSINESS-MIND-STANDALONE-PLAN.md, earlier D7): the self-serve creator
    # becomes the organization's Owner (org_role "owner", legacy role "admin"). On by default;
    # SIGNUP_CREATOR_OWNER=false restores the old Admin-only creator. Staff-created
    # organizations are not affected (their first person is invited as Admin).
    signup_creator_owner: bool = True
    # Decision D2: refuse a reviewed list of disposable mail domains at signup and resend.
    signup_block_disposable: bool = False
    # W1.4: the setup wizard API (GET/POST /api/v1/onboarding/...). Off: those routes answer 404.
    onboarding_wizard_enabled: bool = False
    # W2: a client Owner or Admin owns the bot, its knowledge and the playground (ADR-026).
    # Off: every route answers exactly as before (platform staff only). One flag for both the
    # legacy role map and identity v2. Playground limit = turns per bot per UTC day (placeholder).
    client_owned_bots_enabled: bool = False
    # MCP access tokens and the AI access switch (docs/PLAN-MCP-ACCESS.md). Off: 404.
    mcp_enabled: bool = False
    # ChatGPT / Claude sign-in (OAuth) on top of MCP. Off: 404. MCP_PUBLIC_BASE_URL is the
    # public API origin that serves /mcp.
    mcp_oauth_enabled: bool = False
    mcp_public_base_url: str = "http://localhost:8000"
    # W6: read-only AI assistant over the organization's own data (ADR pending; off = 404).
    assistant_enabled: bool = False
    # HMAC key for confirmation tokens of assistant proposals. Required while the flag is on.
    assistant_signing_key: SecretStr | None = Field(default=None, repr=False)
    assistant_asks_per_hour: int = 30
    # The platform assistant's own monthly token allowance per organization, apart from every
    # bot's limit. PLACEHOLDER default: the owner sets the real numbers. A plan listed in
    # assistant_plan_monthly_tokens overrides it; 0 means no assistant for that plan.
    assistant_monthly_tokens: int = Field(default=200_000, ge=0)
    assistant_plan_monthly_tokens: dict[str, int] = Field(default_factory=dict)
    # v2 agent (docs/V2-AGENT-DESIGN.md). Off = today's Q&A brain everywhere, agent routes 404.
    agent_enabled: bool = False
    # HMAC key for agent confirmation tokens and refs. Required while the flag is on.
    agent_signing_key: SecretStr | None = Field(default=None, repr=False)
    # Fernet keys (comma separated) for store credentials. Required to save a store connection.
    agent_store_encryption_keys: SecretStr | None = Field(default=None, repr=False)
    agent_turns_per_conversation_hour: int = 30
    # --- Phase B: plans, entitlements, payment structure (docs/POST-D-PLAN.md) ---
    # Off = behaviour identical to today: no gated route checks a plan or a lifecycle state and
    # GET /tenants/{id}/entitlements answers 404 (the web keeps every lock screen hidden).
    entitlements_enforced: bool = False
    # Provider-neutral billing webhook receiver skeleton (B5). Off: POST /api/billing/webhook/*
    # answers 404. No provider is chosen (owner decision D1 open). While on, every event must carry
    # `X-Billing-Signature: sha256=<hex HMAC-SHA256 of the raw body>` under BILLING_WEBHOOK_SECRET;
    # without a secret every event is refused (403). A provider adapter may replace this check.
    billing_webhook_enabled: bool = False
    billing_webhook_secret: SecretStr | None = Field(default=None, repr=False)
    # Comma-separated provider names the receiver accepts while on; empty accepts none.
    billing_webhook_providers: str = ""
    client_playground_daily_limit: int = Field(default=50, ge=1, le=100000)
    public_base_url: str = "http://localhost:3000"
    # Identity-v2 credentials and sessions (design 6.3 to 6.6, D9). Only read with the flag on.
    # Fernet keys, newest first (same pattern as channel secrets); TOTP stays off without them.
    mfa_secret_encryption_keys: SecretStr | None = Field(default=None, repr=False)
    # How many 30 s steps in the past a TOTP code is still accepted. Raise it only where the
    # server clock runs ahead and the host cannot be changed (shared staging VM).
    totp_past_steps: int = Field(default=1, ge=1, le=4)
    mfa_verify_attempts: int = Field(default=5, ge=1, le=100)
    mfa_verify_window_seconds: int = Field(default=300, ge=1, le=86400)
    login_email_ip_attempts: int = Field(default=5, ge=1, le=1000)
    login_email_ip_window_seconds: int = Field(default=900, ge=1, le=86400)
    login_email_attempts: int = Field(default=20, ge=1, le=10000)
    login_email_window_seconds: int = Field(default=3600, ge=1, le=86400)
    reset_ip_attempts: int = Field(default=10, ge=1, le=1000)
    reset_window_seconds: int = Field(default=900, ge=1, le=86400)
    reset_email_attempts: int = Field(default=3, ge=1, le=100)
    password_reset_ttl_seconds: int = Field(default=1800, ge=60, le=86400)
    client_session_idle_seconds: int = Field(default=12 * 3600, ge=60)
    staff_session_idle_seconds: int = Field(default=1800, ge=60)
    staff_session_absolute_seconds: int = Field(default=12 * 3600, ge=300)
    # MFA enforcement (design 6.4, D9). Off: MFA stays optional everywhere.
    mfa_enforce_staff: bool = False
    mfa_enforce_admins: bool = False

    # Sessions (ADR-004): opaque server-side tokens; only a SHA-256 hash is stored.
    session_cookie_name: str = "chatbot_session"
    session_lifetime_seconds: int = Field(default=14 * 24 * 3600, ge=300, le=90 * 24 * 3600)
    csrf_cookie_name: str = "chatbot_csrf"
    cookie_secure: bool = True  # Secure flag; local development and HTTP tests override it.

    # Login rate limiting (per client IP, in-process fixed window; single-process MVP).
    login_rate_limit_attempts: int = Field(default=10, ge=1, le=1000)
    login_rate_limit_window_seconds: int = Field(default=300, ge=1, le=86400)

    # Change-password throttling (S4): only FAILED current-password attempts
    # count, per user, in the same Postgres-backed fixed-window service.
    change_password_rate_limit_attempts: int = Field(default=5, ge=1, le=1000)
    change_password_rate_limit_window_seconds: int = Field(default=300, ge=1, le=86400)

    # A6 sign-up hardening (docs/A6-SIGNUP-HARDENING.md). The daily breaker and the honeypot
    # ride on SIGNUP_GUARDS_ENABLED (off by default); the weak-password refusal has its own flag
    # (off by default) so turning it on is a separate, reversible decision.
    signup_global_daily_limit: int = Field(default=1000, ge=1, le=1000000)
    signup_block_weak_passwords: bool = False
    # OpenAPI schema and /docs, /redoc. None: on in development and test, off in production.
    api_docs_enabled: bool | None = None

    # --- P2 knowledge ingestion (docs/14 §3–§5 defaults; composable via env) ---
    # Local-disk storage root for uploaded files (shared volume in Compose).
    storage_root: str = str(_DEFAULT_STORAGE_ROOT)
    # Upload limits: ≤10 MB/file, ≤20 files per batch (docs/14 §3 defaults;
    # per-plan caps arrive with quotas in P5/P7).
    max_upload_file_bytes: int = Field(default=10 * 1024 * 1024, ge=1)
    max_upload_files: int = Field(default=20, ge=1, le=200)
    # Parsed-input caps (docs/06): PDF pages, DOCX zip expansion.
    max_pdf_pages: int = Field(default=300, ge=1)
    max_docx_uncompressed_bytes: int = Field(default=100 * 1024 * 1024, ge=1)
    max_docx_zip_ratio: int = Field(default=200, ge=1)
    # Parsing happens in the worker, bounded by this wall-clock timeout per source.
    parse_timeout_seconds: int = Field(default=120, ge=1, le=3600)
    # Chunking defaults (docs/14 §4) — tune only via a dated note in docs/14.
    chunk_size: int = Field(default=900, ge=100)
    chunk_overlap: int = Field(default=120, ge=0)
    # Job queue (ADR-011).
    job_lease_seconds: int = Field(default=900, ge=30)
    job_backoff_seconds: int = Field(default=30, ge=1)
    job_max_attempts: int = Field(default=3, ge=1, le=10)
    # Retrieval defaults (docs/14 §5) — tune only via a dated note in docs/14.
    retrieval_top_k: int = Field(default=8, ge=1)
    retrieval_final_k: int = Field(default=6, ge=1)
    retrieval_max_evidence_chunks: int = Field(default=8, ge=1)
    # Chat providers (docs/14 §6, ADR-013): keys come from the environment and
    # are never logged. Free default = OpenRouter :free chain (fallback list).
    chat_openrouter_base_url: str = "https://openrouter.ai/api/v1"
    chat_openrouter_api_key: SecretStr | None = None
    chat_free_model_chain: list[str] = Field(default_factory=list)
    chat_openai_base_url: str = "https://api.openai.com/v1"
    chat_openai_api_key: SecretStr | None = None
    # Premium default: gpt-4.1-nano was deprecated by OpenAI; gpt-5.4-nano is the verified
    # replacement (temperature 0.2 + JSON mode answer 200). Override with CHAT_OPENAI_MODEL.
    chat_openai_model: str = "gpt-5.4-nano"
    # Premium resilience (H5): optional ORDERED fallback models tried after the primary,
    # one attempt each (JSON array in CHAT_OPENAI_FALLBACK_MODELS). Empty = no fallback.
    chat_openai_fallback_models: list[str] = Field(default_factory=list)
    # Comma-separated Fernet keys, newest first; never log or expose this field.
    # repr=False: never render the key name or value in Settings.__repr__
    # (the repr must not leak channel secret material, docs/17 §7 / ADR-020).
    channel_secret_encryption_keys: SecretStr | None = Field(default=None, repr=False)
    chat_max_tokens: int = Field(default=700, ge=64, le=2000)
    # Completion cap for the free OpenRouter chain only: its reasoning models spend part of the cap
    # on hidden reasoning and would otherwise run out before the JSON answer is written.
    chat_max_tokens_free: int = Field(default=1500, ge=64, le=4000)
    # Visitor-turn time budget (#84): whole turn, query embedding wait, and the
    # optional rewrite/translation calls. Generation always gets at least 10 s.
    chat_turn_deadline_seconds: float = Field(default=40.0, ge=5, le=300)
    chat_embed_timeout_seconds: float = Field(default=5.0, gt=0, le=60)
    chat_aux_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    # Message retention (docs/14 §7): configurable days; the worker purges.
    retention_days: int = Field(default=30, ge=1, le=365)
    retention_purge_interval_seconds: int = Field(default=86_400, ge=60)
    # Prior exchanges (visitor message + its AI reply) sent as chat turns; 0 disables.
    chat_history_exchanges: int = Field(default=3, ge=0, le=10)
    # History window in days; None uses retention_days (never longer than it).
    chat_history_window_days: int | None = Field(default=None, ge=1, le=365)
    # --- P4 widget public API (docs/09, docs/14 §7 defaults) ---
    # Visitor capability token lifetime (short-lived; the widget requests a
    # new session when expired).
    widget_session_ttl_seconds: int = Field(default=1800, ge=60, le=86400)
    # Session-creation abuse cap per client IP (fixed window).
    widget_sessions_per_minute_per_ip: int = Field(default=10, ge=1, le=1000)
    # Message requests per (IP, session) minute window (docs/14 §7 default 20).
    widget_messages_per_minute: int = Field(default=20, ge=1, le=1000)
    # Daily message cap per bot (quota hook; enforced against usage events,
    # raised as QUOTA_EXCEEDED — per-plan quotas formalised in P7).
    widget_daily_message_cap: int = Field(default=500, ge=1, le=100000)
    # Deterministic offline stub model for tests/E2E. NEVER in production config.
    chat_stub_model: bool = False
    # RAG deployment contract: all providers use one 1024-dimensional column.
    embedding_provider: Literal["ollama", "openai", "openrouter"] = "openai"
    embedding_model: str = ""
    embedding_dimensions: Literal[1024] = 1024
    embedding_ollama_base_url: str = "http://host.docker.internal:11434"
    embedding_timeout_seconds: float = Field(default=25.0, gt=0, le=120)
    embedding_test_stub: bool = False
    # Chunks per provider call in the backfill (<=128 keeps requests under provider limits).
    embedding_batch_size: int = Field(default=32, ge=1, le=128)
    retrieval_rrf_k: int = Field(default=60, ge=1)
    retrieval_hnsw_max_scan_tuples: int = Field(default=20_000, ge=1)
    rag_plan_limits: dict[str, RagLimits] = Field(default_factory=dict)
    # W1.5 (off): when on, a "free" organization without an explicit rag_plan_limits["free"]
    # gets the PLACEHOLDER ceilings in app/quotas/rag.py (tokens, embeddings, OCR, storage).
    free_plan_rag_ceiling_enabled: bool = False
    # UNTUNED, pending owner calibration. No implicit transfer to other models.
    retrieval_vector_floors: dict[str, float] = Field(
        default_factory=lambda: {"openai:text-embedding-3-large": 0.30, "ollama:bge-m3": 0.50}
    )
    # Keyword leg of the gate: a chunk needs `min_matched_terms` distinct content
    # terms (never more than the query has) AND a ts_rank_cd of at least
    # `min_fts_match`. The plain values are the default for every model; a model
    # identity in `retrieval_keyword_gates` overrides them. UNTUNED, pending owner
    # calibration.
    retrieval_min_fts_match: float = Field(default=0.01, gt=0)
    retrieval_min_matched_terms: int = Field(default=2, ge=1)
    retrieval_keyword_gates: dict[str, KeywordGate] = Field(default_factory=dict)
    # B.5 calibration knobs. Defaults reproduce the previous behaviour exactly.
    # Store-name/filler words left out of the matched/query term counts (not out
    # of the ranking query). JSON list in the environment.
    retrieval_gate_ignore_terms: list[str] = Field(default_factory=list)
    # Top-result rule: the chunk with the highest cosine passes when it reaches
    # this lower floor AND leads the runner-up by the margin. None = rule off.
    retrieval_top_result_cosine_floor: float | None = Field(default=None, ge=-1, le=1)
    retrieval_top_result_margin: float = Field(default=0.0, ge=0, le=2)
    chat_rewrite_enabled: bool = True
    chat_rewrite_plans: list[str] = Field(
        default_factory=lambda: ["free", "starter", "pro", "business"]
    )
    # Worker loop.
    worker_poll_seconds: float = Field(default=1.0, ge=0.1, le=60)
    worker_heartbeat_file: str = "/tmp/chatbot-worker-heartbeat"
    # P6-05 connection health polls: every 5 minutes, active connections only,
    # jittered inside the interval, at most ``_batch`` jobs scheduled per cycle.
    channel_health_poll_interval_seconds: int = Field(default=300, ge=60)
    channel_health_poll_jitter_seconds: int = Field(default=60, ge=0)
    channel_health_poll_batch: int = Field(default=100, ge=1)
    # E2E/test harness guard: when set, the worker refuses a non-_test database.
    worker_allow_only_test_db: bool = False
    # Comma separated job types. A worker with WORKER_JOB_TYPES runs only those (and no
    # maintenance); WORKER_EXCLUDE_JOB_TYPES leaves them to that other worker.
    worker_job_types: str = ""
    worker_exclude_job_types: str = ""

    @field_validator("chat_openai_fallback_models")
    @classmethod
    def _valid_fallback_models(cls, value: list[str]) -> list[str]:
        """Plain model ids, no duplicates, at most 3 (each is one more attempt per turn)."""
        cleaned = [name.strip() for name in value]
        if any(not name or any(ch.isspace() for ch in name) for name in cleaned):
            raise ValueError("Fallback model ids must be non-empty and contain no whitespace.")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("Fallback model ids must be unique.")
        if len(cleaned) > 3:
            raise ValueError("At most 3 fallback models are supported.")
        return cleaned


@lru_cache
def get_settings() -> Settings:
    # Test and E2E processes never consult the repository dotenv file.
    options: dict[str, Any] = {"_env_file": None if os.getenv("ENVIRONMENT") == "test" else ".env"}
    return Settings(**options)


def validate_startup_settings(settings: Settings) -> None:
    """Refuse to start in a configuration that must never serve production.

    The deterministic stub model is a dev/test/eval affordance only
    (P3 carries this guard forward in P4-00)."""
    if settings.embedding_test_stub and settings.environment != "test":
        raise RuntimeError("Embedding test vectors are allowed only in the test environment.")
    if settings.chat_stub_model and settings.environment == "production":
        raise RuntimeError(
            "CHAT_STUB_MODEL cannot be enabled with environment=production; "
            "the offline stub model is a development/test aid."
        )
    if (
        settings.environment == "production"
        and "embedding_provider" not in settings.model_fields_set
    ):
        # Never fall back silently to a default (or to an unreachable local Ollama):
        # the embedding identity of a production deployment is an explicit choice.
        raise RuntimeError(
            "EMBEDDING_PROVIDER must be set explicitly when environment=production "
            "(openai is the default model family; ollama is optional)."
        )
    if (settings.mfa_enforce_staff or settings.mfa_enforce_admins) and (
        settings.mfa_secret_encryption_keys is None
    ):
        raise RuntimeError("MFA enforcement needs MFA_SECRET_ENCRYPTION_KEYS to be set.")
    if settings.assistant_enabled and (
        settings.assistant_signing_key is None
        or len(settings.assistant_signing_key.get_secret_value()) < 32
    ):
        raise RuntimeError(
            "ASSISTANT_ENABLED needs ASSISTANT_SIGNING_KEY (at least 32 characters)."
        )
    if settings.agent_enabled and (
        settings.agent_signing_key is None
        or len(settings.agent_signing_key.get_secret_value()) < 32
    ):
        raise RuntimeError("AGENT_ENABLED needs AGENT_SIGNING_KEY (at least 32 characters).")
    if (
        settings.agent_enabled
        and settings.environment == "production"
        and settings.agent_store_encryption_keys is None
    ):
        raise RuntimeError("AGENT_ENABLED in production needs AGENT_STORE_ENCRYPTION_KEYS.")
    if settings.email_verification_required and not settings.email_verification_enabled:
        raise RuntimeError("EMAIL_VERIFICATION_REQUIRED needs EMAIL_VERIFICATION_ENABLED.")
    if (
        settings.self_serve_signup
        and settings.email_verification_required
        and settings.mailer_backend == "console"
        and settings.environment == "production"
    ):
        # The console mailer sends nothing: real users could never verify their address.
        raise RuntimeError(
            "Self-service signup with required email verification needs a real MAILER_BACKEND "
            "in production (the console backend sends nothing)."
        )
    if settings.many_proxy_enabled:
        if not (settings.identity_v2_enabled and settings.sso_issuer_enabled):
            raise RuntimeError("The Many proxy needs IDENTITY_V2_ENABLED and SSO_ISSUER_ENABLED.")
        if not settings.many_api_base_url.strip():
            raise RuntimeError("The Many proxy needs MANY_API_BASE_URL.")
    if settings.channel_auto_delegate_enabled:
        if not settings.many_proxy_enabled:
            raise RuntimeError("CHANNEL_AUTO_DELEGATE_ENABLED needs MANY_PROXY_ENABLED.")
        if not settings.channel_saas_public_url.strip():
            raise RuntimeError("CHANNEL_AUTO_DELEGATE_ENABLED needs CHANNEL_SAAS_PUBLIC_URL.")
        if settings.environment == "production" and not settings.channel_saas_public_url.startswith(
            "https://"
        ):
            raise RuntimeError("CHANNEL_SAAS_PUBLIC_URL must be https in production.")
    if settings.sso_issuer_enabled:
        from app.identity.sso import load_signing_key

        try:
            load_signing_key(settings)
        except ValueError as exc:
            raise RuntimeError(
                f"SSO issuing is enabled but the signing key is unusable: {exc}"
            ) from exc
    if settings.environment == "production":
        from app.channels.secrets import encryption_keys

        if settings.channel_secret_encryption_keys is None:
            raise RuntimeError(
                "CHANNEL_SECRET_ENCRYPTION_KEYS must be configured when environment=production."
            )
        try:
            encryption_keys(settings.channel_secret_encryption_keys)
        except ValueError as exc:
            raise RuntimeError("CHANNEL_SECRET_ENCRYPTION_KEYS is invalid.") from exc
    if settings.meta_native_enabled:
        from app.meta.credentials import token_keys

        try:
            token_keys(settings.meta_token_encryption_keys)
        except ValueError as exc:
            raise RuntimeError(
                f"META_NATIVE_ENABLED needs valid META_TOKEN_ENCRYPTION_KEYS: {exc}"
            ) from exc
        if settings.environment == "production":
            missing = [
                name
                for name, present in (
                    ("META_APP_ID", bool(settings.meta_app_id.strip())),
                    ("META_APP_SECRETS", settings.meta_app_secrets is not None),
                    ("META_WEBHOOK_VERIFY_TOKEN", settings.meta_webhook_verify_token is not None),
                    ("META_PUBLIC_BASE_URL", settings.meta_public_base_url.startswith("https://")),
                )
                if not present
            ]
            if missing:
                raise RuntimeError("META_NATIVE_ENABLED in production needs: " + ", ".join(missing))
