"""The database: one SQLite file holding the users and their conversations, memories and
usage, next to the story corpus and the embedded text set.

The data access layer (`data_access`, ADR-0028) is the only way into it, but for the
health check (`readable`), on a read-only connection of its own, and for the backup, which
copies it (`VACUUM INTO`), and restoring one in its place (`restore`), each on a
connection of its own opened by `connect`, the same way as the layer's. Each module that
keeps tables in it creates its own tables; which tables hold a user's data, and which rows
of them are the user's, is listed here (`USER_DATA`), and so is every other table
(`NOT_USER_DATA`), so a table cannot be added without being one or the other. A table of a user's data may instead be kept when the user is deleted, but no
longer say whose it is (`ANONYMIZED_USER_DATA`), as activity records are, so that the
numbers they add up to do not change.

Deleting a user (`delete_user_data`) is for good (ADR-0006): what is deleted is
overwritten, not just freed, and the write-ahead log is then emptied
(`Database.checkpoint`), so none of it is left in the files. Deleting a memory, or clearing them all, or a past conversation
(`delete_conversation_data`), overwrites it in the database too, but earlier frames of the write-ahead log may still hold it until a later checkpoint or
the user is deleted."""

import secrets
import sqlite3
from pathlib import Path

USER_DATA = [
    ("memory_vectors", "user_id = ?"),
    ("memories", "user_id = ?"),
    ("photos", "conversation_id IN (SELECT id FROM conversations WHERE user_id = ?)"),
    ("messages", "conversation_id IN (SELECT id FROM conversations WHERE user_id = ?)"),
    ("conversation_events",
     "conversation_id IN (SELECT id FROM conversations WHERE user_id = ?)"),
    ("reach_outs", "conversation_id IN (SELECT id FROM conversations WHERE user_id = ?)"),
    ("reach_out_schedules",
     "conversation_id IN (SELECT id FROM conversations WHERE user_id = ?)"),
    ("calls", "conversation_id IN (SELECT id FROM conversations WHERE user_id = ?)"),
    ("conversations", "user_id = ?"),
    ("relationship_resets", "user_id = ?"),
    ("producer_profiles", "user_id = ?"),
    ("worn_outfits", "user_id = ?"),
    ("outfit_references", "user_id = ?"),
    ("affinities", "user_id = ?"),
    ("schedule_placements", "user_id = ?"),
    ("visit_records", "user_id = ?"),
    ("gift_balances", "user_id = ?"),
    ("gift_backpacks", "user_id = ?"),
    ("gift_rewards", "user_id = ?"),
    ("achievement_progress", "user_id = ?"),
    ("achievement_stages", "user_id = ?"),
    ("usage", "user_id = ?"),
    ("user_limits", "user_id = ?"),
    ("reach_outs_off", "user_id = ?"),
    ("cycles_off", "user_id = ?"),
    ("cycle_records", "user_id = ?"),
    ("sessions", "user_id = ?"),
    ("sign_in_methods", "user_id = ?"),
    ("users", "id = ?"),
]
"""Every table holding a user's data, and which rows are theirs, in an order that deletes
what refers to a row before the row."""

CONVERSATION_DATA = [
    ("photos", "conversation_id = ?"),
    ("messages", "conversation_id = ?"),
    ("conversation_events", "conversation_id = ?"),
    ("reach_outs", "conversation_id = ?"),
    ("reach_out_schedules", "conversation_id = ?"),
    ("calls", "conversation_id = ?"),
]
"""Every table holding a conversation's record, or kept under it as the calls in it are and
when she is to reach out in it next, which is deleted with it, and which rows are its."""

FROM_CONVERSATION = [
    ("memories", "conversation_id = NULL", "conversation_id = ?"),
]
"""Every table whose rows say which conversation they came from, kept when it is deleted: how
they are made to say so no longer, and which rows they are."""

ANONYMIZED_USER_DATA = [
    ("activity_records", "user_id = NULL, anonymous_id = :anonymous", "user_id = :user"),
    ("user_rollups", "who = :anonymous", "who = :user"),
]
"""Every table holding a user's data that is kept when the user is deleted: how its rows
of theirs are made no one's, and which rows they are. `:anonymous` is an id made up anew
for each deleted user, the same for all their rows, so that they still count as one."""

NOT_USER_DATA = frozenset(
    {
        "episodes", "episode_cast", "episode_lines", "episode_passages",
        "story_corpus_version", "embedded_texts",
        "service_calls", "config_overrides", "banned_identities",
        "gifts_opened", "reset_card_grants", "record_rollups",
        "taken_rollups", "call_rollups", "spread_rollups", "achievements_launched",
        "weekly_jobs",
    }
)
"""Every other table: the story corpus, the embedded text set, the calls to outside
services, which say whose turn they were made in only through its activity record, the
configuration the admin console overrides, the ban list, hashes of the identities banned
users since deleted signed in with, which say whose they were to no one, when gifts last
opened, which is no one's, and the reset cards admins have given every user, which say
nothing of who gave them or to whom, and when the achievements launched, which is no
one's, and each week's jobs, the same for everyone.

本地版删掉了价格表、公告、赞助、数据包、云端备份这些服务器功能，它们的表
（price_catalog*、price_overrides、announcements、sponsor、data_package_imports、
backup_runs）不再新建；旧数据库里已有的这些表原样留着，没有代码再读写。"""


