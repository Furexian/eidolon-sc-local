import sqlite3

from eidolon.memory import _open

_OLD = """\
CREATE TABLE memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    source_character_id TEXT NOT NULL,
    conversation_id TEXT,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    superseded_by INTEGER,
    scope TEXT NOT NULL DEFAULT 'public',
    first_hand INTEGER NOT NULL DEFAULT 1,
    source_generation INTEGER NOT NULL DEFAULT 0,
    rediscovered INTEGER NOT NULL DEFAULT 0,
    UNIQUE (user_id, text)
)
"""


def test_two_characters_can_remember_the_same_words_once_each(tmp_path):
    db = sqlite3.connect(tmp_path / "memories.db")
    db.executescript(_OLD)
    db.execute(
        "INSERT INTO memories (user_id, source_character_id, text, created_at)"
        " VALUES ('u', 'mano', '制作人从小就最喜欢草莓', '2026-12-10T00:00:00+00:00')"
    )
    db.commit()

    _open(db)

    table = db.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='memories'"
    ).fetchone()[0]
    assert "UNIQUE (user_id, text, source_character_id)" in table
    db.execute(
        "INSERT INTO memories (user_id, source_character_id, text, created_at)"
        " VALUES ('u', 'hiori', '制作人从小就最喜欢草莓', '2026-12-10T00:00:00+00:00')"
    )
    assert db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 2
    db.close()


def test_opening_an_old_database_twice_changes_nothing(tmp_path):
    db = sqlite3.connect(tmp_path / "memories.db")
    db.executescript(_OLD)
    db.execute(
        "INSERT INTO memories (user_id, source_character_id, text, created_at)"
        " VALUES ('u', 'mano', '制作人养了一只叫小白的猫', '2026-12-10T00:00:00+00:00')"
    )
    db.commit()

    _open(db)
    _open(db)

    assert db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 1
    db.close()
