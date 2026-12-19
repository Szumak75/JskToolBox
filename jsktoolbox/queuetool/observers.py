"""Observation hooks for QueueTool.

Author:  Jacek 'Szumak' Kotlarski --<szumak@virthost.pl>
Created: 2026-12-19

Purpose: Expose processing outcomes without changing delivery semantics.
"""

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from ..basetool import BClasses


@dataclass(frozen=True, slots=True)
class Observation(BClasses):
    """Describe one observable worker processing event."""

    # #[CONSTRUCTOR]############################################################
    # #[PUBLIC PROPERTIES]######################################################
    kind: str
    message: Any
    error: BaseException | None = None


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
