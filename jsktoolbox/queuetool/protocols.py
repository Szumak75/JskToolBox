"""Structural protocols for QueueTool extensions.

Author:  Jacek 'Szumak' Kotlarski --<szumak@virthost.pl>
Created: 2026-12-19

Purpose: Describe small extension contracts without imposing inheritance.
"""

from typing import Protocol, TypeVar

T = TypeVar("T")


class Handler(Protocol[T]):
    """Protocol for application message handlers."""

    # #[PUBLIC METHODS]#########################################################
    def __call__(self, message: T) -> object:
        """Handle a message and optionally return a reply.

        ### Arguments:
        * message: T - Message to handle.
        """


# #[EOF]########################################################################