HEALTH_READ_TIMEOUT = 2.0
"""How long, in seconds, the health check waits to read the database."""


def connect(path: Path) -> sqlite3.Connection:
    """A connection to the database at `path`, making the directory it is in if need be,
    usable from any thread and waiting up to 30 seconds for another writer."""
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, check_same_thread=False, timeout=30)
    try:
        # Readers need not wait for a writer: the data access layer's readers, the health
        # check and the backup, and the command line in another process, each have a
        # connection to this database.
        db.execute("PRAGMA journal_mode = WAL")
        # In WAL mode a commit need not wait for the disk: losing power may lose the last
        # commits, never corrupt the database.
        db.execute("PRAGMA synchronous = NORMAL")
        # What is deleted is overwritten, not just freed: deleting a user is for good.
        db.execute("PRAGMA secure_delete = ON")
        db.execute("PRAGMA foreign_keys = ON")
    except sqlite3.Error:  # not a database: closed, so that the file can be deleted
        db.close()
        raise
    return db


def readable(path: Path) -> bool:
    """Whether the database at `path` can be read now, on a read-only connection of its
    own, outside the data access layer so as to wait on no write task, nor make a
    database where there is none; for the health check."""
    try:
        db = sqlite3.connect(
            f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=HEALTH_READ_TIMEOUT
        )
        try:
            db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return False
    return True


def copy_database(src: Path, dest: Path) -> None:
    """Copy the whole database at `src` onto `dest` with SQLite's online backup: what is
    still only in `src`'s WAL comes along, a writer on either side is waited for, and
    connections already open on `dest` see the new content. Copying the file itself would
    miss the WAL, and writing over a database in use with its old WAL beside it corrupts it;
    for the local backup export and restore."""
    s = sqlite3.connect(src, timeout=30)
    try:
        d = sqlite3.connect(dest, timeout=30)
        try:
            s.backup(d)
        finally:
            d.close()
    finally:
        s.close()


def quick_check(path: Path) -> str:
    """SQLite's `PRAGMA quick_check` of the database file at `path`: "ok" when it is sound;
    raises `sqlite3.DatabaseError` when it is not a database at all."""
    db = sqlite3.connect(path)
    try:
        [(result,)] = db.execute("PRAGMA quick_check").fetchall()
    finally:
        db.close()
    return result


def delete_user_data(db: sqlite3.Connection, user_id: str) -> None:
    """Delete the user and everything of theirs, for good, but what is only made no one's,
    through `db`, in the caller's transaction; the write-ahead log still holds the pages as
    they were until it is checkpointed. A table not created yet (by a module this process
    has not opened) is passed over."""
    present = tables(db)
    names = {"user": user_id, "anonymous": secrets.token_hex(16)}
    for table, anonymize, where in ANONYMIZED_USER_DATA:
        if table in present:
            db.execute(f"UPDATE {table} SET {anonymize} WHERE {where}", names)
    for table, where in USER_DATA:
        if table in present:
            db.execute(f"DELETE FROM {table} WHERE {where}", (user_id,))


def delete_conversation_data(db: sqlite3.Connection, conversation_id: str, present: set[str] | None = None) -> None:
    """Delete the conversation and its record, for good, through `db`, in the caller's
    transaction; what only says it came from it is kept, saying so no longer. A table not
    created yet (by a module this process has not opened) is passed over."""
    if present is None:
        present = tables(db)
    for table, unlink, where in FROM_CONVERSATION:
        if table in present:
            db.execute(f"UPDATE {table} SET {unlink} WHERE {where}", (conversation_id,))
    for table, where in CONVERSATION_DATA:
        if table in present:
            db.execute(f"DELETE FROM {table} WHERE {where}", (conversation_id,))
    db.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))


def clear_relationship_facts(db: sqlite3.Connection, user_id: str, character_id: str) -> None:
    """「回到开始」：清掉好感、删掉她的私人记忆（聊天记录由调用方删）。

    公众记忆留着，而且仍是她的第一手记忆：是她在聊天里听制作人说的，后来分享给了别人，
    别人提起时才是转述。玩家界面之外没人知道「重置」这回事。
    """
    scope = (user_id, character_id)
    present = tables(db)
    if "affinities" in present:
        db.execute("DELETE FROM affinities WHERE user_id=? AND character_id=?", scope)
    if "memories" not in present:
        return
    columns = {row[1] for row in db.execute("PRAGMA table_info(memories)")}
    if "scope" not in columns:
        db.execute("ALTER TABLE memories ADD COLUMN scope TEXT NOT NULL DEFAULT 'public'")
    if "first_hand" not in columns:
        db.execute("ALTER TABLE memories ADD COLUMN first_hand INTEGER NOT NULL DEFAULT 1")
    if "memory_vectors" in present:
        db.execute(
            "DELETE FROM memory_vectors WHERE user_id=? AND memory_id IN"
            " (SELECT id FROM memories WHERE user_id=? AND source_character_id=?"
            "  AND scope='private')",
            (user_id, *scope),
        )
    db.execute(
        "DELETE FROM memories WHERE user_id=? AND source_character_id=? AND scope='private'",
        scope,
    )


def by_name(db: sqlite3.Connection) -> sqlite3.Cursor:
    """A cursor on `db` whose rows are read by name, leaving the connection's, which other
    modules share, as they are."""
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor


def tables(db: sqlite3.Connection) -> set[str]:
    """The tables in the database, whichever module made them."""
    return {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
