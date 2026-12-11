from types import SimpleNamespace
from pathlib import Path

import pytest

from eidolon.assembly import build
from eidolon.config import LLMSettings, Settings
from eidolon.memory import Memory, _memories_prompt

ME = SimpleNamespace(id="mano", name="櫻木真乃")


def memory(**overrides):
    fields = dict(
        id=1, user_id="u", source_character_id="mano", source_character_name="櫻木真乃",
        text="制作人养了一只叫小白的猫", created_at="2026-12-10T02:00:00+00:00",
        scope="public", first_hand=True, source_generation=1,
    )
    fields.update(overrides)
    return Memory(**fields)


def test_her_own_memory_is_first_hand_in_its_generation():
    prompt = _memories_prompt([memory()], ME, "Asia/Shanghai", "开头", 1)
    assert "制作人对你说的" in prompt


def test_her_own_share_from_an_earlier_generation_is_the_confusing_one():
    prompt = _memories_prompt([memory()], ME, "Asia/Shanghai", "开头", 2, "風野灯織")
    assert "是你说给大家听的" in prompt
    assert "風野灯織和你聊起时以为你早就知道" in prompt
    assert "你问过之后她才说这件事是你告诉大家的" in prompt
    assert "翻遍记忆也找不到自己说过这句话" in prompt


def test_another_idols_share_says_who_told_it():
    prompt = _memories_prompt(
        [memory(source_character_id="hiori", source_character_name="風野灯織")],
        ME, "Asia/Shanghai", "开头", 1,
    )
    assert "制作人对風野灯織说的" in prompt
    assert "听風野灯織说" in prompt
    assert "纳闷她现在怎么像是不记得了" in prompt


def test_a_private_memory_is_one_she_keeps_and_is_never_called_public():
    for generation in (1, 2):
        prompt = _memories_prompt([memory(scope="private")], ME, "Asia/Shanghai", "开头", generation)
        assert "只有你们两个人知道" in prompt
        assert "所有偶像都知道" not in prompt
        assert "大家分享" not in prompt


@pytest.mark.asyncio
async def test_each_conversation_begun_after_the_first_counts_a_generation(tmp_path):
    backend = build(Settings(tmp_path / "game.db", Path(__file__).parents[2] / "characters/characters.toml",
                             LLMSettings("http://localhost", "", "test")))
    database, store = backend.database, backend.store
    try:
        user = await store.local_producer(backend.clock())

        def generation():
            return database.read(
                lambda conn: conn.execute(
                    "SELECT generation_index FROM relationship_resets WHERE user_id = ? AND character_id = ?",
                    (user.id, "mano"),
                ).fetchone()[0]
            )

        await store.create_conversation(user.id, "mano")
        assert await generation() == 1
        await store.create_conversation(user.id, "mano")
        assert await generation() == 2
        await store.create_conversation(user.id, "mano")
        assert await generation() == 3

        import uuid

        current = await store.current_conversation(user.id, "mano")
        await store.reset_relationship(user.id, "mano", current.id, uuid.uuid4())
        assert await generation() == 4
    finally:
        await backend.aclose()
