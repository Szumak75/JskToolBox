"""QueueTool exception hierarchy.

Author:  Jacek 'Szumak' Kotlarski --<szumak@virthost.pl>
Created: 2026-12-19

Purpose: Keep transport, routing, lifecycle and request failures distinct.
"""

from ..attribtool import NoDynamicAttributes


class QueueToolError(NoDynamicAttributes, Exception):
    """Base exception for QueueTool failures."""

    # #[CONSTRUCTOR]############################################################


class QueueClosedError(QueueToolError):
    """Raised when an operation targets a closed queue."""

    # #[CONSTRUCTOR]############################################################


class QueueFullError(QueueToolError):
    """Raised when a bounded queue cannot accept a message."""

    # #[CONSTRUCTOR]############################################################


class EndpointNotFoundError(QueueToolError):
    """Raised when a dispatcher endpoint is not registered."""

    # #[CONSTRUCTOR]############################################################


class MessageRejectedError(QueueToolError):
    """Raised when a message fails validation or routing."""

    # #[CONSTRUCTOR]############################################################


class RequestTimeoutError(QueueToolError, TimeoutError):
    """Raised when a request does not receive a reply before its timeout."""

    # #[CONSTRUCTOR]############################################################


class WorkerStateError(QueueToolError):
    """Raised when a worker lifecycle operation is invalid."""

    # #[CONSTRUCTOR]############################################################


class HandlerError(QueueToolError):
    """Raised when a worker handler fails while processing a message."""

    # #[CONSTRUCTOR]############################################################


# #[EOF]########################################################################
