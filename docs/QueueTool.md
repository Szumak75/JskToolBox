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
failures are reported as `HandlerError`.

QueueTool does not define application payloads, GUI events, database messages,
serialization, persistence, retries, or network transports.
