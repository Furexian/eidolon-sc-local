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
            for table in ("messages", "photos", "memory_vectors", "affinities"):
                assert len(after[table]) == (4 if table == "messages" else 2)
            assert after["gift_balances"] == after_card["gift_balances"]
            assert await db.read(lambda c: c.execute("SELECT id,superseded_by FROM memories ORDER BY id").fetchall()
                                 ) == [(3, 5), (4, None), (5, None)]
            added = await db.write(backend.memories._add, current, [NewMemory("late")], [],
                                   datetime.now(UTC), generation)
            assert added == []
            await db.write(add_turn, fresh, "after reset", [Segment("はい", "好")])
            assert (await client.post(path, json=body)).json()["id"] == fresh
            assert len(await store.record(fresh)) == 2
    finally:
        await backend.aclose()
