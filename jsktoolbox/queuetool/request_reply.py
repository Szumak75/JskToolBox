"""Request-reply primitives for QueueTool.

Author:  Jacek 'Szumak' Kotlarski --<szumak@virthost.pl>
Created: 2026-12-19

Purpose: Provide typed replies and explicit timeout behavior.
"""

from queue import Empty, Full, Queue
from inspect import currentframe
from typing import Generic, Optional, Tuple, TypeVar
from uuid import UUID

from ..attribtool import ReadOnlyClass
from ..basetool import BData
from ..raisetool import Raise
from .errors import HandlerError, RequestTimeoutError

R = TypeVar("R")
ReplyValue = Tuple[bool, R | BaseException]


class ReplyChannel(BData, Generic[R]):
    """Store exactly one successful reply or handler failure."""

    # #[CONSTANTS]##############################################################
    class __Keys(object, metaclass=ReadOnlyClass):
        """Immutable keys for reply channel state."""

        # #[CONSTANTS]##########################################################
        CORRELATION_ID: str = "__correlation_id__"
        QUEUE: str = "__queue__"

    # #[CONSTRUCTOR]############################################################
    def __init__(self, correlation_id: UUID | None = None) -> None:
        """Initialise an empty reply channel.

        ### Arguments:
        * correlation_id: UUID | None - Request correlation identifier.
        """
        self._set_data(
            key=self.__Keys.CORRELATION_ID,
            value=correlation_id,
            set_default_type=Optional[UUID],
        )
        self._set_data(
            key=self.__Keys.QUEUE,
            value=Queue(maxsize=1),
            set_default_type=Queue,
        )

    # #[PROTECTED PROPERTIES]###################################################
    @property
    def _correlation_id(self) -> Optional[UUID]:
        """Return the request correlation identifier."""
        return self._get_data(key=self.__Keys.CORRELATION_ID)

    @property
    def _queue(self) -> Queue[ReplyValue]:
        """Return the reply queue or report invalid state."""
        queue: Optional[Queue[ReplyValue]] = self._get_data(  # noqa: E501
            key=self.__Keys.QUEUE
        )
        if queue is None:
            raise Raise.error(
                "Reply queue is not initialized",
                ValueError,
                self._c_name,
                currentframe(),
            )
        return queue

    # #[PUBLIC PROPERTIES]######################################################
    @property
    def correlation_id(self) -> UUID | None:
        """Return the request correlation identifier."""
        return self._correlation_id

    # #[PUBLIC METHODS]#########################################################
    def fail(self, error: BaseException) -> None:
        """Publish a handler failure to the waiting requester.

        ### Arguments:
        * error: BaseException - Failure raised by the request handler.
        """
        self._publish(False, error)

    def reply(self, value: R) -> None:
        """Publish a successful response.

        ### Arguments:
        * value: R - Response value.
        """
        self._publish(True, value)

    def wait(self, timeout: float | None = None) -> R:
        """Wait for and return the response.

        ### Arguments:
        * timeout: float | None - Maximum wait in seconds.

        ### Raises:
        * RequestTimeoutError: When no response arrives before timeout.
        * HandlerError: When the handler reports a failure.
        """
        try:
            success, result = self._queue.get(timeout=timeout)
        except Empty as error:
            raise Raise.error(
                "Request timed out",
                RequestTimeoutError,
                self._c_name,
                currentframe(),
            ) from error
        if not success:
            raise Raise.error(
                "Request handler failed",
                HandlerError,
                self._c_name,
                currentframe(),
            ) from result
        if isinstance(result, BaseException):
            raise Raise.error(
                "Request handler returned an invalid reply",
                HandlerError,
                self._c_name,
                currentframe(),
            )
        return result

    # #[PRIVATE METHODS]########################################################
    def _publish(self, success: bool, value: R | BaseException) -> None:
        """Publish a response once without blocking a worker.

        ### Arguments:
        * success: bool - Whether the value is a successful reply.
        * value: R | BaseException - Reply value or handler failure.
        """
        try:
            self._queue.put_nowait((success, value))
        except Full:
            return


# #[EOF]########################################################################
