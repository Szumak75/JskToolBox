"""Tests for development concurrency helpers."""

from threading import Event

import pytest

from jsktoolbox.testtool import CapturedThread, ControlledBarrier, wait_until


def test_wait_until_reports_success_and_timeout() -> None:
    ready = Event()
    ready.set()
    wait_until(ready.is_set, timeout=0.1)

    with pytest.raises(TimeoutError):
        wait_until(lambda: False, timeout=0, description="ready flag")


def test_controlled_barrier_releases_all_arrivals() -> None:
    barrier = ControlledBarrier(2)
    results: list[bool] = []
    first = CapturedThread(lambda: results.append(barrier.arrive_and_wait(1)))
    second = CapturedThread(lambda: results.append(barrier.arrive_and_wait(1)))
    first.start()
    second.start()
    assert first.wait(1)
    assert second.wait(1)
    first.join(1)
    second.join(1)

    assert sorted(results) == [False, True]


def test_captured_thread_retains_target_failure() -> None:
    thread = CapturedThread(lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    thread.start()

    assert thread.wait(1)
    thread.join(1)
    assert isinstance(thread.failure, RuntimeError)
