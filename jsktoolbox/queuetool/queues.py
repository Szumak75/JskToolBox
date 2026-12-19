"""Thread-safe message queues for QueueTool.

Author:  Jacek 'Szumak' Kotlarski --<szumak@virthost.pl>
Created: 2026-12-19

Purpose: Wrap the standard-library queue with explicit close semantics.
"""

from queue import Empty, Full, Queue
from inspect import currentframe
from threading import Lock
from time import monotonic, sleep
from typing import Generic, Optional, TypeVar

from ..attribtool import ReadOnlyClass
from ..basetool import BData
from ..raisetool import Raise
from .errors import QueueClosedError, QueueFullError

T = TypeVar("T")


class MessageQueue(BData, Generic[T]):
    """Provide a FIFO queue with explicit lifecycle and capacity behavior."""

    # #[CONSTANTS]##############################################################
    class __Keys(object, metaclass=ReadOnlyClass):
        """Immutable keys for internal queue state."""

        # #[CONSTANTS]##########################################################
        CLOSED: str = "__closed__"
        LOCK: str = "__lock__"
        QUEUE: str = "__queue__"

    # #[CONSTRUCTOR]############################################################
    def __init__(self, maxsize: int = 0) -> None:
        """Initialise a queue.

        ### Arguments:
        * maxsize: int - Maximum number of pending items; zero means unbounded.
        """
        if maxsize < 0:
            raise Raise.error(
                "maxsize must not be negative",
                ValueError,
                self.__class__.__name__,
                currentframe(),
            )
        self._set_data(
            key=self.__Keys.QUEUE,
            value=Queue(maxsize=maxsize),
            set_default_type=Queue,
        )
        self._set_data(
            key=self.__Keys.CLOSED,
            value=False,
            set_default_type=bool,
        )
        self._set_data(
            key=self.__Keys.LOCK,
            value=Lock(),
            set_default_type=None,
        )

    # #[PROTECTED PROPERTIES]###################################################
    @property
    def _queue(self) -> Queue[T]:
        """Return the internal queue or report invalid state."""
        queue: Optional[Queue[T]] = self._get_data(key=self.__Keys.QUEUE)
        if queue is None:
            raise Raise.error(
                "Queue storage is not initialized",
                ValueError,
                self._c_name,
                currentframe(),
            )
        return queue

    @property
    def _state_lock(self) -> Lock:
        """Return the state lock or report invalid state."""
        state_lock: Optional[Lock] = self._get_data(key=self.__Keys.LOCK)
        if state_lock is None:
            raise Raise.error(
                "Queue state lock is not initialized",
                ValueError,
                self._c_name,
                currentframe(),
            )
        return state_lock

    # #[PUBLIC PROPERTIES]######################################################
    @property
    def closed(self) -> bool:
        """Return whether this queue rejects new items."""
        with self._state_lock:
            return bool(self._get_data(key=self.__Keys.CLOSED))

    # #[PUBLIC METHODS]#########################################################
    def close(self) -> None:
        """Reject new items while allowing accepted items to drain."""
        with self._state_lock:
            self._set_data(key=self.__Keys.CLOSED, value=True)

    def get(self, timeout: float | None = None) -> T:
        """Remove and return the next item.

        ### Arguments:
        * timeout: float | None - Maximum wait in seconds.

        ### Raises:
        * QueueClosedError: When closed and no pending item remains.
        """
        try:
            return self._queue.get(timeout=timeout)
        except Empty as error:
            if self.closed:
                raise Raise.error(
                    "Queue is closed",
                    QueueClosedError,
                    self._c_name,
                    currentframe(),
                ) from error
            raise

    def join(self) -> None:
        """Wait until all accepted items have been marked done."""
        self._queue.join()

    def put(self, item: T, timeout: float | None = None) -> None:
        """Append an item unless the queue is closed or full.

        ### Arguments:
        * item: T - Item to append.
        * timeout: float | None - Maximum wait in seconds.

        ### Raises:
        * QueueClosedError: When the queue is closed.
        * QueueFullError: When the queue reaches its capacity.
        """
        if timeout is not None and timeout < 0:
            raise Raise.error(
                "timeout must not be negative",
                ValueError,
                self._c_name,
                currentframe(),
            )
        deadline: Optional[float] = None if timeout is None else monotonic() + timeout
        while True:
            with self._state_lock:
                if self._get_data(key=self.__Keys.CLOSED):
                    raise Raise.error(
                        "Queue is closed",
                        QueueClosedError,
                        self._c_name,
                        currentframe(),
                    )
                try:
                    self._queue.put_nowait(item)
                    return
                except Full as error:
                    full_error = error

            if timeout == 0:
                raise Raise.error(
                    "Queue is full",
                    QueueFullError,
                    self._c_name,
                    currentframe(),
                ) from full_error
            if deadline is not None:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise Raise.error(
                        "Queue is full",
                        QueueFullError,
                        self._c_name,
                        currentframe(),
                    ) from full_error
                sleep(min(remaining, 0.05))
            else:
                sleep(0.05)

    def task_done(self) -> None:
        """Mark one retrieved item as processed."""
        self._queue.task_done()


ThreadMessageQueue = MessageQueue


# #[EOF]########################################################################
