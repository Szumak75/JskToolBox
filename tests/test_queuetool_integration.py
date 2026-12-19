"""Integration tests for a consuming-project QueueTool adapter."""

from dataclasses import dataclass
from threading import Event, Lock
from typing import Optional

from jsktoolbox.attribtool import ReadOnlyClass
from jsktoolbox.queuetool import (
    Dispatcher,
    Envelope,
    Message,
    MessageQueue,
    MessageWorker,
    Observation,
    ObservationKind,
    Observer,
    ShutdownPolicy,
)


@dataclass(frozen=True, slots=True)
class WorkRequest(Message):
    """Represent one application-level work request."""

    value: int


class ApplicationWorker(MessageWorker[WorkRequest]):
    """Adapt QueueTool messages to an application service callback."""

    class __Keys(object, metaclass=ReadOnlyClass):
        """Immutable keys for integration worker state."""

        FINISHED: str = "__finished__"
        RESULTS: str = "__results__"
        RESULTS_LOCK: str = "__results_lock__"

    def __init__(
        self,
        queue: MessageQueue[Envelope[WorkRequest, object]],
        results: list[int],
        results_lock: Lock,
        finished: Event,
        observer: Observer | None = None,
    ) -> None:
        """Initialise an application worker.

        ### Arguments:
        * queue: MessageQueue[Envelope[WorkRequest, object]] - Worker queue.
        * results: list[int] - Shared application result storage.
        * results_lock: Lock - Lock protecting result storage.
        * finished: Event - Event set after the expected work completes.
        * observer: Observer | None - Optional processing observer.
        """
        super().__init__(
            queue,
            shutdown_policy=ShutdownPolicy.DRAIN,
            observer=observer,
        )
        self._set_data(
            key=self.__Keys.RESULTS,
            value=results,
            set_default_type=None,
        )
        self._set_data(
            key=self.__Keys.RESULTS_LOCK,
            value=results_lock,
            set_default_type=None,
        )
        self._set_data(
            key=self.__Keys.FINISHED,
            value=finished,
            set_default_type=None,
        )

    @property
    def _finished(self) -> Event:
        """Return the completion event."""
        finished = self._get_data(key=self.__Keys.FINISHED)
        assert isinstance(finished, Event)
        return finished

    @property
    def _results(self) -> list[int]:
        """Return shared result storage."""
        results = self._get_data(key=self.__Keys.RESULTS)
        assert isinstance(results, list)
        return results

    @property
    def _results_lock(self) -> Lock:
        """Return the result storage lock."""
        results_lock: Optional[Lock] = self._get_data(key=self.__Keys.RESULTS_LOCK)
        assert results_lock is not None
        return results_lock

    def handle(self, message: WorkRequest) -> int:
        """Process one application request.

        ### Arguments:
        * message: WorkRequest - Application request.

        ### Returns:
        int - Processed request value.
        """
        result = message.value * 2
        with self._results_lock:
            self._results.append(result)
            if len(self._results) >= 4:
                self._finished.set()
        return result


class ConsumerAdapter:
    """Keep consuming-project wiring outside the QueueTool package."""

    def __init__(self, observer: Observer | None = None) -> None:
        """Initialise the adapter and its application worker."""
        self.queue: MessageQueue[Envelope[WorkRequest, object]] = MessageQueue()
        self.dispatcher = Dispatcher(observer=observer)
        self.results: list[int] = []
        self._results_lock = Lock()
        self._finished = Event()
        self.worker = ApplicationWorker(
            self.queue,
            self.results,
            self._results_lock,
            self._finished,
            observer,
        )
        self.dispatcher.register("application", self.queue)

    def request(self, value: int, timeout: float | None = None) -> int:
        """Send one request through the application adapter.

        ### Arguments:
        * value: int - Application value to process.
        * timeout: float | None - Maximum reply wait time.

        ### Returns:
        int - Processed application value.
        """
        return self.dispatcher.request(
            "application",
            WorkRequest(value),
            timeout=timeout,
        )

    def start(self) -> None:
        """Start the application worker."""
        self.worker.start()

    def stop(self) -> None:
        """Drain accepted requests and stop the application worker."""
        self.worker.request_stop()
        self.worker.join(1)


def test_consumer_adapter_preserves_request_reply_boundary() -> None:
    events: list[Observation] = []

    class Observer:
        def on_event(self, event: Observation) -> None:
            events.append(event)

    adapter = ConsumerAdapter(observer=Observer())
    adapter.start()
    assert adapter.request(21, timeout=1) == 42
    adapter.stop()

    published = [event for event in events if event.kind is ObservationKind.PUBLISHED]
    processed = [event for event in events if event.kind is ObservationKind.PROCESSED]
    assert len(published) == 1
    assert len(processed) == 1
    assert published[0].correlation_id is not None
    assert processed[0].correlation_id == published[0].correlation_id


def test_shared_work_queue_distributes_application_requests() -> None:
    queue: MessageQueue[Envelope[WorkRequest, object]] = MessageQueue()
    results: list[int] = []
    results_lock = Lock()
    finished = Event()
    workers = [
        ApplicationWorker(queue, results, results_lock, finished) for _ in range(2)
    ]
    dispatcher = Dispatcher()
    dispatcher.register("shared", queue)

    for worker in workers:
        worker.start()
    for value in range(4):
        dispatcher.send("shared", WorkRequest(value))

    assert finished.wait(1)
    queue.close()
    for worker in workers:
        worker.join(1)

    assert sorted(results) == [0, 2, 4, 6]
    assert all(not worker.is_alive() for worker in workers)
