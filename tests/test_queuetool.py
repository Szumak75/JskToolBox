"""Tests for QueueTool's first implementation slice."""

from dataclasses import dataclass
from inspect import isabstract
from queue import Empty
from threading import Event, Thread
from time import monotonic
from uuid import UUID, uuid4

import pytest

from jsktoolbox.queuetool import (
    BroadcastDeliveryError,
    CancellationToken,
    CloseableResourceProtocol,
    DiagnosticSink,
    Deadline,
    DiagnosticEvent,
    DiagnosticReporter,
    Dispatcher,
    Envelope,
    EventEmitter,
    Message,
    MessageQueue,
    MessageQueueProtocol,
    MessageWorker,
    MetricSample,
    MetricsReporter,
    QueueClosedError,
    QueueFullError,
    EndpointNotFoundError,
    EndpointAlreadyRegisteredError,
    HandlerError,
    MessageRejectedError,
    Observation,
    ObservationKind,
    PeriodicExceptionPolicy,
    PeriodicMode,
    PeriodicTask,
    ShutdownPolicy,
    TelemetryKind,
    RequestTimeoutError,
    ReplyChannel,
    RetryPolicy,
    BackoffMode,
    Failure,
    Success,
    Handler,
    LifecycleCoordinator,
    LifecycleError,
    LifecycleProtocol,
    LifecycleRegistry,
    LifecycleState,
    WorkerStateError,
)


@dataclass(frozen=True, slots=True)
class Greeting(Message):
    """Neutral message used by the QueueTool tests."""

    text: str


def test_message_validate_and_envelope_metadata() -> None:
    message = Greeting("hello")
    message.validate()
    envelope = Envelope(message)

    assert envelope.message is message
    assert envelope.message_id
    assert envelope.correlation_id is None
    assert envelope.reply_to is None


def test_queue_preserves_fifo_and_rejects_after_close() -> None:
    queue: MessageQueue[int] = MessageQueue()
    queue.put(1)
    queue.put(2)
    queue.close()

    assert queue.get() == 1
    queue.task_done()
    assert queue.get() == 2
    queue.task_done()
    with pytest.raises(QueueClosedError) as closed_error:
        queue.put(3)
    assert "MessageQueue" in str(closed_error.value)
    assert "line:" in str(closed_error.value)
    with pytest.raises(QueueClosedError):
        queue.get(timeout=0.01)
    queue.join()


def test_queue_close_releases_blocked_consumer() -> None:
    queue: MessageQueue[int] = MessageQueue()
    released = Event()

    def consume() -> None:
        with pytest.raises(QueueClosedError):
            queue.get()
        released.set()

    consumer = Thread(target=consume)
    consumer.start()
    queue.close()

    assert released.wait(1)
    consumer.join(1)
    assert not consumer.is_alive()


def test_queue_implements_closeable_resource_protocol() -> None:
    queue: MessageQueue[int] = MessageQueue()

    assert isinstance(queue, CloseableResourceProtocol)
    assert not queue.wait_closed(timeout=0)

    queue.put(1)
    queue.close()
    assert not queue.wait_closed(timeout=0)

    assert queue.get() == 1
    queue.task_done()
    assert queue.wait_closed(timeout=0)


def test_queue_wait_closed_rejects_negative_timeout() -> None:
    queue: MessageQueue[int] = MessageQueue()

    with pytest.raises(ValueError):
        queue.wait_closed(timeout=-1)


def test_periodic_task_runs_until_cancelled_and_notifies_completion() -> None:
    calls: list[int] = []
    completed = Event()

    def callback() -> None:
        calls.append(len(calls))
        if len(calls) >= 3:
            completed.set()

    task = PeriodicTask(callback, interval=0.001)
    task.start()

    assert completed.wait(1)
    task.request_stop()
    assert task.wait_completed(1)
    task.join(1)

    assert len(calls) >= 3
    assert task.state is LifecycleState.STOPPED


def test_periodic_task_reports_and_stops_after_callback_failure() -> None:
    errors: list[BaseException] = []

    def callback() -> None:
        raise RuntimeError("callback failure")

    task = PeriodicTask(
        callback,
        interval=0.001,
        exception_policy=PeriodicExceptionPolicy.STOP,
        error_sink=errors.append,
    )
    task.start()

    assert task.wait_completed(1)
    task.join(1)

    assert len(errors) == 1
    assert isinstance(errors[0], RuntimeError)
    assert task.state is LifecycleState.STOPPED


