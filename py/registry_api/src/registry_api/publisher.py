"""Moves lifecycle events from the Postgres outbox to models.lifecycle.v1 (plan D1).

Order per batch: send, flush, mark, commit. A crash or error before the commit leaves the rows
unmarked, so they are sent again (at least once; the scorer's D4 handling makes that harmless).
"""

import json
import logging
import threading
from collections.abc import Callable

from confluent_kafka import KafkaError, KafkaException, Producer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rg_common.inventory import LifecycleEvent, make_engine
from rg_common.settings import Settings

log = logging.getLogger(__name__)
TOPIC = "models.lifecycle.v1"
FLUSH_S = 10
MAX_RETRY_S = 10.0


def publish_pending(
    session: Session,
    produce: Callable[[str, bytes], None],
    flush: Callable[[], None],
    limit: int = 100,
) -> int:
    rows = session.scalars(
        select(LifecycleEvent)
        .where(LifecycleEvent.published_at.is_(None))
        .order_by(LifecycleEvent.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    if not rows:
        return 0
    try:
        for row in rows:
            produce(row.event["model_name"], json.dumps(row.event).encode())
        flush()
    except BaseException:
        session.rollback()
        raise
    for row in rows:
        row.published_at = func.now()
    session.commit()
    return len(rows)


class Publisher:
    def __init__(self, settings: Settings, interval_s: float = 1.0) -> None:
        self._engine = make_engine(settings.database_url)
        self._producer = Producer(
            {
                "bootstrap.servers": settings.rg_kafka_bootstrap,
                "enable.idempotence": True,
                # Given up before the flush is, so no failed batch stays queued behind its resend.
                "message.timeout.ms": 1000 * FLUSH_S - 2000,
            }
        )
        self._interval_s = interval_s
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="lifecycle-publisher", daemon=True)
        self._failed: list[KafkaError] = []

    def _produce(self, key: str, value: bytes) -> None:
        def on_delivery(err: KafkaError | None, _msg: object) -> None:
            if err is not None:
                self._failed.append(err)

        self._producer.produce(TOPIC, value, key, on_delivery=on_delivery)

    def _flush(self) -> None:
        pending = self._producer.flush(FLUSH_S)
        failed, self._failed = self._failed, []
        if failed or pending:
            raise KafkaException(failed[0] if failed else f"{pending} messages not delivered")

    def _run(self) -> None:
        retry_s = self._interval_s
        while not self._stop.is_set():
            wait_s = self._interval_s
            try:
                with Session(self._engine) as session:
                    while publish_pending(session, self._produce, self._flush):
                        pass
                retry_s = self._interval_s
            except Exception:  # D9: schema or broker not ready yet; one traceback, then backoff
                wait_s = retry_s
                log.error("lifecycle publish failed; retrying in %.3g s", wait_s,
                          exc_info=retry_s == self._interval_s)  # fmt: skip
                retry_s = min(2 * retry_s, MAX_RETRY_S)
            self._stop.wait(wait_s)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=15)
