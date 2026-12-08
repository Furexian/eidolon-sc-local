import sqlite3
from datetime import UTC, datetime, timedelta, timezone

import pytest

from eidolon.store import _conversations, _open, _past_conversation, _record_page, _see_reach_outs, read_record


@pytest.fixture
def db():
    conn = sqlite3.connect(":memory:")
    _open(conn)
    yield conn
    conn.close()


@pytest.mark.parametrize("size", [1, 2, 7, 80])
def test_pages_reassemble_the_exact_record_and_refresh_the_same_window(db, size):
    start = datetime(2026, 1, 7, tzinfo=UTC)
    for i in range(31):
        at = start + timedelta(seconds=60 if i == 6 else i, microseconds=999997)
        local = at.astimezone(timezone(timedelta(hours=-5 if i % 2 else 9)))
        # Basic ISO is legal in an imported record and SQLite's date functions omit it.
        stamp = local.isoformat() if i % 8 else local.strftime("%Y%m%dT%H%M%S.%f%z")
        for role in (("character",) if i < 2 else ("user", "character")):
            db.execute("INSERT INTO messages(conversation_id,role,text,ja,zh,created_at)"
                       " VALUES('c',?,'hi','やあ','好',?)", (role, stamp))
        for delta in (-1, 0, 1):
            event_at = (local + timedelta(microseconds=delta)).isoformat() if delta else stamp
            db.execute("INSERT INTO conversation_events(conversation_id,kind,created_at) VALUES('c',?,?)",
                       ("ended" if i == 0 and not delta else "hung_up", event_at))
        db.execute("INSERT INTO reach_outs(conversation_id,ja,zh,segments,created_at)"
                   " VALUES('c','やあ','好','[]',?)", (stamp,))
    db.execute("INSERT INTO photos(id,conversation_id,message_id,tag,status,created_at,updated_at)"
               " VALUES('p','c',2,'gym','pending',?,?)", (start.isoformat(), start.isoformat()))
    expected = read_record(db, "c")
    page, unseen = _record_page(db, "c", size, None, None)
    assert unseen == 31 and page.ended
    tail = page.entries
    while page.before is not None:
        cursor = page.before
        refreshed, _ = _record_page(db, "c", size, None, cursor)
        assert refreshed.before == cursor and refreshed.entries == tail
        page, unseen = _record_page(db, "c", size, cursor, None)
        assert unseen is None and page.ended
        assert page.before is None or page.before < cursor
        tail = page.entries + tail
    assert tail == expected


def test_arrivals_after_open_are_kept_and_older_pages_do_not_mark_them_seen(db):
    at = "2026-01-01T00:00:00+00:00"
    def reach():
        return db.execute("INSERT INTO reach_outs(conversation_id,ja,zh,segments,created_at)"
                          " VALUES('c','やあ','好','[]',?)", (at,)).lastrowid
    first = reach()
    page, unseen = _record_page(db, "c", 2, None, None)
    assert page.entries == read_record(db, "c") and page.before is None and unseen == first
    second = reach()
    _see_reach_outs(db, "c", unseen)
    assert db.execute("SELECT id FROM reach_outs WHERE seen=0").fetchall() == [(second,)]
    for i in range(7):
        db.execute("INSERT INTO messages(conversation_id,role,text,created_at) VALUES('c','user',?,?)", (str(i), at))
    page, _ = _record_page(db, "c", 2, None, None)
    newest = db.execute("INSERT INTO messages(conversation_id,role,text,created_at)"
                        " VALUES('c','user','new',?)", (at,)).lastrowid
    old, unseen = _record_page(db, "c", 2, page.before, None)
    assert unseen is None and old.entries
    refreshed, _ = _record_page(db, "c", 2, None, page.before)
    assert any(getattr(entry, "text", None) == "new" and entry.id == newest for entry in refreshed.entries)
    assert _record_page(db, "empty", 1, None, None)[0].entries == []


def test_targeted_lookup_uses_the_same_tie_break_and_limits_past_visibility(db):
    for who, char, id in (("u", "k", "past"), ("u", "k", "blank"), ("u", "k", "current"),
                          ("other", "k", "private"), ("u", "another", "different")):
        db.execute("INSERT INTO conversations(id,user_id,character_id,created_at) VALUES(?,?,?,'2026-01-01')",
                   (id, who, char))
    db.execute("INSERT INTO messages(conversation_id,role,text,created_at) VALUES('past','user','hi','2026-01-01')")
    assert [c.id for c in _conversations(db, "u", "k", first_only=True)] == ["current"]
    assert _past_conversation(db, "u", "k", "past")[0].id == "past"
    for id in ("current", "private", "different", "missing", "blank"):
        assert _past_conversation(db, "u", "k", id) is None
