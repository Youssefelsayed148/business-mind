"""All ORM models. Importing this module registers every table on ``Base.metadata``."""

from app.db.models.types import CITEXT, TSVECTOR

from .away import AwayMessage
from .billing import BillingAccount, BillingEvent
from .channels import ChannelConnection, ChannelEvent
from .chat import (
    Contact,
    ContactIdentity,
    ContactStage,
    Conversation,
    ConversationRead,
    ConversationTag,
    FollowUp,
    InboxEvent,
    Message,
    UsageEvent,
)
from .core import (
    AuditEvent,
    Bot,
    Invitation,
    Membership,
    ProvisioningRequest,
    Session,
    Tenant,
    User,
)
from .identity import (
    Agency,
    AgencyGrant,
    AgencyGrantAssignee,
    AgencyGrantLocation,
    AgencyMembership,
    EmailVerificationToken,
    InvitationLocation,
    Location,
    MembershipLocation,
    OnboardingState,
    PasswordResetToken,
    UserMfa,
    UserRecoveryCode,
)
from .knowledge import (
    Chunk,
    Document,
    Job,
    KnowledgeRevision,
    Source,
    SourcePage,
)
from .linking import CustomerLink, ErasureCase, ManyChannelClaim
from .meta import ChannelCredential, MetaChannelAccount, OAuthState, ScheduledTask
from .operations import ChangeRequest, OrganizationDeletion
from .widget import RateLimitCounter, VisitorSession

__all__ = [
    "AwayMessage",
    "BillingAccount",
    "BillingEvent",
    "CustomerLink",
    "ErasureCase",
    "ManyChannelClaim",
    "Agency",
    "AgencyGrant",
    "AgencyGrantAssignee",
    "AgencyGrantLocation",
    "AgencyMembership",
    "Location",
    "InvitationLocation",
    "MembershipLocation",
    "EmailVerificationToken",
    "OnboardingState",
    "PasswordResetToken",
    "UserMfa",
    "UserRecoveryCode",
    "AuditEvent",
    "ChannelConnection",
    "ChannelCredential",
    "ChannelEvent",
    "ChangeRequest",
    "OrganizationDeletion",
    "Bot",
    "Chunk",
    "CITEXT",
    "Contact",
    "ContactIdentity",
    "ContactStage",
    "Conversation",
    "ConversationRead",
    "ConversationTag",
    "Document",
    "FollowUp",
    "Invitation",
    "InboxEvent",
    "Job",
    "MetaChannelAccount",
    "OAuthState",
    "ScheduledTask",
    "KnowledgeRevision",
    "Membership",
    "Message",
    "ProvisioningRequest",
    "RateLimitCounter",
    "Session",
    "Source",
    "SourcePage",
    "Tenant",
    "TSVECTOR",
    "UsageEvent",
    "User",
    "VisitorSession",
]
