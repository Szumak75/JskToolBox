"""Structural protocols for QueueTool extensions.

Author:  Jacek 'Szumak' Kotlarski --<szumak@virthost.pl>
Created: 2026-12-19

Purpose: Describe small extension contracts without imposing inheritance.
"""

from typing import Protocol, TypeVar, runtime_checkable

T = TypeVar("T")


@runtime_checkable
class MessageQueueProtocol(Protocol[T]):
    """Protocol for queue implementations used by QueueTool."""

    # #[PUBLIC PROPERTIES]######################################################
    @property
    def closed(self) -> bool:
        """Return whether the queue rejects new items."""

    # #[PUBLIC METHODS]#########################################################
    def close(self) -> None:
        """Close the queue for new items."""

    def get(self, timeout: float | None = None) -> T:
        """Remove and return one queued item."""

    def join(self) -> None:
        """Wait until all queued items are marked done."""

    def put(self, item: T, timeout: float | None = None) -> None:
        """Add one item to the queue."""

    def task_done(self) -> None:
        """Mark one retrieved item as processed."""


@runtime_checkable
class Handler(Protocol[T]):
    """Protocol for application message handlers."""

    # #[PUBLIC METHODS]#########################################################
    def __call__(self, message: T) -> object:
        """Handle a message and optionally return a reply.

        ### Arguments:
        * message: T - Message to handle.
        """


# #[EOF]########################################################################
