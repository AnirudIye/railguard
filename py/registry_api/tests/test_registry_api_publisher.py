import json
from collections.abc import Callable
from typing import Any, NoReturn

import pytest
from confluent_kafka import KafkaException
from sqlalchemy import select
from sqlalchemy.orm import Session

from registry_api.publisher import publish_pending
from rg_common.inventory import LifecycleEvent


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