def test_periodic_task_supports_fixed_rate_and_validation() -> None:
    token = CancellationToken()
    calls: list[int] = []
    task = PeriodicTask(
        lambda: calls.append(1),
        interval=0.001,
        mode=PeriodicMode.FIXED_RATE,
        initial_delay=0.001,
        cancellation_token=token,
    )
    task.start()
    assert token.wait(1) is False
    token.cancel("test")
    assert task.wait_completed(1)
    task.join(1)

    assert calls
    with pytest.raises(ValueError):
        PeriodicTask(lambda: None, interval=0)
    with pytest.raises(ValueError):
        PeriodicTask(lambda: None, interval=1, initial_delay=-1)


def test_retry_policy_retries_selected_failures_and_returns_result() -> None:
    attempts = 0
    exhausted: list[BaseException] = []

    def operation() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise ValueError("temporary")
        return "done"

    policy = RetryPolicy(
        max_attempts=3,
        retryable_exceptions=(ValueError,),
        base_delay=0,
        on_exhausted=exhausted.append,
    )

    assert policy.execute(operation) == "done"
    assert attempts == 3
    assert exhausted == []


def test_retry_policy_preserves_non_retryable_failure_and_notifies() -> None:
    exhausted: list[BaseException] = []
    policy = RetryPolicy(
        max_attempts=4,
        retryable_exceptions=(ValueError,),
        on_exhausted=exhausted.append,
    )

    with pytest.raises(TypeError):
        policy.execute(lambda: (_ for _ in ()).throw(TypeError("fatal")))

    assert len(exhausted) == 1
    assert isinstance(exhausted[0], TypeError)


def test_retry_policy_calculates_exponential_capped_backoff() -> None:
    policy = RetryPolicy(
        max_attempts=4,
        backoff_mode=BackoffMode.EXPONENTIAL,
        base_delay=0.1,
        max_delay=0.25,
    )

    assert policy.delay(1) == 0.1
    assert policy.delay(2) == 0.2
    assert policy.delay(3) == 0.25


def test_retry_policy_honors_deadline_before_next_attempt() -> None:
    attempts = 0
    policy = RetryPolicy(max_attempts=3, base_delay=1)

    def operation() -> None:
        nonlocal attempts
        attempts += 1
        raise ValueError("temporary")

    with pytest.raises(ValueError):
        policy.execute(operation, deadline=Deadline(0))

    assert attempts == 1


def test_result_success_exposes_value_and_rejects_failure_access() -> None:
    result = Success[int, str](42)

    assert result.is_success
    assert not result.is_failure
    assert result.unwrap() == 42
    with pytest.raises(ValueError):
        result.unwrap_error()


def test_result_failure_exposes_error_and_rejects_value_access() -> None:
    result = Failure[int, str]("not found")

    assert result.is_failure
    assert not result.is_success
    assert result.unwrap_error() == "not found"
    with pytest.raises(ValueError):
        result.unwrap()


def test_event_emitter_preserves_order_and_supports_unsubscribe() -> None:
    emitter: EventEmitter[str] = EventEmitter()
    events: list[str] = []
    first = emitter.subscribe(events.append)
    emitter.subscribe(lambda event: events.append(event.upper()))

    assert emitter.emit("hello") == ()
    assert events == ["hello", "HELLO"]
    assert emitter.unsubscribe(first)
    assert not emitter.unsubscribe(first)
    emitter.emit("world")
    assert events == ["hello", "HELLO", "WORLD"]


def test_event_emitter_isolates_callback_failures_and_supports_weak_methods() -> None:
    diagnostics: list[BaseException] = []
    events: list[str] = []

    class Collector:
        def on_event(self, event: str) -> None:
            events.append(event)

    collector = Collector()
    emitter: EventEmitter[str] = EventEmitter(diagnostics.append)
    emitter.subscribe(lambda event: (_ for _ in ()).throw(ValueError(event)))
    emitter.subscribe(collector.on_event, weak=True)

    failures = emitter.emit("event")

    assert len(failures) == 1
    assert isinstance(failures[0], ValueError)
    assert len(diagnostics) == 1
    assert events == ["event"]


