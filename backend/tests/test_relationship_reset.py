import asyncio
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from eidolon.app import create_app
from eidolon.assembly import build
from eidolon.config import LLMSettings, Settings
from eidolon.memory import NewMemory, _turn_generation
from eidolon.reply_format import Segment
from eidolon.store import NewPhoto, add_turn


def test_private_memories_are_hers_only():
    from eidolon.memory import Memory, _visible

    private = Memory(
        1, "u", "mano", "真乃", "制作人怕黑", "2026-12-01T00:00:00+00:00", None, None,
        "private", True,
    )
    public = Memory(
        2, "u", "mano", "真乃", "制作人喜欢草莓", "2026-12-01T00:00:00+00:00", None, None,
        "public", False,
    )
    assert _visible(private, "mano")
    assert not _visible(private, "hiori")
    assert _visible(public, "hiori")
    assert _visible(public, "mano")


@pytest.mark.asyncio
async def test_reset_api_rolls_back_retries_and_isolates_user_and_character(tmp_path, monkeypatch):
    monkeypatch.setenv("EIDOLON_DEV_LOGIN", "1")
    backend = build(Settings(tmp_path / "game.db", Path(__file__).parents[2] / "characters/characters.toml",
                             LLMSettings("http://localhost", "", "test")))
    db, store = backend.database, backend.store
    try:
        user = await store.local_producer(backend.clock())
        other = await store.create_user("other")
        past, current, neighbor, separate = [await store.create_conversation(owner, who) for owner, who in (
            (user.id, "natsuha"), (user.id, "natsuha"), (user.id, "mano"), (other.id, "natsuha"))]
        def populate(conn):
            for c in (past, current, neighbor, separate):
                add_turn(conn, c.id, "hello", [Segment("はい", "好")], photo=NewPhoto(c.id, "shot: selfie"))
                memory = conn.execute("INSERT INTO memories(user_id,source_character_id,conversation_id,text,created_at)"
                                      " VALUES(?,?,?,?,?)", (c.user_id, c.character_id, c.id, c.id, c.created_at))
                conn.execute("INSERT INTO memory_vectors VALUES(?,?,?,?)", (memory.lastrowid, c.user_id, "v", b"x"))
                conn.execute("INSERT OR REPLACE INTO affinities(user_id,character_id,value,updated_at) VALUES(?,?,?,?)",
                             (c.user_id, c.character_id, 11, c.created_at))
            # A memory written by another character remains linked to its surviving successor.
            conn.execute("INSERT INTO memories(user_id,source_character_id,text,created_at) VALUES(?,?,?,?)",
                         (user.id, "mano", "later", neighbor.created_at))
            conn.execute("UPDATE memories SET superseded_by=1 WHERE id=3")
            conn.execute("UPDATE memories SET superseded_by=5 WHERE id=1")
            conn.execute("INSERT INTO gift_balances(user_id,draws,given_on,reset_cards) VALUES(?,0,?,2)",
                         (user.id, "2026-12-07"))
        def snapshot(conn):
            return {t: conn.execute(f"SELECT * FROM {t} ORDER BY rowid").fetchall() for t in
                    ("conversations", "messages", "photos", "memories", "memory_vectors", "affinities",
                     "gift_balances", "relationship_resets")}
        await db.write(populate)
        generation = await db.read(_turn_generation, current.id)
        transport = httpx.ASGITransport(app=create_app(backend), raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
            path = "/api/characters/natsuha/relationship/reset"
            body = {"request_id": str(uuid4()), "current_id": current.id}
            before = await db.read(snapshot)
            await db.write(lambda c: c.execute("CREATE TRIGGER stop_reset BEFORE INSERT ON conversations BEGIN"
                                               " SELECT RAISE(ABORT,'test interruption'); END"))
            assert (await client.post(path, json=body)).status_code == 500
            assert await db.read(snapshot) == before
            await db.write(lambda c: c.execute("DROP TRIGGER stop_reset"))
            stale = body | {"current_id": separate.id}
            assert (await client.post(path, json=stale)).status_code == 409
            assert await db.read(snapshot) == before

            card = await client.post("/api/gifts/resets?force=1", json={"character_ids": ["natsuha"]})
            assert card.status_code == 200, card.text
            after_card = await db.read(snapshot)
            for table in ("conversations", "messages", "photos", "memories", "memory_vectors"):
                assert after_card[table] == before[table]
            assert await db.read(lambda c: c.execute("SELECT reset_cards FROM gift_balances").fetchone()[0]) == 1

            first, retry = await asyncio.gather(client.post(path, json=body), client.post(path, json=body))
            assert first.status_code == retry.status_code == 200 and first.json() == retry.json()
            fresh = first.json()["id"]
            assert (await client.get("/api/conversations/current?character_id=natsuha")).json()["id"] == fresh
            assert (await client.post(path, json=body | {"request_id": str(uuid4())})).status_code == 409
            assert [c.id for c, *_ in await store.list_conversations(user.id, "natsuha")] == [fresh]
            assert await db.read(lambda c: c.execute("SELECT count(*) FROM messages WHERE conversation_id=?",
                                                    (fresh,)).fetchone()[0]) == 0
            assert await store.get_conversation(neighbor.id) == neighbor
            assert await store.get_conversation(separate.id) == separate
            after = await db.read(snapshot)
            # 「回到开始」只清好感、删私人记忆；公众记忆原样留着，仍然是她的第一手。
            assert len(after["memory_vectors"]) == len(before["memory_vectors"])
            assert len(after["affinities"]) == len(before["affinities"]) - 1
            assert await db.read(lambda c: c.execute("SELECT id,superseded_by FROM memories ORDER BY id").fetchall()
                                 ) == [(1, 5), (2, None), (3, 1), (4, None), (5, None)]
            first_hand = await db.read(lambda c: c.execute(
                "SELECT id, first_hand FROM memories ORDER BY id").fetchall())
            assert first_hand == [(1, 1), (2, 1), (3, 1), (4, 1), (5, 1)]
            assert after["gift_balances"] == after_card["gift_balances"]
            added = await db.write(backend.memories._add, current, [NewMemory("late")], [],
                                   datetime.now(UTC), generation)
            assert added == []
            await db.write(add_turn, fresh, "after reset", [Segment("はい", "好")])
            assert (await client.post(path, json=body)).json()["id"] == fresh
            assert len(await store.record(fresh)) == 2
    finally:
        await backend.aclose()
