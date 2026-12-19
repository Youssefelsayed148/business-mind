"""Seed a throwaway database with phone-test data (long names, Arabic text, filled lists).

Run by the mobile harness setup, from modules/saas/apps/api, against an API that is already
up on a database whose name ends in ``_test``. No Meta or OpenAI call: the stub model and the
embedding test stub run in the API and worker. Writes the ids the specs need to a JSON file.

    python <this file> <api base url> <output json>
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

PASSWORD = "Str0ngPass!Mobile1"
STAFF_EMAIL = "staff.mobile@example.com"
OWNER_EMAIL = "owner.mobile@example.com"
VIEWER_EMAIL = "viewer.mobile@example.com"
EDITOR_EMAIL = "editor.mobile@example.com"
INVITEE_EMAIL = "new.teammate.mobile@example.com"
MFA_EMAIL = "mfa.mobile@example.com"

ORG_NAME = "Al-Nour Dental & Orthodontics International Clinics Group, Alexandria Corniche Branch"
BOT_NAME = "مساعد عيادة النور للأسنان والتقويم - Reception Assistant With A Very Long Display Name"
AR = "مرحبا، أريد حجز موعد لتنظيف الأسنان يوم الخميس القادم بعد الظهر، وهل يوجد خصم للعائلات؟"
LONG_EMAIL_LOCAL = "a.very.long.email.address.for.a.contact.with.many.dots.and.words"


class Api:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.client = httpx.Client(base_url=self.base, timeout=60)

    def csrf(self) -> str:
        return self.client.cookies.get("chatbot_csrf") or ""

    def req(self, method: str, path: str, ok: tuple[int, ...] = (200, 201, 202, 204), **kw):
        headers = kw.pop("headers", {})
        if method != "GET":
            headers["X-CSRF-Token"] = self.csrf()
        r = self.client.request(method, f"/api/v1{path}", headers=headers, **kw)
        if r.status_code not in ok:
            raise RuntimeError(f"{method} {path} -> {r.status_code} {r.text[:300]}")
        return r.json() if r.content and "json" in r.headers.get("content-type", "") else r

    def get(self, path: str, **kw):
        return self.req("GET", path, **kw)

    def post(self, path: str, **kw):
        return self.req("POST", path, **kw)

    def patch(self, path: str, **kw):
        return self.req("PATCH", path, **kw)

    def login(self, email: str) -> None:
        self.client.cookies.clear()
        self.post("/auth/login", json={"email": email, "password": PASSWORD})


def register(base: str, email: str) -> Api:
    api = Api(base)
    r = api.client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    if r.status_code not in (200, 201):
        raise RuntimeError(f"register {email}: {r.status_code} {r.text[:200]}")
    return api


KNOWLEDGE = [
    ("hours.md", "Opening hours", "We are open Monday to Friday from 9:00 to 17:00 and Saturday from 10:00 to 14:00."),
    ("pricing.md", "Pricing for a checkup, cleaning and whitening", "A checkup costs 50. Cleaning costs 80. Whitening costs 250. " * 3),
    ("arabic.md", "مواعيد العمل والأسعار", "نعمل من الأحد إلى الخميس من التاسعة صباحا حتى الخامسة مساء. سعر الكشف خمسون جنيها."),
    ("policy.md", "Cancellation and refund policy for appointments booked online", "Cancel up to 24 hours before for free. " * 8),
]


def seed_bot(owner: Api, tid: str, out: dict) -> None:
    bot_id = out["bot_id"]
    owner.patch(f"{tid}/bots/{bot_id}", json={"config": {
        "business_name": "Al-Nour Dental", "support_email": "help@al-nour.example.com",
        "support_phone": "+20 3 555 0100",
        "welcome_message": {"en": "Hello! How can we help you today?", "ar": "مرحبا! كيف يمكننا مساعدتك اليوم؟"},
        "business_description": "A dental clinic group in Alexandria. " * 4,
        "opening_questions": ["What are your opening hours?", "كم سعر الكشف؟"],
    }})
    for fname, title, body in KNOWLEDGE:
        md = f"---\ntitle: {title}\nsource_url: https://al-nour.example.com/{fname}\nlanguage: en\n---\n\n# {title}\n\n{body}\n"
        owner.post(f"{tid}/bots/{bot_id}/sources/files",
                   files={"files": (fname, md.encode(), "text/markdown")})
    owner.post(f"{tid}/bots/{bot_id}/ingestion", json={}, ok=(200, 201, 202))
    st = "missing"
    for _ in range(90):
        jobs = owner.get(f"{tid}/bots/{bot_id}/jobs")
        st = jobs[0]["status"] if jobs else "missing"
        if st in ("succeeded", "failed"):
            break
        time.sleep(1)
    print("[seed] ingestion job:", st, flush=True)
    revs = owner.get(f"{tid}/bots/{bot_id}/revisions")
    items = revs if isinstance(revs, list) else revs.get("items") or revs.get("revisions") or []
    out["revision_count"] = len(items)
    if items:
        rid = items[0]["id"]
        owner.post(f"{tid}/bots/{bot_id}/revisions/{rid}/publish", json={}, ok=(200, 201, 202))
    owner.patch(f"{tid}/bots/{bot_id}", json={"status": "active"})
    bot = owner.get(f"{tid}/bots/{bot_id}")
    out["locator"] = bot.get("public_locator") or bot.get("locator") or bot.get("widget_locator")


def seed_widget(base: str, out: dict) -> None:
    """Two website conversations through the real widget routes (stub model, X-Session-Token)."""
    ids = []
    for text_ in ("What are your opening hours on Saturday?", AR):
        c = httpx.Client(base_url=base, timeout=60)
        sess = c.post(f"/api/public/v1/widgets/{out['locator']}/sessions", json={"page_origin": "https://al-nour.example.com"})
        sess.raise_for_status()
        s = sess.json()
        r = c.post(f"/api/public/v1/sessions/{s['session_id']}/messages", json={"text": text_},
                   headers={"X-Session-Token": s["token"]})
        r.raise_for_status()
        ids.append(r.json()["conversation_id"])
    out["widget_conversation_ids"] = ids


def seed_contacts(owner: Api, tid: str, out: dict) -> None:
    names = [
        "Ahmed Mohamed Abdelrahman El-Sayed El-Shazly", "فاطمة محمد عبد الرحمن الشاذلي الإسكندراني",
        "Layla Hassan", "عمر خالد", "Jean-Baptiste Emmanuel de la Fontaine-Beaumarchais",
        "Sara Ibrahim", "محمود علي", "Nour El-Din Mostafa", "Hala Youssef", "Karim Adel",
        "Mona Samir", "Tarek Fawzy", "Dina Abdallah", "Yasmin Reda", "Hossam Nabil",
        "Rania Mahmoud", "Omar Sherif", "Salma Tarek", "Mai Ashraf", "Walid Gamal",
        "Heba Mansour", "Mostafa Kamel", "Aya Hesham", "Bassem Zaki",
    ]
    stages = ["new", "qualified", "customer", "lost"]
    ids = []
    for i, n in enumerate(names):
        email = f"{LONG_EMAIL_LOCAL}.{i}@example.com" if i == 0 else f"contact{i}@example.com"
        r = owner.post(f"{tid}/contacts", json={
            "display_name": n, "email": email, "phone": f"+2010000{i:05d}",
            "stage": stages[i % 4], "tags": ["vip", "عميل مميز"][: (i % 3)],
        })
        ids.append(r["id"])
    out["contact_ids"] = ids


def seed_channels(tenant_id: str, out: dict) -> None:
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.db.models import Bot, Tenant
    from app.db.models.meta import MetaChannelAccount
    from scripts.dev_seed_native_meta import _account, seed

    engine = create_engine(os.environ["DATABASE_URL"].replace("postgresql://", "postgresql+psycopg://", 1))
    with Session(engine) as db:
        seed(db, UUID(tenant_id))
        t = db.get(Tenant, UUID(tenant_id))
        bot = db.scalar(select(Bot).where(Bot.tenant_id == t.id))
        _account(db, tenant=t, bot=bot, platform="whatsapp", external_id="100000000000002",
                 parent_external_id="200000000000001",
                 display_name="مطعم الشاطئ - فرع سيدي بشر (long display name for wrap tests)",
                 settings={"display_phone_number": "+20 100 000 0002"})
        _account(db, tenant=t, bot=bot, platform="facebook", external_id="300000000000002",
                 display_name="Al-Nour Dental International Clinics Group Official Page")
        _account(db, tenant=t, bot=bot, platform="instagram", external_id="17841400000000002",
                 display_name="al_nour_dental_alexandria_official",
                 settings={"username": "al_nour_dental_alexandria_official"})
        db.commit()
        out["accounts"] = [
            {"id": str(a.id), "platform": a.platform, "connection_id": str(a.connection_id), "external_id": a.external_id}
            for a in db.scalars(select(MetaChannelAccount).where(MetaChannelAccount.tenant_id == t.id)).all()
        ]


def seed_conversations(owner: Api, tid: str, tenant_id: str, bot_id: str, out: dict, engine) -> None:
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.db.models.chat import Contact, Conversation, Message

    now = datetime.now(UTC)
    accounts = {a["platform"]: a for a in out["accounts"] if a["external_id"].endswith("1")}
    plan = [
        ("website", "ai", "open", AR, None),
        ("whatsapp", "human", "waiting_human", "I need a person please, my appointment was moved twice already", "customer_request"),
        ("messenger", "ai", "open", "Do you accept insurance?", None),
        ("instagram", "ai", "open", "How much is teeth whitening?", None),
        ("whatsapp", "human", "open", "Can I move my booking to Sunday?", None),
        ("website", "human", "resolved", "Thanks, all sorted", None),
        ("website", "ai", "open", "What time do you open on Friday?", None),
        ("whatsapp", "ai", "open", "مرحبا، هل يوجد موقف سيارات؟", None),
        ("website", "human", "waiting_human", "Please call me back about the invoice " * 3, "low_confidence"),
        ("messenger", "human", "open", "Hello?", None),
    ]
    convo_ids = []
    with Session(create_engine(os.environ["DATABASE_URL"].replace("postgresql://", "postgresql+psycopg://", 1))) as db:
        contacts = list(db.scalars(select(Contact).where(Contact.tenant_id == UUID(tenant_id)).order_by(Contact.created_at)))
        for i, (ch, mode, status, text_, hand) in enumerate(plan):
            acct = accounts.get({"messenger": "facebook"}.get(ch, ch)) if ch != "website" else None
            c = Conversation(
                id=uuid4(), tenant_id=UUID(tenant_id), bot_id=UUID(bot_id),
                contact_id=contacts[i].id if i < len(contacts) else None,
                channel=ch, connection_id=UUID(acct["connection_id"]) if acct else None,
                external_conversation_id=f"ext-{i}-{uuid4().hex[:8]}" if acct else None,
                external_contact_id=f"wa-{i}" if acct else None,
                mode=mode, status=status, handoff_reason=hand, source="channel" if acct else "website",
                last_message_at=now - timedelta(minutes=5 * i), created_at=now - timedelta(hours=i + 1), updated_at=now,
            )
            db.add(c)
            db.flush()
            convo_ids.append(str(c.id))
            msgs = [("visitor", text_), ("ai", "Thanks for your message. " + "Here is a long answer with several details about hours, prices and policies so the bubble wraps on a narrow screen. " * 2)]
            if mode == "human":
                msgs.append(("visitor", "Still waiting for an answer, thank you"))
            for j, (st, tx) in enumerate(msgs):
                db.add(Message(id=uuid4(), tenant_id=UUID(tenant_id), bot_id=UUID(bot_id), conversation_id=c.id,
                               sender_type=st, text=tx, can_answer=True if st == "ai" else None,
                               delivery_status="sent" if st == "ai" and acct else None,
                               created_at=now - timedelta(minutes=5 * i + (len(msgs) - j))))
        db.commit()
    out["conversation_ids"] = convo_ids


def _orm_engine():
    return create_engine(os.environ["DATABASE_URL"].replace("postgresql://", "postgresql+psycopg://", 1))


def seed_whatsapp(owner: Api, tid: str, tenant_id: str, out: dict) -> None:
    from sqlalchemy.orm import Session

    from app.meta.whatsapp_campaigns.models import WhatsappCampaign, WhatsappCampaignRecipient
    from app.meta.whatsapp.models import WhatsappConsent
    from app.meta.whatsapp_outreach.models import WhatsappQrCode, WhatsappTemplate
    from sqlalchemy import select

    was = [a for a in out["accounts"] if a["platform"] == "whatsapp"]
    wa = next(a for a in was if a["external_id"].endswith("1"))
    owner.patch(f"{tid}/meta/whatsapp/accounts/{wa['id']}/ai-settings", json={"opt_in_keywords": ["JOIN", "اشترك"]})
    link = owner.post(f"{tid}/meta/whatsapp/accounts/{wa['id']}/opt-in-link", json={})
    out["opt_in_token"] = link["url"].rsplit("/", 1)[-1]
    rows = ["wa_id,display_name"] + [f"+2010055{i:05d},{n}" for i, n in enumerate(
        ["Ahmed Mohamed Abdelrahman El-Sayed", "فاطمة الشاذلي", "Layla Hassan", "عمر خالد", "Sara Ibrahim",
         "Mahmoud Ali", "Nour Mostafa", "Hala Youssef", "Karim Adel", "Mona Samir", "Tarek Fawzy", "Dina Abdallah"])]
    owner.post(f"{tid}/meta/whatsapp/contacts/import",
               data={"account_id": wa["id"], "attestation": "I confirm these people agreed to receive messages."},
               files={"file": ("contacts.csv", "\n".join(rows).encode(), "text/csv")})
    now = datetime.now(UTC)
    with Session(_orm_engine()) as db:
        conn = UUID(wa["connection_id"])
        for name, lang, cat, status, body in [
            ("appointment_reminder", "en", "UTILITY", "APPROVED", "Hello {{1}}, your appointment is on {{2}}. Reply 1 to confirm."),
            ("تذكير_بالموعد", "ar", "UTILITY", "APPROVED", "مرحبا {{1}}، موعدك يوم {{2}}. للتأكيد ارسل 1."),
            ("summer_offer_for_returning_patients_long_template_name", "en", "MARKETING", "PENDING", "Summer offer: {{1}} off whitening for returning patients until {{2}}."),
            ("old_promo", "en", "MARKETING", "REJECTED", "Big sale!"),
            ("draft_template", "en", "UTILITY", "DRAFT", "Draft body {{1}}"),
        ]:
            db.add(WhatsappTemplate(tenant_id=UUID(tenant_id), connection_id=conn, name=name, language=lang,
                                    category=cat.lower(), status=status.lower(),
                                    components=[{"type": "BODY", "text": body, "example": {"body_text": [["Sara", "Sunday"]]}}],
                                    rejection_reason="Promotional content in a utility template" if status == "REJECTED" else None,
                                    last_synced_at=now))
        for label, tag, kw in [("Front desk poster", "poster", "HELLO"), ("ملصق الاستقبال - فرع سيدي بشر", "poster-ar", "مرحبا"),
                               ("Instagram bio link with a very long descriptive label for wrapping", "bio", "BIO")]:
            code = uuid4().hex[:10]
            db.add(WhatsappQrCode(tenant_id=UUID(tenant_id), connection_id=conn, code=code, label=label, tag=tag,
                                  prefilled_message=kw, deep_link_url=f"https://wa.me/message/{code}"))
        db.commit()
        consents = list(db.scalars(select(WhatsappConsent).where(WhatsappConsent.connection_id == conn)))
        first = None
        for i, (name, status, sent) in enumerate([
            ("Summer reminder wave for returning patients in Alexandria", "completed", 12),
            ("تذكير بمواعيد الأسبوع القادم", "running", 5),
            ("Draft: autumn checkup offer", "draft", 0),
            ("Paused for review", "paused", 3),
        ]):
            c = WhatsappCampaign(tenant_id=UUID(tenant_id), account_id=UUID(wa["id"]), name=name, status=status,
                                 template_name="appointment_reminder", template_language="en", template_category="utility",
                                 template_status="approved", variable_mapping={}, throttle_per_minute=30,
                                 total_recipients=12 if sent else 0, sent_count=sent, delivered_count=max(sent - 2, 0),
                                 read_count=max(sent - 5, 0), failed_count=1 if sent > 5 else 0,
                                 started_at=now - timedelta(hours=3) if sent else None,
                                 completed_at=now - timedelta(hours=1) if status == "completed" else None)
            db.add(c)
            db.flush()
            first = first or c
            if sent:
                for k, cons in enumerate(consents[:6]):
                    db.add(WhatsappCampaignRecipient(tenant_id=UUID(tenant_id), campaign_id=c.id, consent_id=cons.id,
                                                     wa_id=cons.wa_id, status=["sent", "delivered", "read", "failed", "pending", "sent"][k],
                                                     error_code="131026" if k == 3 else None,
                                                     error_message="Message undeliverable" if k == 3 else None))
        db.commit()
        out["campaign_id"] = str(first.id)


def seed_automations(owner: Api, tid: str, out: dict) -> None:
    ig = next(a for a in out["accounts"] if a["platform"] == "instagram" and a["external_id"].endswith("1"))
    fb = next(a for a in out["accounts"] if a["platform"] == "facebook" and a["external_id"].endswith("1"))
    ids = []
    for name, acct, kws, msg in [
        ("Price keyword reply for the summer whitening post", ig, ["price", "سعر", "how much"], "Thanks! Our prices are here: https://al-nour.example.com/prices"),
        ("ترحيب بالمعلقين", fb, ["hello", "مرحبا"], "أهلا بك! تواصل معنا على الخاص."),
        ("Booking link", ig, ["book", "حجز"], "Book here: https://al-nour.example.com/book"),
    ]:
        r = owner.post(f"{tid}/meta/automations", json={"name": name, "account_id": acct["id"], "keywords": kws,
                       "message_template": msg, "delivery_mode": "instant", "target_scope": "any_post",
                       "comment_reply_enabled": True, "comment_reply_text": "Check your DMs!"})
        ids.append(r["id"])
    owner.post(f"{tid}/meta/automations/{ids[0]}/activate", json={}, ok=(200, 201, 202, 409, 422))
    out["automation_id"] = ids[0]


def seed_assistant_access(owner: Api, tid: str, tenant_id: str, out: dict) -> None:
    from sqlalchemy.orm import Session

    from app.db.models.api_tokens import ApiToken, McpAction

    for name, level in [("Claude Desktop on the reception laptop", "read"), ("ChatGPT connector for marketing", "write")]:
        owner.post("/account/tokens", json={"name": name, "access_level": level, "tenant_ids": [tenant_id],
                                              "areas": ["bots", "channels"] if level == "write" else [], "expires_days": 30})
    with Session(_orm_engine()) as db:
        tok = db.query(ApiToken).filter(ApiToken.access_level == "write").first()
        for tool, args, status in [
            ("update_bot", {"bot_id": out["bot_id"], "name": "Reception Assistant"}, "pending"),
            ("create_campaign", {"name": "Autumn checkup offer", "template": "appointment_reminder"}, "pending"),
            ("pause_automation", {"automation_id": "x"}, "approved"),
        ]:
            db.add(McpAction(token_id=tok.id, user_id=tok.user_id, tenant_id=UUID(tenant_id), tool=tool, arguments=args,
                             approval=True, preview={"summary": f"{tool}: " + "a long description of what would change " * 3},
                             status=status, expires_at=datetime.now(UTC) + timedelta(days=1)))
        db.commit()
    # An authorization request the consent page can show.
    import base64
    import hashlib
    reg = httpx.post(f"{owner.base}/oauth/register", json={
        "client_name": "Claude", "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"],
        "token_endpoint_auth_method": "none", "grant_types": ["authorization_code"], "response_types": ["code"]}).json()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(b"phone-test-verifier-0123456789-abcdefghijklmnopq").digest()).rstrip(b"=").decode()
    from urllib.parse import urlencode
    out["oauth_query"] = urlencode({
        "client_id": reg["client_id"], "redirect_uri": "https://claude.ai/api/mcp/auth_callback", "response_type": "code",
        "code_challenge": challenge, "code_challenge_method": "S256", "resource": f"{owner.base}/mcp", "state": "phone"})


def seed_requests_and_sessions(owner: Api, base: str, tid: str, out: dict) -> None:
    for text_ in ["Please update our opening hours: we now close at 6pm on weekdays.",
                  "نرجو إضافة فرع جديد في سموحة إلى قائمة الفروع. " * 3]:
        owner.post(f"{tid}/change-requests", data={"type": "other", "text": text_})
    # more signed-in devices for the account page
    for ua in ["Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Safari", "Mozilla/5.0 (Linux; Android 14; Pixel 8) Chrome/120",
               "Mozilla/5.0 (Windows NT 10.0) Firefox/121"]:
        c = httpx.Client(base_url=base, headers={"User-Agent": ua})
        c.post("/api/v1/auth/login", json={"email": OWNER_EMAIL, "password": PASSWORD}).raise_for_status()
    now = datetime.now(UTC)
    for i, when in enumerate([now + timedelta(hours=2), now + timedelta(days=1)]):
        owner.post(f"{tid}/follow-ups", json={"conversation_id": out["widget_conversation_ids"][i], "send_at": when.isoformat(),
                                               "text": "Just checking in about your appointment " + "(long text) " * 4})


def _hash(token: str) -> str:
    import hashlib

    return hashlib.sha256(token.encode()).hexdigest()


def seed_tokens_and_mfa(base: str, out: dict) -> None:
    import secrets

    from sqlalchemy.orm import Session

    from app.db.models import User
    from app.db.models.identity import EmailVerificationToken, PasswordResetToken
    from app.identity.mfa import totp
    from sqlalchemy import select

    for email in ("reset.mobile@example.com", "verify.mobile@example.com", MFA_EMAIL):
        register(base, email)
    reset_t, verify_t = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    with Session(_orm_engine()) as db:
        ru = db.scalar(select(User).where(User.email == "reset.mobile@example.com"))
        vu = db.scalar(select(User).where(User.email == "verify.mobile@example.com"))
        db.add(PasswordResetToken(user_id=ru.id, token_hash=_hash(reset_t), expires_at=datetime.now(UTC) + timedelta(hours=1)))
        db.add(EmailVerificationToken(user_id=vu.id, email=vu.email, token_hash=_hash(verify_t),
                                      expires_at=datetime.now(UTC) + timedelta(hours=1)))
        db.commit()
    out["reset_token"], out["verify_token"] = reset_t, verify_t
    m = Api(base)
    m.login(MFA_EMAIL)
    secret = m.post("/auth/mfa/enroll")["secret"]
    m.post("/auth/mfa/confirm", json={"code": totp(secret, time.time())})
    out["mfa_email"], out["mfa_secret"] = MFA_EMAIL, secret


def seed_customer_links(tenant_id: str, out: dict) -> None:
    """People across channels (/contacts/links): rows in every state, one erasure case that needs action."""
    import hashlib

    from sqlalchemy.orm import Session

    from app.db.models.linking import CustomerLink, ErasureCase

    now = datetime.now(UTC)
    people = [
        ("whatsapp", "linked", "Ahmed Mohamed Abdelrahman El-Sayed"), ("instagram", "many_only", "layla.hassan.long.username.for.wrapping"),
        ("facebook", "saas_only", None), ("whatsapp", "conflict", "فاطمة الشاذلي"),
        ("instagram", "linked", "sara_ibrahim"), ("facebook", "many_only", "Mahmoud Ali"),
    ]
    with Session(_orm_engine()) as db:
        first = None
        for i, (platform, state, name) in enumerate(people):
            ext = f"phone-test-{i}"
            link = CustomerLink(tenant_id=UUID(tenant_id), platform=platform, many_channel_id=f"chan-{platform}",
                                external_id_digest=hashlib.sha256(ext.encode()).hexdigest(), external_id=ext,
                                display_name=name, lead_seen_at=now - timedelta(hours=i), source="many_lead", state=state)
            db.add(link)
            db.flush()
            first = first or link
        db.add(ErasureCase(tenant_id=UUID(tenant_id), request_id=uuid4(), link_id=first.id, platform="whatsapp",
                           many_channel_id="chan-whatsapp", state="needs_action", reason="many_unreachable"))
        db.commit()


def seed_failed_job(tenant_id: str, bot_id: str) -> None:
    """Two failed jobs so the staff Operations page has a Retry button to press."""
    from sqlalchemy.orm import Session

    from app.db.models.knowledge import Job

    with Session(_orm_engine()) as db:
        for n in (1, 2):  # one per phone project: a retry turns the job into a pending one
            db.add(Job(tenant_id=UUID(tenant_id), bot_id=UUID(bot_id), type="ingest_batch", status="failed",
                       attempts=3, error=f"Source page returned 500 after 3 tries (phone test job {n})"))
        db.commit()


def seed_staff_data(staff: Api, base: str, out: dict) -> None:
    staff.login(STAFF_EMAIL)
    names = ["Cairo Smile Studio", "مركز الأمل لطب الأسنان - فرع المعادي", "Bayside Pharmacy Group International Holdings Ltd",
             "Delta Fitness", "Nile Boutique Hotel & Spa", "Giza Auto Parts"]
    plans = ["free", "starter", "pro", "business", "starter", "free"]
    tenants = []
    for n, plan in zip(names, plans):
        r = staff.post("/platform/tenants", json={"name": n, "plan_label": plan})
        tenants.append(r["id"] if "id" in r else r.get("tenant_id"))
    for i, tid_ in enumerate(tenants[:4]):
        staff.post(f"/platform/tenants/{tid_}/bots", json={"name": f"Assistant {i + 1} for {names[i][:20]}"})
    for i in range(1, 6):
        staff.post("/platform/users", json={"email": f"client{i}.mobile@example.com", "password": PASSWORD,
                                            "organization_id": tenants[i % len(tenants)], "role": ["admin", "editor", "viewer"][i % 3]},
                   ok=(200, 201))
    users = staff.get("/platform/users")
    items = users if isinstance(users, list) else users.get("items") or users.get("users") or []
    out["owner_user_id"] = next((u["id"] for u in items if u["email"] == OWNER_EMAIL), None)
    out["staff_tenant_ids"] = tenants


def main(base: str, out_path: str) -> None:
    db_url = os.environ["DATABASE_URL"]
    name = make_url(db_url).database or ""
    if not name.endswith("_test"):
        raise SystemExit(f"Refusing to seed {name!r}: the name must end in _test.")
    print(f"[seed] host={make_url(db_url).host}:{make_url(db_url).port} database={name}", flush=True)
    engine = create_engine(db_url.replace("postgresql://", "postgresql+psycopg://", 1))

    def sql(q: str, **p):
        with engine.begin() as c:
            return c.execute(text(q), p)

    out: dict[str, object] = {"password": PASSWORD, "emails": {}}
    emails: dict[str, str] = out["emails"]  # type: ignore[assignment]
    emails.update(staff=STAFF_EMAIL, owner=OWNER_EMAIL, viewer=VIEWER_EMAIL, editor=EDITOR_EMAIL)

    # --- accounts ---------------------------------------------------------------------------
    staff = register(base, STAFF_EMAIL)
    sql("UPDATE users SET is_platform_staff = true WHERE email = :e", e=STAFF_EMAIL)
    owner = register(base, OWNER_EMAIL)
    res = owner.post("/provisioning/self-service", json={"client_name": ORG_NAME, "bot_name": BOT_NAME})
    tenant_id = res["result"]["tenant_id"]
    out["tenant_id"] = tenant_id
    tid = f"/tenants/{tenant_id}"

    bots = owner.get(f"{tid}/bots")
    bot_list = bots if isinstance(bots, list) else bots.get("items") or bots.get("bots") or []
    bot_id = bot_list[0]["id"]
    out["bot_id"] = bot_id
    print("[seed] owner org", tenant_id, "bot", bot_id, flush=True)

    staff.login(STAFF_EMAIL)
    staff.patch(f"/platform/tenants/{tenant_id}/plan",
                json={"plan_label": "pro", "reason": "Phone test data needs room for members"})

    # members: viewer + editor by invitation link, one still pending; two more viewers that the
    # phone flow specs change and remove (one per phone project, so reruns never collide)
    for email, role in (
        (VIEWER_EMAIL, "viewer"),
        (EDITOR_EMAIL, "editor"),
        ("flow360.mobile@example.com", "viewer"),
        ("flow430.mobile@example.com", "viewer"),
        (INVITEE_EMAIL, "viewer"),
    ):
        inv = owner.post(f"{tid}/invitations", json={"email": email, "role": role, "expiry_days": 7})
        link = inv["link_path"]
        if email == INVITEE_EMAIL:
            out["invite_link"] = link  # stays pending: the accept-invite page renders it
            continue
        token = link.split("token=")[-1].split("&")[0]
        member = register(base, email)
        r = member.client.post("/api/v1/invitations/accept", json={"token": token},
                               headers={"X-CSRF-Token": member.csrf()})
        if r.status_code not in (200, 201):
            raise RuntimeError(f"accept {email}: {r.status_code} {r.text[:200]}")
    # the new (invited) person does not exist yet; keep the link for /accept-invite
    out["invite_link_new"] = out["invite_link"]
    # one more pending invitation per phone project: the accept-invite phone flow joins with it
    for width in ("360", "430"):
        inv = owner.post(f"{tid}/invitations", json={"email": f"invite{width}.mobile@example.com", "role": "viewer", "expiry_days": 7})
        out[f"invite_link_{width}"] = inv["link_path"]

    seed_bot(owner, tid, out)
    seed_widget(base, out)
    seed_contacts(owner, tid, out)
    seed_channels(tenant_id, out)
    seed_conversations(owner, tid, tenant_id, bot_id, out, engine)
    seed_whatsapp(owner, tid, tenant_id, out)
    seed_automations(owner, tid, out)
    seed_assistant_access(owner, tid, tenant_id, out)
    seed_requests_and_sessions(owner, base, tid, out)
    seed_tokens_and_mfa(base, out)
    seed_staff_data(staff, base, out)
    seed_failed_job(tenant_id, bot_id)
    seed_customer_links(tenant_id, out)
    json.dump(out, open(out_path, "w"), indent=2)
    print("[seed] done", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