def test_event_emitter_close_is_idempotent_and_rejects_new_events() -> None:
    emitter: EventEmitter[str] = EventEmitter()
    emitter.close()
    emitter.close()

    assert emitter.closed
    with pytest.raises(RuntimeError):
        emitter.emit("ignored")
    with pytest.raises(RuntimeError):
        emitter.subscribe(lambda event: None)


def test_telemetry_records_and_protocols_are_backend_independent() -> None:
    event = DiagnosticEvent(
        kind=TelemetryKind.FAILURE,
        component="worker",
        message="handler failed",
        metadata={"attempt": 2},
    )
    sample = MetricSample(
        name="queue.depth",
        value=3,
        tags={"endpoint": "worker"},
    )

    class Diagnostics:
        def report(self, value: DiagnosticEvent) -> None:
            self.value = value

    class Metrics:
        def record(self, value: MetricSample) -> None:
            self.value = value

    diagnostics = Diagnostics()
    metrics = Metrics()
    assert isinstance(diagnostics, DiagnosticReporter)
    assert isinstance(metrics, MetricsReporter)
    diagnostics.report(event)
    metrics.record(sample)

    assert diagnostics.value == event
    assert metrics.value == sample


def test_queue_rejects_unregistered_instance_attributes() -> None:
    queue: MessageQueue[int] = MessageQueue()

    with pytest.raises(AttributeError):
        queue.unregistered_state = 1  # type: ignore[attr-defined]


def test_queue_and_handler_follow_public_protocols() -> None:
    queue: MessageQueue[int] = MessageQueue()

    def handler(message: int) -> str:
        return str(message)

    assert isinstance(queue, MessageQueueProtocol)
    assert isinstance(handler, Handler)


def test_protocols_remain_abstract_when_explicitly_inherited() -> None:
    class IncompleteQueue(MessageQueueProtocol[int]):
        pass

    class IncompleteResource(CloseableResourceProtocol):
        pass

    class IncompleteSink(DiagnosticSink):
        pass

    class IncompleteHandler(Handler[int]):
        pass

    assert all(
        isabstract(protocol)
        for protocol in (
            IncompleteQueue,
            IncompleteResource,
            IncompleteSink,
            IncompleteHandler,
        )
    )


def test_bounded_queue_reports_full_state() -> None:
    queue: MessageQueue[int] = MessageQueue(maxsize=1)
    queue.put(1)

    with pytest.raises(QueueFullError):
        queue.put(2, timeout=0)


def test_dispatcher_sends_and_publishes_by_message_type() -> None:
    dispatcher = Dispatcher()
    direct: MessageQueue[Envelope[Message, object]] = MessageQueue()
    first: MessageQueue[Envelope[Message, object]] = MessageQueue()
    second: MessageQueue[Envelope[Message, object]] = MessageQueue()
    dispatcher.register("direct", direct)
    dispatcher.register("first", first)
    dispatcher.register("second", second)
    dispatcher.subscribe(Greeting, "first")
    dispatcher.subscribe(Greeting, "second")

    message = Greeting("hello")
    dispatcher.send("direct", message)
    dispatcher.publish(message)

    assert direct.get().message is message
    assert first.get().message is message
    assert second.get().message is message


def test_dispatcher_attempts_all_broadcast_subscribers() -> None:
    dispatcher = Dispatcher()
    rejected: MessageQueue[Envelope[Message, object]] = MessageQueue()
    accepted: MessageQueue[Envelope[Message, object]] = MessageQueue()
    dispatcher.register("rejected", rejected)
    dispatcher.register("accepted", accepted)
    dispatcher.subscribe(Greeting, "rejected")
    dispatcher.subscribe(Greeting, "accepted")
    rejected.close()

    with pytest.raises(BroadcastDeliveryError) as error:
        dispatcher.publish(Greeting("hello"))

    assert len(error.value.failures) == 1
    assert accepted.get().message.text == "hello"


def test_dispatcher_reports_missing_and_closed_endpoints() -> None:
    dispatcher = Dispatcher()
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()
    dispatcher.register("worker", queue)
    queue.close()

    with pytest.raises(EndpointNotFoundError):
        dispatcher.send("missing", Greeting("hello"))
    with pytest.raises(QueueClosedError):
        dispatcher.send("worker", Greeting("hello"))


