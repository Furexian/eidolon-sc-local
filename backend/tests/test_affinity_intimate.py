from pathlib import Path

import pytest

from eidolon.affinity import Judged, ends, warns, weighed
from eidolon.assembly import build
from eidolon.config import LLMSettings, Settings


def test_an_intimate_idol_does_not_end_the_conversation_over_being_out_of_line():
    upset = Judged(1, out_of_line=True)
    assert ends(upset, cools=False, out_of_line_before=1, hurt_before=[], intimate=True) is None
    assert ends(upset, cools=False, out_of_line_before=1, hurt_before=[]) == "out_of_line"
    # 亲密及以上也不为越界威胁要走。
    assert warns(upset, cools=False, out_of_line_before=1, hurt_before=[], intimate=True) is False



def test_repeated_out_of_line_at_intimate_never_ends_it_without_a_warning():
    upset = Judged(1, out_of_line=True)
    # 亲密时每一次越界都只记在好感上，连着几次也不结束、不威胁。
    hurts, out_of_line = [], 0
    for _ in range(5):
        assert ends(upset, False, out_of_line, hurts, intimate=True) is None
        assert not warns(upset, False, out_of_line, hurts, intimate=True)
        weight, counted = weighed(upset, intimate=True)
        hurts.append(weight)
        out_of_line += counted
    assert (sum(hurts), out_of_line) == (0.0, 0)

    # 掉出亲密之后照平常的规矩：第一次越界先警告，第二次才结束。
    assert ends(upset, False, out_of_line, hurts) is None
    assert warns(upset, False, out_of_line, hurts)
    weight, counted = weighed(upset)
    hurts.append(weight)
    out_of_line += counted
    assert ends(upset, False, out_of_line, hurts) == "out_of_line"


def test_only_out_of_line_at_intimate_is_left_out_of_the_count():
    assert weighed(Judged(1, out_of_line=True)) == (6.0, True)
    assert weighed(Judged(0), intimate=True)[0] > 0  # 亲密时明显伤害她的话照样算
    assert weighed(None, intimate=True) == (0.0, False)

@pytest.mark.asyncio
async def test_being_out_of_line_at_intimate_takes_a_lot_off_affinity(tmp_path):
    backend = build(Settings(tmp_path / "game.db", Path(__file__).parents[2] / "characters/characters.toml",
                             LLMSettings("http://localhost", "", "test")))
    database, store = backend.database, backend.store
    try:
        user = await store.local_producer(backend.clock())

        def seed(conn):
            conn.execute(
                "INSERT OR REPLACE INTO affinities (user_id, character_id, value, updated_at,"
                " cooling, gained_today, gained_on, considerate_today)"
                " VALUES (?, ?, ?, ?, 0, 0, ?, 0)",
                (user.id, "mano", 90.0, "2026-12-10T00:00:00+00:00", "2026-12-10"),
            )

        await database.write(seed)
        change, status = await database.write(
            backend.affinities.change, user.id, "mano", Judged(1, out_of_line=True)
        )
        assert change is not None and change.deeply_upset
        assert status.tier == "close"
        value = await database.read(
            lambda conn: conn.execute(
                "SELECT value FROM affinities WHERE user_id = ? AND character_id = ?",
                (user.id, "mano"),
            ).fetchone()[0]
        )
        assert value == pytest.approx(78.0)
    finally:
        await backend.aclose()
