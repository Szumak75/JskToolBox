"""Observation hooks for QueueTool.

Author:  Jacek 'Szumak' Kotlarski --<szumak@virthost.pl>
Created: 2026-12-19

Purpose: Expose processing outcomes without changing delivery semantics.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Any, Protocol, runtime_checkable
from uuid import UUID

from ..basetool import BClasses


class ObservationKind(str, Enum):
    """Identify a QueueTool processing or delivery event."""

    # #[CONSTANTS]##############################################################
    FAILED = "failed"
    PROCESSED = "processed"
    PUBLISHED = "published"
    REJECTED = "rejected"
    STARTED = "started"


@dataclass(frozen=True, slots=True)
class Observation(BClasses):
    """Describe one observable worker processing event."""

    # #[CONSTRUCTOR]############################################################
    # #[PUBLIC PROPERTIES]######################################################
    kind: ObservationKind
    message: Any
    error: BaseException | None = None
    correlation_id: UUID | None = None


@runtime_checkable
class Observer(Protocol):
    """Protocol implemented by QueueTool observation consumers."""

    # #[PUBLIC METHODS]#########################################################
    def on_event(self, event: Observation) -> None:
        """Receive one processing observation.

        ### Arguments:
        * event: Observation - Processing event to observe.
        """


# #[EOF]########################################################################