def test_observation_supports_a_typed_message_payload() -> None:
    event: Observation[Greeting] = Observation(
        ObservationKind.PUBLISHED,
        Greeting("typed"),
    )
    message_less_event: Observation[Greeting] = Observation(
        ObservationKind.REJECTED,
        None,
    )

    assert isinstance(event.message, Greeting)
    assert event.message.text == "typed"
    assert message_less_event.message is None


def test_dispatcher_rejects_duplicate_endpoint_registration() -> None:
    dispatcher = Dispatcher()
    dispatcher.register("worker", MessageQueue[Envelope[Message, object]]())

    with pytest.raises(EndpointAlreadyRegisteredError):
        dispatcher.register("worker", MessageQueue[Envelope[Message, object]]())


def test_dispatcher_unregister_does_not_close_borrowed_queue() -> None:
    dispatcher = Dispatcher()
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()
    dispatcher.register("worker", queue)
    dispatcher.unregister("worker")

    queue.put(Envelope(Greeting("still open")))
    assert queue.get().message.text == "still open"
    queue.task_done()


def test_dispatcher_validates_messages_on_publish_only() -> None:
    validations: list[int] = []

    class ValidatedGreeting(Greeting):
        def validate(self) -> None:
            validations.append(1)

    dispatcher = Dispatcher()
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()
    dispatcher.register("worker", queue)
    message = ValidatedGreeting("once")

    dispatcher.send("worker", message)

    assert len(validations) == 1


def test_dispatcher_wraps_message_validation_failures() -> None:
    class InvalidMessage(Message):
        def validate(self) -> None:
            raise ValueError("invalid")

    dispatcher = Dispatcher()
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()
    dispatcher.register("worker", queue)

    with pytest.raises(MessageRejectedError) as error:
        dispatcher.send("worker", InvalidMessage())
    assert isinstance(error.value.original_error, ValueError)
    assert isinstance(error.value.__cause__, ValueError)


def test_dispatcher_observes_publication_and_rejection() -> None:
    events: list[ObservationKind] = []

    class Collector:
        def on_event(self, event: Observation) -> None:
            events.append(event.kind)

    class InvalidMessage(Message):
        def validate(self) -> None:
            raise ValueError("invalid")

    dispatcher = Dispatcher(observer=Collector())
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()
    dispatcher.register("worker", queue)

    dispatcher.send("worker", Greeting("accepted"))
    with pytest.raises(MessageRejectedError):
        dispatcher.send("worker", InvalidMessage())

    assert events == [ObservationKind.PUBLISHED, ObservationKind.REJECTED]


def test_subscription_can_be_removed() -> None:
    dispatcher = Dispatcher()
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()
    dispatcher.register("listener", queue)
    subscription = dispatcher.subscribe(Greeting, "listener")
    dispatcher.unsubscribe(subscription)

    dispatcher.publish(Greeting("ignored"))

    with pytest.raises(Empty):
        queue.get(timeout=0.01)


def test_worker_processes_messages_and_drains_on_stop() -> None:
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()
    processed: list[str] = []
    finished = Event()

    class Worker(MessageWorker[Greeting]):
        def handle(self, message: Greeting) -> None:
            processed.append(message.text)
            if len(processed) == 2:
                finished.set()

    worker = Worker(queue)
    worker.start()
    queue.put(Envelope(Greeting("one")))
    queue.put(Envelope(Greeting("two")))
    assert finished.wait(1)
    worker.request_stop()
    worker.join(1)

    assert processed == ["one", "two"]
    assert not worker.is_alive()


def test_worker_implements_lifecycle_contract() -> None:
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()

    class Worker(MessageWorker[Greeting]):
        def handle(self, message: Greeting) -> None:
            return None

    worker = Worker(queue)

    assert isinstance(worker, LifecycleProtocol)
    assert worker.state is LifecycleState.CREATED

    worker.start()
    assert worker.state is LifecycleState.RUNNING
    worker.request_stop()
    assert worker.state is LifecycleState.STOPPING
    worker.join(1)
    assert worker.state is LifecycleState.STOPPED


