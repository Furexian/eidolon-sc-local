import sqlite3
from datetime import UTC, datetime, timedelta, timezone

import pytest

from eidolon.engine import _answering, _since_last_turn, chat_history, latest_turns, narrations
from eidolon.store import Message, _open, read_prompt_record, read_record


@pytest.mark.parametrize("limit", [None, 1, 2, 3, 8, 20, 51])
def test_model_history_matches_complete_transcript(limit):
    db = sqlite3.connect(":memory:")
    _open(db)
    start = datetime(2025, 1, 1, tzinfo=UTC)
    for i in range(45):
        # Include a clock correction, mixed UTC offsets, identical timestamps, and
        # events on both sides of SQLite's sub-millisecond rounding boundary.
        moment = start + timedelta(seconds=i if i != 27 else 200, microseconds=999990)
        stamp = moment.astimezone(timezone(timedelta(hours=9 if i % 3 else -5))).isoformat()
        db.execute("INSERT INTO messages(conversation_id,role,text,created_at) VALUES('c','user',?,?)",
                   (str(i), stamp))
        db.execute("INSERT INTO messages(conversation_id,role,ja,zh,created_at) VALUES('c','character',?,?,?)",
                   (str(i), str(i), stamp))
        for offset in (-1, 0, 1):
            at = (moment + timedelta(microseconds=offset)).isoformat()
            db.execute("INSERT INTO conversation_events(conversation_id,kind,created_at) VALUES('c','hung_up',?)", (at,))
        if i % 5 == 0:
            db.execute("INSERT INTO reach_outs(conversation_id,ja,zh,segments,created_at)"
                       " VALUES('c','元気？','好吗？','[]',?)", (stamp,))
    full = read_record(db, "c")
    window, total = read_prompt_record(db, "c", limit)
    def inputs(entries):
        messages = [entry for entry in entries if isinstance(entry, Message)]
        chat = chat_history(messages, limit)
        told = narrations(entries, {}, "UTC", None)
        return (chat, [told.get(m.id) for m in chat], told.get(None), latest_turns(messages, limit),
                _answering(entries), _since_last_turn(entries, {}, "UTC", None))
    assert total == 45 and inputs(window) == inputs(full)
    assert len(read_record(db, "c")) == len(full)
    db.close()
