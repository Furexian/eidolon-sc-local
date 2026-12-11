import random
from datetime import UTC, datetime, timedelta

import pytest

from eidolon import call_settings as cs
from eidolon.call_scheduler import Invite, within_limits, window_of


def _row(at: datetime, result: str = "rung") -> dict:
    return {"at": at.isoformat(), "result": result, "character_id": "mano"}


def test_limits_count_the_day_and_the_week():
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    effective = {"per_day": 1, "per_week": 3, "min_gap_minutes": 0,
                 "decline_cooldown_minutes": 0, "miss_cooldown_minutes": 0}
    assert within_limits(now, [], effective)
    assert not within_limits(now, [_row(now - timedelta(hours=2))], effective)

    effective["per_day"] = 2
    assert within_limits(now, [_row(now - timedelta(hours=2))], effective)

    effective["per_week"] = 1
    assert not within_limits(now, [_row(now - timedelta(days=2))], effective)


def test_decline_and_miss_cooldowns():
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    effective = {"per_day": 5, "per_week": 5, "min_gap_minutes": 0,
                 "decline_cooldown_minutes": 360, "miss_cooldown_minutes": 1440}
    declined = [_row(now - timedelta(minutes=30), "declined")]
    assert not within_limits(now, declined, effective)
    assert within_limits(now + timedelta(hours=7), declined, effective)

    missed = [_row(now - timedelta(hours=2), "missed")]
    assert not within_limits(now, missed, effective)
    assert within_limits(now + timedelta(days=1, hours=1), missed, effective)


def test_window_lookup_with_cross_midnight():
    windows = [{"start": "23:30", "end": "00:30"}]
    assert window_of(windows, 23 * 60 + 45) is not None
    assert window_of(windows, 12 * 60) is None


@pytest.mark.asyncio
async def test_tick_puts_an_invite_inside_the_window(tmp_path):
    from eidolon import call_scheduler

    db = cs.connect(tmp_path / "call.db")
    db.execute("CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY)")
    db.execute("INSERT INTO users (id) VALUES ('u')")
    db.commit()
    cs.save(db, "u", cs.GLOBAL, "", {
        "auto": "on", "agent": "off",
        "windows": [{"start": "00:00", "end": "00:40"}],
        "per_day": 1, "per_week": 3, "min_gap_minutes": 0,
        "decline_cooldown_minutes": 0, "miss_cooldown_minutes": 0,
    })
    db.close()

    scheduler = call_scheduler.CallScheduler(
        tmp_path / "call.db", {"mano": object()}, lambda: datetime(2026, 12, 10, 0, 39, tzinfo=UTC),
        "u", timezone="UTC", rng=random.Random(0),
    )
    await scheduler.tick()
    invites = scheduler.pending()
    assert [invite.character_id for invite in invites] == ["mano"]
    assert invites[0].kind == "auto"


@pytest.mark.asyncio
async def test_a_due_appointment_ignores_windows(tmp_path):
    from eidolon import call_scheduler

    db = cs.connect(tmp_path / "call.db")
    db.execute("CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY)")
    db.execute("INSERT INTO users (id) VALUES ('u')")
    db.commit()
    cs.save(db, "u", cs.GLOBAL, "", {"auto": "off", "agent": "off"})
    at = datetime(2026, 12, 10, 3, 0, tzinfo=UTC)
    appointment = cs.add_appointment(db, "u", "mano", at)
    db.close()

    scheduler = call_scheduler.CallScheduler(
        tmp_path / "call.db", {"mano": object()}, lambda: at + timedelta(minutes=1), "u",
    )
    await scheduler.tick()
    invites = scheduler.pending()
    assert len(invites) == 1
    assert invites[0].kind == "appointment"
    assert invites[0].appointment_id == appointment

def test_only_one_call_rings_at_a_time(tmp_path):
    from eidolon.call_scheduler import CallScheduler

    scheduler = CallScheduler(tmp_path / "x.db", {}, lambda: datetime.now(UTC), "u")
    scheduler._put(Invite("mano", "auto", "t"))
    scheduler._put(Invite("hiori", "auto", "t"))
    assert [invite.character_id for invite in scheduler.pending()] == ["mano"]


def test_the_day_is_counted_where_the_producer_is():
    # 上海早上 7 点（UTC 前一天 23 点）打过一次，上海中午再看：是同一天
    now = datetime(2026, 12, 10, 4, 0, tzinfo=UTC)
    effective = {"per_day": 1, "per_week": 9, "min_gap_minutes": 0,
                 "decline_cooldown_minutes": 0, "miss_cooldown_minutes": 0}
    early = [_row(datetime(2026, 12, 9, 23, 0, tzinfo=UTC))]
    assert within_limits(now, early, effective)  # 按 UTC 是前一天
    assert not within_limits(now, early, effective, timezone="Asia/Shanghai")


def test_an_invite_nobody_takes_expires_as_missed(tmp_path):
    from eidolon.call_scheduler import INVITE_TTL, CallScheduler

    clock = {"now": datetime(2026, 12, 10, 12, 0, tzinfo=UTC)}
    db = cs.connect(tmp_path / "call.db")
    appointment = cs.add_appointment(db, "u", "hiori", clock["now"])
    db.close()
    scheduler = CallScheduler(tmp_path / "call.db", {}, lambda: clock["now"], "u")
    scheduler._put(Invite("hiori", "appointment", clock["now"].isoformat(), appointment))
    assert len(scheduler.pending()) == 1

    clock["now"] += INVITE_TTL + timedelta(seconds=1)
    assert scheduler.pending() == []
    scheduler._put(Invite("mano", "auto", clock["now"].isoformat()))
    assert [invite.character_id for invite in scheduler.pending()] == ["mano"]

    db = cs.connect(tmp_path / "call.db")
    try:
        rows = cs.attempts_since(db, "u", clock["now"] - timedelta(hours=1))
        assert [(r["character_id"], r["result"]) for r in rows] == [("hiori", "missed")]
        assert cs.pending_appointments(db, "u") == []
    finally:
        db.close()


def test_agent_switch_decides_whether_she_may_call(tmp_path):
    from eidolon.call_scheduler import CallScheduler

    db = cs.connect(tmp_path / "call.db")
    cs.save(db, "u", cs.GLOBAL, "", {"agent": "off"})
    cs.save(db, "u", cs.CHARACTER, "mano", {"agent": "on"})
    db.close()
    scheduler = CallScheduler(tmp_path / "call.db", {}, lambda: datetime.now(UTC), "u")
    assert scheduler.agent_allowed("mano")
    assert not scheduler.agent_allowed("hiori")
    assert not scheduler.suggest("hiori")
    assert scheduler.suggest("mano")