def test_lifecycle_coordinator_starts_and_stops_in_deterministic_order() -> None:
    calls: list[str] = []

    class Component:
        def __init__(self, name: str) -> None:
            self.name = name
            self.state = LifecycleState.CREATED

        def start(self) -> None:
            calls.append(f"start:{self.name}")
            self.state = LifecycleState.RUNNING

        def request_stop(self) -> None:
            calls.append(f"stop:{self.name}")
            self.state = LifecycleState.STOPPED

        def join(self, timeout: float | None = None) -> None:
            calls.append(f"join:{self.name}")

    first = Component("first")
    second = Component("second")
    coordinator = LifecycleCoordinator([first, second])

    assert coordinator.state is LifecycleState.CREATED
    coordinator.start()
    assert coordinator.state is LifecycleState.RUNNING
    coordinator.request_stop()
    coordinator.join(timeout=1)

    assert calls == [
        "start:first",
        "start:second",
        "stop:second",
        "stop:first",
        "join:first",
        "join:second",
    ]
    assert coordinator.state is LifecycleState.STOPPED


def test_lifecycle_coordinator_rolls_back_started_components() -> None:
    calls: list[str] = []

    class Component:
        def __init__(self, name: str, fail: bool = False) -> None:
            self.name = name
            self.fail = fail
            self.state = LifecycleState.CREATED

        def start(self) -> None:
            calls.append(f"start:{self.name}")
            if self.fail:
                raise RuntimeError(self.name)
            self.state = LifecycleState.RUNNING

        def request_stop(self) -> None:
            calls.append(f"stop:{self.name}")
            self.state = LifecycleState.STOPPED

        def join(self, timeout: float | None = None) -> None:
            calls.append(f"join:{self.name}")

    first = Component("first")
    failing = Component("failing", fail=True)
    coordinator = LifecycleCoordinator([first, failing])

    with pytest.raises(LifecycleError) as error:
        coordinator.start()

    assert len(error.value.failures) == 1
    assert calls == ["start:first", "start:failing", "stop:first", "join:first"]
    assert coordinator.state is LifecycleState.FAILED


def test_lifecycle_registry_orders_dependencies_and_stops_as_a_group() -> None:
    calls: list[str] = []

    class Component:
        def __init__(self, name: str) -> None:
            self.name = name
            self.state = LifecycleState.CREATED

        def start(self) -> None:
            calls.append(f"start:{self.name}")
            self.state = LifecycleState.RUNNING

        def request_stop(self) -> None:
            calls.append(f"stop:{self.name}")
            self.state = LifecycleState.STOPPED

        def join(self, timeout: float | None = None) -> None:
            calls.append(f"join:{self.name}")

    registry = LifecycleRegistry()
    registry.register("database", Component("database"))
    registry.register("worker", Component("worker"), depends_on=("database",))

    assert registry.names == ("database", "worker")
    registry.start()
    registry.request_stop()
    registry.join(1)

    assert calls == [
        "start:database",
        "start:worker",
        "stop:worker",
        "stop:database",
        "join:database",
        "join:worker",
    ]
    assert registry.state is LifecycleState.STOPPED


def test_lifecycle_registry_rejects_cycles_and_duplicate_names() -> None:
    class Component:
        state = LifecycleState.CREATED

        def start(self) -> None:
            self.state = LifecycleState.RUNNING

        def request_stop(self) -> None:
            self.state = LifecycleState.STOPPED

        def join(self, timeout: float | None = None) -> None:
            return None

    registry = LifecycleRegistry()
    registry.register("first", Component())

    with pytest.raises(WorkerStateError):
        registry.register("first", Component())

    registry.register("second", Component(), depends_on=("third",))
    registry.register("third", Component(), depends_on=("second",))
    with pytest.raises(WorkerStateError):
        registry.start()


def test_worker_can_discard_pending_messages() -> None:
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()
    processed: list[str] = []
    started = Event()
    release = Event()

    class Worker(MessageWorker[Greeting]):
        def handle(self, message: Greeting) -> None:
            processed.append(message.text)
            started.set()
            release.wait(1)

    worker = Worker(queue, shutdown_policy=ShutdownPolicy.DISCARD)
    queue.put(Envelope(Greeting("one")))
    queue.put(Envelope(Greeting("two")))
    worker.start()
    assert started.wait(1)
    worker.request_stop()
    release.set()
    worker.join(1)

    assert processed == ["one"]
    assert not worker.is_alive()


