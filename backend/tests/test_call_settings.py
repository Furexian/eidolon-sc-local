from datetime import UTC, datetime

import pytest

from eidolon import call_settings as cs


def test_windows_are_clamped_and_require_half_an_hour():
    assert cs.normalize_windows([{"start": "21:00", "end": "23:00"}]) == [
        {"start": "21:00", "end": "23:00"}
    ]
    with pytest.raises(cs.BadWindow):
        cs.normalize_windows([{"start": "21:00", "end": "21:20"}])
    with pytest.raises(cs.BadWindow):
        cs.normalize_windows([{"start": "10:00", "end": "10:00"}])


def test_cross_midnight_is_allowed():
    windows = cs.normalize_windows([{"start": "23:30", "end": "00:30"}])
    assert cs.window_minutes(windows[0]) == 60
    assert cs.inside(windows[0], 23 * 60 + 45)
    assert cs.inside(windows[0], 0)
    assert not cs.inside(windows[0], 12 * 60)


def test_overlap_is_refused_but_adjacent_is_fine():
    cs.normalize_windows([
        {"start": "12:00", "end": "13:00"},
        {"start": "13:00", "end": "14:00"},
    ])
    with pytest.raises(cs.BadWindow):
        cs.normalize_windows([
            {"start": "12:00", "end": "14:00"},
            {"start": "13:00", "end": "15:00"},
        ])


def test_bad_clock_falls_back_to_the_nearest_valid_time():
    assert cs.parse_clock("25:00") == 23 * 60 + 59
    assert cs.parse_clock("12:70") == 13 * 60 + 10
    assert cs.parse_clock("9:05") == 9 * 60 + 5


def test_settings_roundtrip_and_inheritance(tmp_path):
    db = cs.connect(tmp_path / "call.db")
    try:
        db.execute("INSERT INTO call_settings (user_id, scope, character_id, auto, agent, windows,"
                   " per_day, per_week, min_gap_minutes, decline_cooldown_minutes,"
                   " miss_cooldown_minutes, updated_at)"
                   " VALUES ('u', 'global', '', 'off', 'off', '[]', 1, 3, 240, 360, 1440, '')")
        db.commit()

        g, ch = cs.settings_for(db, "u", "mano")
        assert ch.windows == ()  # 没存过的角色跟随全局
        effective = cs.effective(g, ch)
        assert effective["auto"] is False and effective["agent"] is False
        assert effective["windows"] == []  # 全局存了空时段：她不会自动打来

        saved = cs.save(db, "u", cs.GLOBAL, "", {"auto": "on", "agent": "on",
                                                 "windows": [{"start": "20:00", "end": "22:00"}]})
        assert saved.auto == "on" and len(saved.windows) == 1

        cs.save(db, "u", cs.CHARACTER, "mano", {"auto": "on", "agent": "off"})
        g, ch = cs.settings_for(db, "u", "mano")
        effective = cs.effective(g, ch)
        assert effective["auto"] is True and effective["agent"] is False
    finally:
        db.close()


def test_appointments_and_attempts(tmp_path):
    db = cs.connect(tmp_path / "call.db")
    try:
        when = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
        appointment = cs.add_appointment(db, "u", "mano", when)
        pending = cs.pending_appointments(db, "u")
        assert [row["id"] for row in pending] == [appointment]
        cs.close_appointment(db, appointment, "missed")
        assert cs.pending_appointments(db, "u") == []

        cs.record_attempt(db, "u", "mano", "auto", "rung", when)
        assert len(cs.attempts_since(db, "u", when)) == 1
    finally:
        db.close()


def test_never_saved_global_has_the_three_default_windows(tmp_path):
    db = cs.connect(tmp_path / "call.db")
    try:
        g, ch = cs.settings_for(db, "u", "mano")
        assert cs.effective(g, ch)["windows"] == [dict(w) for w in cs.DEFAULT_WINDOWS]
    finally:
        db.close()


def test_character_frequencies_follow_global_unless_set(tmp_path):
    db = cs.connect(tmp_path / "call.db")
    try:
        cs.save(db, "u", cs.GLOBAL, "", {"per_day": 5, "per_week": 20, "min_gap_minutes": 30})
        g, ch = cs.settings_for(db, "u", "mano")
        effective = cs.effective(g, ch)
        assert (effective["per_day"], effective["per_week"], effective["min_gap_minutes"]) == (5, 20, 30)

        # 存了别的项的角色，频率照样跟随全局
        cs.save(db, "u", cs.CHARACTER, "mano", {"auto": "on"})
        g, ch = cs.settings_for(db, "u", "mano")
        assert cs.effective(g, ch)["per_day"] == 5

        # 0 就是 0，不是跟随全局
        cs.save(db, "u", cs.CHARACTER, "mano", {"per_day": 0})
        g, ch = cs.settings_for(db, "u", "mano")
        assert cs.effective(g, ch)["per_day"] == 0

        # 负数回到跟随全局；全局的频率不会小于 0
        cs.save(db, "u", cs.CHARACTER, "mano", {"per_day": -5})
        cs.save(db, "u", cs.GLOBAL, "", {"per_week": -3})
        g, ch = cs.settings_for(db, "u", "mano")
        assert ch.per_day == cs.INHERIT and g.per_week == 0
        assert cs.effective(g, ch)["per_day"] == 5
    finally:
        db.close()


def test_old_character_rows_with_factory_frequencies_start_following_global(tmp_path):
    path = tmp_path / "call.db"
    db = cs.connect(path)
    db.execute("DELETE FROM call_settings_meta")
    for cid, per_day in (("mano", 1), ("hiori", 2)):
        db.execute("INSERT INTO call_settings (user_id, scope, character_id, per_day, per_week,"
                   " min_gap_minutes, decline_cooldown_minutes, miss_cooldown_minutes, updated_at)"
                   " VALUES ('u', 'character', ?, ?, 3, 240, 360, 1440, '')", (cid, per_day))
    db.commit()
    db.close()

    db = cs.connect(path)
    try:
        _, characters = cs.load(db, "u")
        assert characters["mano"].per_day == cs.INHERIT
        assert characters["hiori"].per_day == 2  # 动过的留着
        cs.save(db, "u", cs.CHARACTER, "hiori", {"per_day": 1, "per_week": 3})
    finally:
        db.close()
    db = cs.connect(path)  # 迁移只做一次：之后自己选的出厂值不会被改掉
    try:
        _, characters = cs.load(db, "u")
        assert characters["hiori"].per_day == 1
    finally:
        db.close()


def test_midnight_as_end_crosses_into_the_next_day():
    windows = cs.normalize_windows([{"start": "22:00", "end": "24:00"}])
    assert windows == [{"start": "22:00", "end": "00:00"}]
    assert cs.window_minutes(windows[0]) == 120
    assert cs.inside(windows[0], 23 * 60 + 59)
