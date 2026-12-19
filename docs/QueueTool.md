# QueueTool Module

**Source:** `jsktoolbox/queuetool/`

QueueTool provides typed in-process communication between Python threads. It
keeps application messages separate from transport metadata and supports
direct delivery, type-based subscriptions, worker lifecycle control, and
request-reply operations.

## Getting Started

```python
from dataclasses import dataclass

from jsktoolbox.queuetool import (
    Dispatcher,
    Envelope,
    Message,
    MessageQueue,
    MessageWorker,
    Observation,
    ObservationKind,
)


@dataclass(frozen=True, slots=True)
class Greeting(Message):
    text: str


queue = MessageQueue()
dispatcher = Dispatcher()
dispatcher.register('greetings', queue)
```

## Message and Envelope

`Message` is a small application-owned contract. Override `validate()` when a
message has domain-specific invariants. `Envelope` adds a UUID, timestamp and
optional reply channel without requiring transport fields in the message.

## MessageQueue

`MessageQueue` wraps a standard-library FIFO queue. `close()` rejects new
messages while allowing already accepted messages to drain. A bounded queue
raises `QueueFullError`; operations on an exhausted closed queue raise
`QueueClosedError`.

## Dispatcher

`Dispatcher.send(endpoint, message)` delivers one message. Register a queue
with `register()`, subscribe by message type with `subscribe()`, and remove a
subscription using `unsubscribe()`. `publish()` sends an independent delivery
to every matching subscription.

An optional observer receives `Observation` instances for successful
publication and rejected delivery:

```python
class DeliveryObserver:
    def on_event(self, event: Observation) -> None:
        if event.kind is ObservationKind.REJECTED:
            print(f'Delivery rejected: {event.error}')


dispatcher = Dispatcher(observer=DeliveryObserver())
```

## MessageWorker

Subclass `MessageWorker` and implement `handle(message)`. Start it with
`start()`, request shutdown with `request_stop()`, and wait with `join()`.
The default `ShutdownPolicy.DRAIN` processes accepted messages before stopping.

```python
class GreetingWorker(MessageWorker[Greeting]):
    def handle(self, message: Greeting) -> None:
        print(message.text)


worker = GreetingWorker(queue)
worker.start()
dispatcher.send('greetings', Greeting('hello'))
worker.request_stop()
worker.join()
```

## Request-Reply

`Dispatcher.request()` sends a message and waits for the value returned by the
worker handler. A missing response raises `RequestTimeoutError`; handler
failures are reported as `HandlerError`. Each request receives a UUID
correlation identifier, available through the request `Envelope` and its
`ReplyChannel`.

Workers report `STARTED`, `PROCESSED`, and `FAILED` events through the same
observer protocol. Observer callback failures do not terminate message
processing. Applications may provide an external diagnostic callback; QueueTool
does not create or configure a logging system.

```python
from jsktoolbox.logstool import LoggerClient

logger_client = LoggerClient(logger_queue, name='QueueTool')
dispatcher = Dispatcher(diagnostic_sink=logger_client.message_error)
worker = GreetingWorker(
    queue,
    diagnostic_sink=logger_client.message_error,
)
```

The application owns the shared logger queue, `LoggerEngine`, and
`ThLoggerProcessor` lifecycle. QueueTool only invokes the supplied callback and
does not select the output destination.

## Extension Protocols

`MessageQueueProtocol` defines the queue contract required by dispatchers and
workers. Applications may provide structurally compatible queue
implementations without inheriting from `MessageQueue`. `Handler` defines the
callable contract for typed application handlers.

Workers may optionally enforce message types at runtime:

```python
worker = GreetingWorker(queue, message_type=Greeting)
```

An envelope containing another message type is rejected before the handler is
called and is reported through the worker observation path.

`ReplyChannel.wait()` cancels a request after a timeout. Replies published
after cancellation are discarded, preventing late results from accumulating
in the channel. Broadcast publication attempts every matching subscriber; if
one or more deliveries fail, `BroadcastDeliveryError` reports the failed
endpoints while successful subscribers retain their messages.

## Consumer Integration

Consuming projects should provide an adapter around `Dispatcher`,
`MessageQueueProtocol`, and `MessageWorker`. The adapter owns domain message
types, endpoint names, worker construction, and shutdown policy. QueueTool
does not depend on the consuming project's database, GUI, network transport,
or payload format.

