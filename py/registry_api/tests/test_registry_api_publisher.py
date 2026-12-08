import json
import time
from collections.abc import Callable
from typing import Any, NoReturn

import pytest
from confluent_kafka import KafkaError, KafkaException
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from registry_api import publisher
from registry_api.app import create_app
from registry_api.publisher import Publisher, publish_pending
from rg_common.inventory import LifecycleEvent
from rg_common.settings import Settings


def _add(session: Session, action: str, name: str = "fraud_gbm") -> None:
    session.add(LifecycleEvent(event={"model_name": name, "action": action}))
    session.commit()


@pytest.fixture
def one_event(session: Session) -> None:
    _add(session, "PROMOTED_CHAMPION")


@pytest.fixture
def three_events(session: Session) -> None:
    for action in ("PROMOTED_SHADOW", "PROMOTED_CHAMPION", "RETIRED"):
        _add(session, action)


def _no_flush() -> None:
    pass


def _fail_if_called(key: str, value: bytes) -> NoReturn:
    raise AssertionError("produce called with nothing pending")


def _raise_kafka() -> NoReturn:
    raise KafkaException("broker down")


def _recorder(sent: list[Any]) -> Callable[[str, bytes], None]:
    return lambda k, v: sent.append((k, json.loads(v)))


def test_publishes_in_order_and_marks(session: Session, three_events: None) -> None:
    sent: list[Any] = []
    assert publish_pending(session, _recorder(sent), _no_flush) == 3
    assert [k for k, _ in sent] == ["fraud_gbm"] * 3
    assert [e["action"] for _, e in sent] == ["PROMOTED_SHADOW", "PROMOTED_CHAMPION", "RETIRED"]
    assert publish_pending(session, _fail_if_called, _no_flush) == 0
    assert all(r.published_at for r in session.scalars(select(LifecycleEvent)))


def test_limit_caps_a_batch(session: Session, three_events: None) -> None:
    assert publish_pending(session, lambda k, v: None, _no_flush, limit=2) == 2
    assert publish_pending(session, lambda k, v: None, _no_flush, limit=2) == 1


def test_publisher_resends_rows_it_did_not_mark(session: Session, one_event: None) -> None:
    with pytest.raises(KafkaException):
        publish_pending(session, lambda k, v: None, _raise_kafka)  # sent, flush failed
    sent: list[str] = []
    publish_pending(session, lambda k, v: sent.append(k), _no_flush)
    assert sent == ["fraud_gbm"]


def test_produce_failure_marks_nothing(session: Session, three_events: None) -> None:
    calls = 0

    def produce(k: str, v: bytes) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise KafkaException("queue full")

    with pytest.raises(KafkaException):
        publish_pending(session, produce, _no_flush)
    session.expire_all()
    assert not any(r.published_at for r in session.scalars(select(LifecycleEvent)))


class FakeProducer:
    """confluent_kafka.Producer for the publisher thread: flush reports each message's delivery,
    failed with `error` if one is given."""

    def __init__(self, error: KafkaError | None = None) -> None:
        self.error = error
        self.sent: list[tuple[str, Any]] = []
        self._callbacks: list[Callable[[KafkaError | None, object], None]] = []

    def produce(
        self, topic: str, value: bytes, key: str,
        on_delivery: Callable[[KafkaError | None, object], None],
    ) -> None:  # fmt: skip
        self.sent.append((key, json.loads(value)))
        self._callbacks.append(on_delivery)

    def flush(self, timeout: float) -> int:
        for callback in self._callbacks:
            callback(self.error, None)
        self._callbacks.clear()
        return 0


@pytest.fixture
def producer(monkeypatch: pytest.MonkeyPatch) -> Callable[..., FakeProducer]:
    def install(error: KafkaError | None = None) -> FakeProducer:
        fake = FakeProducer(error)
        monkeypatch.setattr(publisher, "Producer", lambda config: fake)
        return fake

    return install


def _until(check: Callable[[], object], seconds: float = 10.0) -> None:
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


def _marked(session: Session) -> list[bool]:
    session.expire_all()
    return [r.published_at is not None for r in session.scalars(select(LifecycleEvent))]


def test_publisher_thread_sends_and_marks(
    settings: Settings, session: Session, one_event: None, producer: Callable[..., FakeProducer]
) -> None:
    fake = producer()
    thread = Publisher(settings, interval_s=0.01)
    thread.start()
    try:
        _until(lambda: _marked(session) == [True])
    finally:
        thread.stop()
    assert fake.sent == [("fraud_gbm", {"model_name": "fraud_gbm", "action": "PROMOTED_CHAMPION"})]


def test_publisher_thread_retries_a_failed_delivery_without_marking(
    settings: Settings, session: Session, one_event: None,
    producer: Callable[..., FakeProducer], caplog: pytest.LogCaptureFixture,
) -> None:  # fmt: skip
    fake = producer(KafkaError(KafkaError._TRANSPORT))
    thread = Publisher(settings, interval_s=0.01)
    thread.start()
    try:
        _until(lambda: len(fake.sent) >= 2)  # sent, failed, sent again on a later tick
    finally:
        thread.stop()
    assert _marked(session) == [False]
    assert "lifecycle publish failed" in caplog.text


def test_the_app_runs_the_publisher_when_rg_publisher_is_1(
    settings: Settings, session: Session, one_event: None,
    producer: Callable[..., FakeProducer], monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    fake = producer()
    monkeypatch.setenv("RG_PUBLISHER", "1")
    with TestClient(create_app(settings)):  # entering runs the lifespan, leaving stops it
        _until(lambda: fake.sent)
    assert _marked(session) == [True]
