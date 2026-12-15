import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import Connection, text

from rg_common.inventory import make_engine
from rg_monitor.consumer import KafkaRecord, write_batch
from rg_monitor.service import (
    close_days,
    closed_through,
    days_to_close,
    seed_partition_max,
    today,
)

START = 1_799_020_800_000  # 2027-01-04T00:00:00Z, the run start
DAY = 86_400_000
DECISIONS, SHADOW, LABELS, DLQ = (
    "payments.decisions.v1",
    "payments.shadow.v1",
    "payments.labels.v1",
    "payments.dlq.v1",
)


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def decision(uetr: str, ms: int, offset: int, *, model: bool = False) -> KafkaRecord:
    body = {
        "uetr": uetr,
        "event_time": iso(ms),
        "decision": "HOLD" if model else "ALLOW",
        "score": 0.7 if model else None,
        "model_name": "fraud_gbm" if model else None,
        "model_version": 3 if model else None,
        "rules_fired": ["R001"],
        "reasons": [],
        "features": [0.5] * 25 if model else [],
        "feature_spec_version": "v1" if model else None,
        "debtor_account": "CA-901-000000000001",
        "creditor_account": "CA-902-000000000002",
        "amount_cents": 1234,
        "decided_at_wall": 1_700_000_000_000,  # wall clock: never a day
        "mode": "MODEL" if model else "RULES_ONLY",
    }
    return KafkaRecord(DECISIONS, 0, offset, ms, json.dumps(body).encode())


def uetr() -> str:
    return str(uuid.uuid4())


@pytest.fixture
def conn(db_url: str) -> Iterator[Connection]:
    engine = make_engine(db_url)
    with engine.connect() as c:
        yield c
    engine.dispose()


def count(conn: Connection, sql: str) -> int:
    n = conn.execute(text(sql)).scalar_one()
    conn.commit()
    return int(n)


def test_batch_lands_in_day_partitions(conn: Connection) -> None:
    batch = [
        decision(uetr(), START + 5_000, 0, model=True),
        decision(uetr(), START + DAY - 1, 1),
        decision(uetr(), START + DAY + 60_000, 2),
    ]
    stats = write_batch(conn, batch, START)
    assert stats.counts == {DECISIONS: 3}
    assert count(conn, "SELECT count(*) FROM decision_log_d1") == 2
    assert count(conn, "SELECT count(*) FROM decision_log_d2") == 1
    row = conn.execute(
        text("SELECT score, model_version, features[1], rules_fired FROM decision_log_d1 "
             "WHERE mode = 'MODEL'")
    ).one()  # fmt: skip
    assert row == (0.7, 3, 0.5, ["R001"])


def test_redelivered_batch_adds_nothing(conn: Connection) -> None:
    """Review Focus 2: killed after the database commit, before the offset commit."""
    u = uetr()
    batch = [
        decision(u, START + 1_000, 7),
        KafkaRecord(SHADOW, 1, 3, START + 1_000, json.dumps({
            "uetr": u, "event_time": iso(START + 1_000), "model_name": "fraud_gbm",
            "model_version": 4, "score": 0.2, "would_decide": "ALLOW", "champion_version": None,
            "champion_decision": "ALLOW",
        }).encode()),
        KafkaRecord(LABELS, 0, 9, START + 2 * DAY, json.dumps({
            "uetr": u, "is_fraud": True, "fraud_type": "ATO",
            "labelled_at": iso(START + 2 * DAY), "source": "CUSTOMER_REPORT",
        }).encode()),
    ]  # fmt: skip
    write_batch(conn, batch, START)
    again = write_batch(conn, batch, START)
    assert again.duplicates == {}
    for table in ("decision_log", "shadow_log", "label_log"):
        assert count(conn, f"SELECT count(*) FROM {table}") == 1


def test_same_uetr_new_offset_counts_duplicate(conn: Connection) -> None:
    u, v = uetr(), uetr()
    first = write_batch(conn, [decision(u, START + DAY + 1, 10)], START)
    assert first.duplicates == {}
    # one duplicate of an earlier batch, and a pair within one batch
    second = write_batch(
        conn,
        [decision(u, START + DAY + 1, 11), decision(v, START + 1, 12), decision(v, START + 1, 13)],
        START,
    )
    assert second.duplicates == {2: 1, 1: 1}
    assert count(conn, "SELECT count(*) FROM decision_log") == 4


