"""Transport envelopes for QueueTool.

Author:  Jacek 'Szumak' Kotlarski --<szumak@virthost.pl>
Created: 2026-12-19

Purpose: Keep transport metadata separate from application-owned messages.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Generic, TypeVar
from uuid import UUID, uuid4

from ..basetool import BClasses
from .messages import Message
from .request_reply import ReplyChannel

M = TypeVar("M", bound=Message)
R = TypeVar("R")


def _utc_now() -> datetime:
    """Return the current UTC timestamp."""
    return datetime.now(timezone.utc)


@dataclass(frozen=True, slots=True)
class Envelope(BClasses, Generic[M]):
    """Wrap a message with identifiers and optional request-reply metadata."""

    # #[CONSTRUCTOR]############################################################
    # #[PUBLIC PROPERTIES]######################################################
    message: M
    message_id: UUID = field(default_factory=uuid4)
    correlation_id: UUID | None = None
    reply_to: ReplyChannel[R] | None = None
    created_at: datetime = field(default_factory=_utc_now)


# #[EOF]########################################################################
