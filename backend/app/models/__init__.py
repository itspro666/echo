"""All ORM models, imported so that Alembic sees complete metadata."""

from app.models.account import (
    AuditEvent,
    EmailVerificationToken,
    PasswordResetToken,
    RefreshToken,
    User,
    UserConsent,
)
from app.models.chat import Conversation, Message
from app.models.goals import Goal, GoalMilestone
from app.models.insights import MoodLog
from app.models.memory import (
    Memory,
    MemoryAccessLog,
    MemoryEntity,
    MemoryRelationship,
    MemoryVersion,
)
from app.models.system import (
    ApiUsage,
    BackgroundJob,
    DataExportRequest,
    Notification,
    Subscription,
    UserSettings,
)

__all__ = [
    "ApiUsage",
    "AuditEvent",
    "BackgroundJob",
    "Conversation",
    "DataExportRequest",
    "EmailVerificationToken",
    "Goal",
    "GoalMilestone",
    "Memory",
    "MemoryAccessLog",
    "MemoryEntity",
    "MemoryRelationship",
    "MemoryVersion",
    "Message",
    "MoodLog",
    "Notification",
    "PasswordResetToken",
    "RefreshToken",
    "Subscription",
    "User",
    "UserConsent",
    "UserSettings",
]