def test_dlq_day_from_record_timestamp(conn: Connection) -> None:
    """R5: the record timestamp is the inbound event time; received_at_wall is never a day."""
    body = {
        "received_at_wall": START + 40 * DAY,
        "error_code": "XSD_INVALID",
        "error_detail": "bad",
        "raw": "<x/>",
        "kafka_partition": 2,
        "kafka_offset": 99,
    }
    record = KafkaRecord(DLQ, 0, 5, START + 2 * DAY + 3, json.dumps(body).encode())
    write_batch(conn, [record], START)
    row = conn.execute(text("SELECT sim_day, error_code, kafka_offset FROM dlq_log")).one()
    assert row == (3, "XSD_INVALID", 5)


def test_label_sim_day_from_labelled_at(conn: Connection) -> None:
    labelled = START + 9 * DAY + 123
    body = {
        "uetr": uetr(),
        "is_fraud": True,
        "fraud_type": "MULE",
        "labelled_at": iso(labelled),
        "source": "INVESTIGATION",
    }
    # a record timestamp on another day: the label's own time decides
    write_batch(conn, [KafkaRecord(LABELS, 2, 0, START, json.dumps(body).encode())], START)
    assert count(conn, "SELECT label_sim_day FROM label_log") == 10


def test_today_is_max_event_minus_grace_floored() -> None:
    assert today(START + 3 * DAY + 5 * 60_000, START) == 3  # 10 minutes' grace reaches back
    assert today(START + 3 * DAY + 10 * 60_000, START) == 4
    assert today(START + 10 * 60_000 - 1, START) == 0


def test_days_to_close_from_live_start_without_a_run() -> None:
    # today 90: days 85..89 are closed; 86 already has a run
    assert days_to_close(90, live_start_day=85, done={86}) == [85, 87, 88, 89]
    assert days_to_close(85, live_start_day=85, done=set()) == []
    assert days_to_close(40, live_start_day=85, done=set()) == []


def test_closed_through_is_the_slowest_decision_partition() -> None:
    late, early = START + 3 * DAY + 20 * 60_000, START + 3 * DAY - 60_000
    # partition 1 still sits in day 3, so day 3 is not closed despite partition 0
    assert closed_through({0: late, 1: early}, {0, 1}) == early
    assert today(early, START) == 3
    # both past day 3 plus the grace: day 3 closes
    assert today(closed_through({0: late, 1: late}, {0, 1}) or 0, START) == 4
    # an assigned partition with no records yet: nothing is closed
    assert closed_through({0: late}, {0, 1}) is None
    assert closed_through({}, set()) is None


def test_batch_tracks_max_event_per_decision_partition(conn: Connection) -> None:
    batch = [
        decision(uetr(), START + 5_000, 0),
        decision(uetr(), START + DAY + 9, 1)._replace(partition=2),
        decision(uetr(), START + 7_000, 2),
    ]
    assert write_batch(conn, batch, START).partition_max == {0: START + 7_000, 2: START + DAY + 9}


def test_seed_partition_max_from_decision_log(conn: Connection) -> None:
    """A restart after the replay ended still knows how far each partition got."""
    assert seed_partition_max(conn) == {}
    write_batch(
        conn,
        [
            decision(uetr(), START + 5_000, 0),
            decision(uetr(), START + 2 * DAY + 9, 1),
            decision(uetr(), START + DAY + 4, 2)._replace(partition=3),
        ],
        START,
    )
    assert seed_partition_max(conn) == {0: START + 2 * DAY + 9, 3: START + DAY + 4}


def test_close_days_stops_at_the_first_failed_day() -> None:
    closed: set[int] = set()
    tried: list[int] = []

    def hook(day: int) -> None:
        tried.append(day)
        if day == 2 and tried.count(2) == 1:
            raise RuntimeError("transient")

    close_days([1, 2, 3], hook, closed)
    assert tried == [1, 2] and closed == {1}  # day 3 waits behind day 2
    close_days([2, 3], hook, closed)
    assert tried == [1, 2, 2, 3] and closed == {1, 2, 3}