The integration boundary should be tested independently for direct delivery,
request-reply, shared work queues, correlation identifiers, and worker
shutdown. Existing communication mechanisms should remain isolated until
behavioral parity has been verified.

QueueTool does not define application payloads, GUI events, database messages,
serialization, persistence, retries, or network transports.

## Cancellation and Deadlines

`CancellationToken` provides a thread-safe, idempotent stop signal for workers,
polling loops and nested operations. `Deadline` uses the monotonic clock and
calculates the remaining duration without restarting a caller's original
timeout at each layer:

```python
from jsktoolbox.queuetool import CancellationToken, Deadline

token = CancellationToken()
deadline = Deadline(5.0)

while not token.cancelled:
    wait_timeout = deadline.timeout(0.5)
    if wait_timeout == 0:
        break
    if token.wait(wait_timeout):
        break
```

These primitives do not start threads, close queues, or impose application
shutdown policy. Consumers compose them with their own lifecycle and resource
management.

## Periodic Tasks

`PeriodicTask` runs a callback on a dedicated thread using the monotonic clock.
It supports fixed-delay and fixed-rate scheduling, an initial delay,
`CancellationToken` cancellation, callback exception policies, and
`wait_completed()` notification. It contains no GUI event-loop behavior.

`LifecycleRegistry` provides named component grouping with dependency-aware
startup, duplicate-name detection, reverse shutdown and grouped joining.

## Retry Policies

`RetryPolicy` is an explicit opt-in executor for transient operations. It
supports retryable exception classes, fixed or exponential backoff, delay
ceilings, jitter, total `Deadline` limits and an exhaustion callback. It does
not retry implicitly inside queues or workers.

## Result Values

`Success[T]` and `Failure[E]` provide a typed result boundary for APIs that
prefer controlled failures over universal dictionaries. `unwrap()` and
`unwrap_error()` make invalid access explicit and raise `ValueError`; ordinary
exceptions remain appropriate when exceptional control flow is intended.

## Event Emitter

`EventEmitter[T]` provides ordered, thread-safe callback subscriptions with
token-based removal, optional weak subscriptions, callback failure isolation
and explicit `close()` semantics. It is independent of QueueTool message
routing and can be reused by unrelated components.

## Diagnostics and Metrics Hooks

`DiagnosticEvent`, `MetricSample`, `DiagnosticReporter` and `MetricsReporter`
define backend-independent telemetry contracts for state transitions, queue
depth, operation duration, retries, failures and shutdown outcomes. QueueTool
does not select a logging, metrics or tracing backend.

## Lifecycle Contract

`LifecycleProtocol` defines the common `start()`, `request_stop()`, `join()`
and `state` contract for lifecycle-managed components. `LifecycleState`
provides stable values such as `CREATED`, `RUNNING`, `STOPPING` and `STOPPED`.
`MessageWorker` implements this contract without requiring consumers to
inherit another lifecycle base class.

`DRAIN` processes accepted messages without emitting a shutdown rejection
event. `REJECT_AND_DRAIN` additionally emits a `REJECTED` observation with
`QueueClosedError` when the worker begins rejecting new messages, while still
draining accepted work. `DISCARD` removes pending messages and fails their
reply channels.

Wrapped `MessageRejectedError` and `HandlerError` instances expose the
original exception through `original_error` and preserve it in `__cause__`.
`QueueClosedError` and `QueueFullError` remain direct transport failures.

`LifecycleCoordinator` composes independent lifecycle components. It starts
them in declaration order, requests shutdown in reverse order, optionally
rolls back components after a startup failure, and aggregates lifecycle
failures in `LifecycleError`.

## Closeable Resources

`CloseableResourceProtocol` standardizes resources that reject new work after
closure while completing work already accepted. `MessageQueue.wait_closed()`
returns `True` only after `close()` has been called and every accepted item
has received `task_done()`.

`Envelope[M, R]` now declares both the message type and the reply type.
One-way queues use `Envelope[M, object]`, while request-reply integrations can
state the concrete response type as `Envelope[M, R]`.

`Observation[M]` carries the concrete application message type associated with
an event. Dispatcher validation runs once before an envelope is enqueued;
workers additionally validate the runtime message class before invoking a
handler, but do not repeat domain validation.

Dispatcher endpoints borrow queues supplied by the application. Registering
an existing endpoint raises `EndpointAlreadyRegisteredError`; unregistering
removes routing and subscriptions but does not close the queue. The
application owns queue closure and its lifecycle.
