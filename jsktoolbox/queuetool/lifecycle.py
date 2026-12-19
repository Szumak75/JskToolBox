"""Worker lifecycle policies.

Author:  Jacek 'Szumak' Kotlarski --<szumak@virthost.pl>
Created: 2026-12-19

Purpose: Make shutdown behavior explicit and inspectable.
"""

from enum import Enum

from typing import Protocol, runtime_checkable


class LifecycleState(str, Enum):
    """Describe the observable state of a lifecycle-managed component."""

    # #[CONSTANTS]##############################################################
    CREATED = "created"
    FAILED = "failed"
    RUNNING = "running"
    STARTING = "starting"
    STOPPED = "stopped"
    STOPPING = "stopping"


class ShutdownPolicy(str, Enum):
    """Define how accepted messages are handled during worker shutdown.

    ``DRAIN`` rejects new messages and processes items already accepted.
    ``DISCARD`` rejects new messages and removes pending items without
    processing them. ``REJECT_AND_DRAIN`` documents the same queue behavior as
    ``DRAIN`` while making the rejection policy explicit to callers.
    """

    # #[CONSTANTS]##############################################################
    DISCARD = "discard"
    DRAIN = "drain"
    REJECT_AND_DRAIN = "reject_and_drain"


@runtime_checkable
class LifecycleProtocol(Protocol):
    """Define the minimal lifecycle contract for managed components."""

    # #[PUBLIC PROPERTIES]######################################################
    @property
    def state(self) -> LifecycleState:
        """Return the current lifecycle state.

        ### Returns:
        LifecycleState - Current component state.
        """

    # #[PUBLIC METHODS]#########################################################
    def join(self, timeout: float | None = None) -> None:
        """Wait for component termination.

        ### Arguments:
        * timeout: float | None - Maximum wait in seconds.
        """

    def request_stop(self) -> None:
        """Request an idempotent component shutdown."""

    def start(self) -> None:
        """Start the component."""


# #[EOF]########################################################################
