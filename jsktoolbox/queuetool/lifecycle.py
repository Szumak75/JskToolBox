"""Worker lifecycle policies.

Author:  Jacek 'Szumak' Kotlarski --<szumak@virthost.pl>
Created: 2026-12-19

Purpose: Make shutdown behavior explicit and inspectable.
"""

from enum import Enum
from inspect import currentframe
from threading import Lock
from typing import Optional, Protocol, Sequence, runtime_checkable

from ..attribtool import ReadOnlyClass
from ..basetool import BData
from ..raisetool import Raise
from .control import Deadline
from .errors import LifecycleError, WorkerStateError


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


class LifecycleCoordinator(BData):
    """Coordinate independent lifecycle components as one resource."""

    # #[CONSTANTS]##############################################################
    class __Keys(object, metaclass=ReadOnlyClass):
        """Immutable keys for coordinator state."""

        COMPONENTS: str = "__components__"
        LOCK: str = "__lock__"
        ROLLBACK: str = "__rollback__"
        STATE: str = "__state__"

    # #[CONSTRUCTOR]############################################################
    def __init__(
        self,
        components: Sequence[LifecycleProtocol],
        rollback_on_failure: bool = True,
    ) -> None:
        """Initialise a lifecycle coordinator.

        ### Arguments:
        * components: Sequence[LifecycleProtocol] - Components in start order.
        * rollback_on_failure: bool - Whether to stop started components when
          a later component fails to start.
        """
        component_list = list(components)
        if not all(
            isinstance(component, LifecycleProtocol) for component in component_list
        ):
            raise Raise.error(
                "All lifecycle components must implement LifecycleProtocol",
                TypeError,
                self.__class__.__name__,
                currentframe(),
            )
        self._set_data(
            key=self.__Keys.COMPONENTS,
            value=component_list,
            set_default_type=None,
        )
        self._set_data(
            key=self.__Keys.LOCK,
            value=Lock(),
            set_default_type=None,
        )
        self._set_data(
            key=self.__Keys.ROLLBACK,
            value=rollback_on_failure,
            set_default_type=bool,
        )
        self._set_data(
            key=self.__Keys.STATE,
            value=LifecycleState.CREATED,
            set_default_type=LifecycleState,
        )

    # #[PROTECTED PROPERTIES]###################################################
    @property
    def _components(self) -> list[LifecycleProtocol]:
        """Return the ordered lifecycle components.

        ### Returns:
        list[LifecycleProtocol] - Components managed by the coordinator.
        """
        components: Optional[list[LifecycleProtocol]] = self._get_data(
            key=self.__Keys.COMPONENTS
        )
        if components is None:
            raise Raise.error(
                "Lifecycle components are not initialized",
                ValueError,
                self._c_name,
                currentframe(),
            )
        return components

    @property
    def _lock(self) -> Lock:
        """Return the coordinator state lock.

        ### Returns:
        Lock - Lock protecting coordinator state transitions.
        """
        lock: Optional[Lock] = self._get_data(key=self.__Keys.LOCK)
        if lock is None:
            raise Raise.error(
                "Lifecycle coordinator lock is not initialized",
                ValueError,
                self._c_name,
                currentframe(),
            )
        return lock

    # #[PUBLIC PROPERTIES]######################################################
    @property
    def state(self) -> LifecycleState:
        """Return the aggregate state of all coordinated components.

        ### Returns:
        LifecycleState - Current aggregate lifecycle state.
        """
        with self._lock:
            stored_state: Optional[LifecycleState] = self._get_data(
                key=self.__Keys.STATE
            )
            if stored_state is LifecycleState.FAILED:
                return stored_state
            states = [component.state for component in self._components]
            if not states or all(state is LifecycleState.CREATED for state in states):
                return LifecycleState.CREATED
            if all(state is LifecycleState.STOPPED for state in states):
                return LifecycleState.STOPPED
            if any(state is LifecycleState.STOPPING for state in states):
                return LifecycleState.STOPPING
            if any(state is LifecycleState.STARTING for state in states):
                return LifecycleState.STARTING
            return LifecycleState.RUNNING

    # #[PUBLIC METHODS]#########################################################
    def join(self, timeout: float | None = None) -> None:
        """Wait for all components in declaration order.

        ### Arguments:
        * timeout: float | None - Shared maximum wait duration.

        ### Raises:
        * LifecycleError: If one or more components fail while joining.
        """
        deadline = Deadline(timeout)
        failures: list[tuple[object, BaseException]] = []
        for component in self._components:
            try:
                component.join(deadline.timeout())
            except Exception as error:
                failures.append((component, error))
        if failures:
            self._set_data(key=self.__Keys.STATE, value=LifecycleState.FAILED)
            raise LifecycleError(failures)

    def request_stop(self) -> None:
        """Stop all components in reverse start order.

        ### Raises:
        * LifecycleError: If one or more components reject the stop request.
        """
        failures: list[tuple[object, BaseException]] = []
        for component in reversed(self._components):
            try:
                component.request_stop()
            except Exception as error:
                failures.append((component, error))
        if failures:
            self._set_data(key=self.__Keys.STATE, value=LifecycleState.FAILED)
            raise LifecycleError(failures)

    def start(self) -> None:
        """Start all components in declaration order.

        A failed startup optionally rolls back already-started components in
        reverse order and reports all failures together.

        ### Raises:
        * LifecycleError: If one or more components fail to start or roll back.
        * WorkerStateError: If the coordinator is not in ``CREATED`` state.
        """
        with self._lock:
            current_state: Optional[LifecycleState] = self._get_data(
                key=self.__Keys.STATE
            )
            if current_state is not LifecycleState.CREATED:
                raise Raise.error(
                    "Lifecycle coordinator has already been started",
                    WorkerStateError,
                    self._c_name,
                    currentframe(),
                )
            self._set_data(key=self.__Keys.STATE, value=LifecycleState.STARTING)
        started: list[LifecycleProtocol] = []
        failures: list[tuple[object, BaseException]] = []
        for component in self._components:
            try:
                component.start()
                started.append(component)
            except Exception as error:
                failures.append((component, error))
                rollback: Optional[bool] = self._get_data(key=self.__Keys.ROLLBACK)
                if rollback:
                    for started_component in reversed(started):
                        try:
                            started_component.request_stop()
                            started_component.join()
                        except Exception as rollback_error:
                            failures.append((started_component, rollback_error))
                break
        if failures:
            self._set_data(key=self.__Keys.STATE, value=LifecycleState.FAILED)
            raise LifecycleError(failures)
        self._set_data(key=self.__Keys.STATE, value=LifecycleState.RUNNING)


# #[EOF]########################################################################