def test_reject_and_drain_reports_shutdown_rejection() -> None:
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()
    events: list[Observation] = []

    class Collector:
        def on_event(self, event: Observation) -> None:
            events.append(event)

    class Worker(MessageWorker[Greeting]):
        def handle(self, message: Greeting) -> None:
            return None

    worker = Worker(
        queue,
        shutdown_policy=ShutdownPolicy.REJECT_AND_DRAIN,
        observer=Collector(),
    )
    worker.start()
    worker.request_stop()
    worker.join(1)

    assert any(
        event.kind is ObservationKind.REJECTED
        and isinstance(event.error, QueueClosedError)
        for event in events
    )


def test_discarded_request_reports_failure_to_waiting_requester() -> None:
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()
    started = Event()
    release = Event()
    channel: ReplyChannel[object] = ReplyChannel()

    class Worker(MessageWorker[Greeting]):
        def handle(self, message: Greeting) -> None:
            started.set()
            release.wait(1)

    worker = Worker(queue, shutdown_policy=ShutdownPolicy.DISCARD)
    queue.put(Envelope(Greeting("active")))
    queue.put(Envelope(Greeting("discarded"), reply_to=channel))
    worker.start()
    assert started.wait(1)

    worker.request_stop()
    release.set()
    with pytest.raises(HandlerError):
        channel.wait(timeout=1)
    worker.join(1)

    assert not worker.is_alive()


def test_observer_failure_does_not_stop_worker() -> None:
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()
    processed: list[str] = []
    finished = Event()
    diagnostics: list[str] = []

    class FailingObserver:
        def on_event(self, event: object) -> None:
            raise RuntimeError("observer failure")

    class Worker(MessageWorker[Greeting]):
        def handle(self, message: Greeting) -> None:
            processed.append(message.text)
            if len(processed) == 2:
                finished.set()

    worker = Worker(
        queue,
        observer=FailingObserver(),
        diagnostic_sink=diagnostics.append,
    )
    worker.start()
    queue.put(Envelope(Greeting("one")))
    queue.put(Envelope(Greeting("two")))
    assert finished.wait(1)
    worker.request_stop()
    worker.join(1)

    assert processed == ["one", "two"]
    assert len(diagnostics) == 4
    assert all("observer callback failed" in item for item in diagnostics)
    assert not worker.is_alive()


def test_worker_rejects_message_outside_declared_type() -> None:
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()

    class OtherMessage(Message):
        pass

    class Worker(MessageWorker[Greeting]):
        def __init__(self) -> None:
            super().__init__(queue, message_type=Greeting)

        def handle(self, message: Greeting) -> None:
            raise AssertionError("Unexpected message reached handler")

    worker = Worker()
    worker.start()
    queue.put(Envelope(OtherMessage()))
    worker.request_stop()
    worker.join(1)

    assert not worker.is_alive()


def test_dispatcher_reports_observer_failure_to_external_sink() -> None:
    diagnostics: list[str] = []

    class FailingObserver:
        def on_event(self, event: Observation) -> None:
            raise RuntimeError("observer failure")

    dispatcher = Dispatcher(
        observer=FailingObserver(),
        diagnostic_sink=diagnostics.append,
    )
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()
    dispatcher.register("worker", queue)

    dispatcher.send("worker", Greeting("hello"))

    assert len(diagnostics) == 1
    assert "dispatcher observer failed" in diagnostics[0]


def test_worker_observes_start_success_and_failure() -> None:
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()
    events: list[Observation] = []
    finished = Event()
    correlation_id = uuid4()

    class Collector:
        def on_event(self, event: Observation) -> None:
            events.append(event)
            if len(events) == 4:
                finished.set()

    class Worker(MessageWorker[Greeting]):
        def handle(self, message: Greeting) -> None:
            if message.text == "failure":
                raise ValueError("handler failure")

    worker = Worker(queue, observer=Collector())
    worker.start()
    queue.put(Envelope(Greeting("success"), correlation_id=correlation_id))
    queue.put(Envelope(Greeting("failure")))
    assert finished.wait(1)
    worker.request_stop()
    worker.join(1)

    assert [event.kind for event in events] == [
        ObservationKind.STARTED,
        ObservationKind.PROCESSED,
        ObservationKind.STARTED,
        ObservationKind.FAILED,
    ]
    assert events[0].correlation_id == correlation_id
    assert events[1].correlation_id == correlation_id
    assert not worker.is_alive()


