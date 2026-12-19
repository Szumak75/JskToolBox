"""Type-based message routing for QueueTool.

Author:  Jacek 'Szumak' Kotlarski --<szumak@virthost.pl>
Created: 2026-12-19

Purpose: Route validated messages to direct endpoints and subscriptions.
"""

from dataclasses import dataclass, field
from inspect import currentframe
from logging import getLogger
from threading import Lock
from typing import Any, Dict, List, Optional, Type
from uuid import UUID, uuid4

from ..attribtool import ReadOnlyClass
from ..basetool import BData
from ..raisetool import Raise
from .envelopes import Envelope
from .errors import (
    EndpointNotFoundError,
    MessageRejectedError,
    QueueClosedError,
)
from .messages import Message
from .observers import Observation, ObservationKind, Observer
from .protocols import MessageQueueProtocol
from .request_reply import ReplyChannel

EnvelopeQueue = MessageQueueProtocol[Envelope[Message]]
_LOGGER = getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Subscription(BData):
    """Identify a registered message-type subscription."""

    # #[CONSTRUCTOR]############################################################
    # #[PUBLIC PROPERTIES]######################################################
    message_type: Type[Message]
    endpoint: str
    subscription_id: UUID = field(default_factory=uuid4)


class Dispatcher(BData):
    """Route messages to registered queues and type subscriptions."""

    # #[CONSTANTS]##############################################################
    class __Keys(object, metaclass=ReadOnlyClass):
        """Immutable keys for dispatcher state."""

        # #[CONSTANTS]##########################################################
        ENDPOINTS: str = "__endpoints__"
        LOCK: str = "__lock__"
        OBSERVER: str = "__observer__"
        SUBSCRIPTIONS: str = "__subscriptions__"

    # #[CONSTRUCTOR]############################################################
    def __init__(self, observer: Observer | None = None) -> None:
        """Initialise an empty dispatcher.

        ### Arguments:
        * observer: Observer | None - Optional delivery observer.
        """
        self._set_data(
            key=self.__Keys.ENDPOINTS,
            value={},
            set_default_type=Dict,
        )
        self._set_data(
            key=self.__Keys.SUBSCRIPTIONS,
            value=[],
            set_default_type=List,
        )
        self._set_data(
            key=self.__Keys.LOCK,
            value=Lock(),
            set_default_type=None,
        )
        self._set_data(
            key=self.__Keys.OBSERVER,
            value=observer,
            set_default_type=Optional[Observer],
        )

    # #[PROTECTED PROPERTIES]###################################################
    @property
    def _endpoints(self) -> Dict[str, EnvelopeQueue]:
        """Return registered endpoints or report invalid state."""
        endpoints: Optional[Dict[str, EnvelopeQueue]] = self._get_data(
            key=self.__Keys.ENDPOINTS
        )
        if endpoints is None:
            raise Raise.error(
                "Dispatcher endpoints are not initialized",
                ValueError,
                self._c_name,
                currentframe(),
            )
        return endpoints

    @property
    def _observer(self) -> Optional[Observer]:
        """Return the optional dispatcher observer."""
        return self._get_data(key=self.__Keys.OBSERVER)

    @property
    def _state_lock(self) -> Lock:
        """Return the dispatcher lock or report invalid state."""
        state_lock: Optional[Lock] = self._get_data(key=self.__Keys.LOCK)
        if state_lock is None:
            raise Raise.error(
                "Dispatcher state lock is not initialized",
                ValueError,
                self._c_name,
                currentframe(),
            )
        return state_lock

    @property
    def _subscriptions(self) -> List[Subscription]:
        """Return subscriptions or report invalid state."""
        subscriptions: Optional[List[Subscription]] = self._get_data(
            key=self.__Keys.SUBSCRIPTIONS
        )
        if subscriptions is None:
            raise Raise.error(
                "Dispatcher subscriptions are not initialized",
                ValueError,
                self._c_name,
                currentframe(),
            )
        return subscriptions

    # #[PUBLIC METHODS]#########################################################
    def publish(self, message: Message) -> None:
        """Publish a message to every matching subscription.

        ### Arguments:
        * message: Message - Message to publish.
        """
        self._validate_message(message)
        envelope = Envelope(message)
        with self._state_lock:
            subscriptions: tuple[Subscription, ...] = tuple(  # noqa: E501
                self._subscriptions
            )
        try:
            for subscription in subscriptions:
                if isinstance(message, subscription.message_type):
                    self._queue_for(subscription.endpoint).put(envelope)
        except Exception as error:
            self._observe(Observation(ObservationKind.REJECTED, message, error))
            raise
        self._observe(Observation(ObservationKind.PUBLISHED, message))

    def register(self, endpoint: str, queue: EnvelopeQueue) -> None:
        """Register a named queue endpoint.

        ### Arguments:
        * endpoint: str - Endpoint name.
        * queue: MessageQueue[Envelope[Message]] - Destination queue.
        """
        with self._state_lock:
            self._endpoints[endpoint] = queue

    def request(
        self, endpoint: str, message: Message, timeout: float | None = None
    ) -> Any:
        """Send a message and wait for the handler result.

        ### Arguments:
        * endpoint: str - Destination endpoint name.
        * message: Message - Request message.
        * timeout: float | None - Maximum wait in seconds.

        ### Returns:
        Any - Value returned by the endpoint handler.
        """
        correlation_id = uuid4()
        channel: ReplyChannel[Any] = ReplyChannel(correlation_id)
        self._send_envelope(
            endpoint,
            Envelope(
                message,
                correlation_id=correlation_id,
                reply_to=channel,
            ),
        )
        return channel.wait(timeout)

    def send(self, endpoint: str, message: Message) -> None:
        """Send a message to one endpoint.

        ### Arguments:
        * endpoint: str - Destination endpoint name.
        * message: Message - Message to send.
        """
        self._send_envelope(endpoint, Envelope(message))

    def subscribe(  # noqa: E501
        self, message_type: Type[Message], endpoint: str
    ) -> Subscription:
        """Subscribe an endpoint to a message type.

        ### Arguments:
        * message_type: Type[Message] - Type routed to the endpoint.
        * endpoint: str - Registered endpoint name.

        ### Returns:
        Subscription - Handle used to remove the subscription.
        """
        self._queue_for(endpoint)
        subscription = Subscription(message_type, endpoint)
        with self._state_lock:
            self._subscriptions.append(subscription)
        return subscription

    def unregister(self, endpoint: str) -> None:
        """Remove an endpoint and its subscriptions.

        ### Arguments:
        * endpoint: str - Endpoint name.
        """
        with self._state_lock:
            self._endpoints.pop(endpoint, None)
            self._subscriptions[:] = [
                item  # noqa: E501
                for item in self._subscriptions
                if item.endpoint != endpoint
            ]

    def unsubscribe(self, subscription: Subscription) -> None:
        """Remove one subscription.

        ### Arguments:
        * subscription: Subscription - Subscription to remove.
        """
        with self._state_lock:
            self._subscriptions[:] = [
                item
                for item in self._subscriptions
                if item.subscription_id != subscription.subscription_id
            ]

    # #[PROTECTED METHODS]######################################################
    def _observe(self, event: Observation) -> None:
        """Send a delivery event to the optional observer.

        ### Arguments:
        * event: Observation - Delivery event to report.
        """
        if self._observer is not None:
            try:
                self._observer.on_event(event)
            except Exception:
                _LOGGER.exception("QueueTool dispatcher observer failed")

    def _queue_for(self, endpoint: str) -> EnvelopeQueue:
        """Return an endpoint queue or raise a routing error.

        ### Arguments:
        * endpoint: str - Endpoint name to resolve.
        """
        with self._state_lock:
            try:
                return self._endpoints[endpoint]
            except KeyError as error:
                raise Raise.error(
                    f"Endpoint '{endpoint}' is not registered",
                    EndpointNotFoundError,
                    self._c_name,
                    currentframe(),
                ) from error

    def _send_envelope(  # noqa: E501
        self, endpoint: str, envelope: Envelope[Message]
    ) -> None:
        """Validate and enqueue one envelope.

        ### Arguments:
        * endpoint: str - Destination endpoint name.
        * envelope: Envelope[Message] - Transport envelope to enqueue.
        """
        try:
            self._validate_message(envelope.message)
            self._queue_for(endpoint).put(envelope)
        except MessageRejectedError:
            raise
        except (EndpointNotFoundError, QueueClosedError) as error:
            self._observe(
                Observation(
                    ObservationKind.REJECTED,
                    envelope.message,
                    error,
                    envelope.correlation_id,
                )
            )
            raise
        except Exception as error:
            self._observe(
                Observation(
                    ObservationKind.REJECTED,
                    envelope.message,
                    error,
                    envelope.correlation_id,
                )
            )
            raise Raise.error(
                "Message was rejected",
                MessageRejectedError,
                self._c_name,
                currentframe(),
            ) from error
        self._observe(
            Observation(
                ObservationKind.PUBLISHED,
                envelope.message,
                correlation_id=envelope.correlation_id,
            )
        )

    def _validate_message(self, message: Message) -> None:
        """Validate one message and preserve a stable public error type.

        ### Arguments:
        * message: Message - Message to validate.
        """
        try:
            message.validate()
        except Exception as error:
            self._observe(Observation(ObservationKind.REJECTED, message, error))
            raise Raise.error(
                "Message was rejected",
                MessageRejectedError,
                self._c_name,
                currentframe(),
            ) from error


# #[EOF]########################################################################