def test_blocking_put_does_not_prevent_queue_close() -> None:
    queue: MessageQueue[int] = MessageQueue(maxsize=1)
    errors: list[BaseException] = []
    started = Event()

    queue.put(1)

    def put_blocked_item() -> None:
        started.set()
        try:
            queue.put(2)
        except BaseException as error:
            errors.append(error)

    producer = Thread(target=put_blocked_item)
    producer.start()
    assert started.wait(1)
    queue.close()
    producer.join(1)

    assert not producer.is_alive()
    assert len(errors) == 1
    assert isinstance(errors[0], QueueClosedError)


def test_request_reply_returns_handler_result() -> None:
    dispatcher = Dispatcher()
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()
    dispatcher.register("worker", queue)

    class Worker(MessageWorker[Greeting]):
        def handle(self, message: Greeting) -> str:
            return message.text.upper()

    worker = Worker(queue)
    worker.start()
    result = dispatcher.request("worker", Greeting("hello"), timeout=1)
    assert result == "HELLO"
    worker.request_stop()
    worker.join(1)


def test_request_reply_propagates_correlation_id() -> None:
    dispatcher = Dispatcher()
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()
    dispatcher.register("worker", queue)

    with pytest.raises(RequestTimeoutError):
        dispatcher.request("worker", Greeting("hello"), timeout=0)

    envelope = queue.get(timeout=1)
    assert isinstance(envelope.correlation_id, UUID)
    assert envelope.reply_to is not None
    assert envelope.reply_to.correlation_id == envelope.correlation_id
    queue.task_done()


def test_request_reply_reports_handler_failure() -> None:
    dispatcher = Dispatcher()
    queue: MessageQueue[Envelope[Message, object]] = MessageQueue()
    dispatcher.register("worker", queue)

    class Worker(MessageWorker[Greeting]):
        def handle(self, message: Greeting) -> str:
            raise ValueError(message.text)

    worker = Worker(queue)
    worker.start()
    with pytest.raises(HandlerError) as error:
        dispatcher.request("worker", Greeting("failure"), timeout=1)
    assert isinstance(error.value.original_error, ValueError)
    assert isinstance(error.value.__cause__, ValueError)
    worker.request_stop()
    worker.join(1)


def test_reply_channel_discards_late_reply_after_timeout() -> None:
    channel: ReplyChannel[str] = ReplyChannel()

    with pytest.raises(RequestTimeoutError):
        channel.wait(timeout=0)

    channel.reply("late")

    with pytest.raises(RequestTimeoutError):
        channel.wait(timeout=0)
    assert channel.cancelled


def test_reply_channel_times_out_explicitly() -> None:
    channel: ReplyChannel[str] = ReplyChannel()
    started = monotonic()

    with pytest.raises(RequestTimeoutError):
        channel.wait(timeout=0.01)

    assert monotonic() - started < 1


def test_cancellation_token_is_idempotent_and_waitable() -> None:
    token = CancellationToken()

    assert not token.cancelled
    assert not token.wait(timeout=0)

    token.cancel("shutdown")
    token.cancel("second reason")

    assert token.cancelled
    assert token.reason == "shutdown"
    assert token.wait(timeout=0)


def test_cancellation_token_rejects_negative_timeout() -> None:
    token = CancellationToken()

    with pytest.raises(ValueError):
        token.wait(timeout=-1)


def test_deadline_reports_remaining_time_and_constrains_waits() -> None:
    deadline = Deadline(0.05)

    assert not deadline.expired
    assert deadline.remaining is not None
    assert deadline.timeout(maximum=1) <= 0.05

    assert deadline.timeout(maximum=0) == 0


def test_deadline_supports_unbounded_and_expired_operations() -> None:
    unlimited = Deadline()
    expired = Deadline(0)

    assert unlimited.remaining is None
    assert unlimited.timeout(maximum=2) == 2
    assert unlimited.timeout() is None
    assert expired.expired
    assert expired.remaining == 0


def test_deadline_rejects_negative_values() -> None:
    with pytest.raises(ValueError):
        Deadline(-1)
    with pytest.raises(ValueError):
        Deadline().timeout(maximum=-1)
