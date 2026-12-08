"""Compare model-history reads across revisions using the installed eidolon on PYTHONPATH."""
import argparse
import hashlib
import json
import sqlite3
import statistics
import time
from datetime import UTC, datetime, timedelta

from eidolon import store
from eidolon.engine import chat_history


def measure(n, events, samples):
    db = sqlite3.connect(":memory:")
    store._open(db)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    for i in range(n):
        stamp = (start + timedelta(minutes=i)).isoformat()
        db.execute("INSERT INTO messages(conversation_id,role,text,created_at) VALUES('c','user',?,?)",
                   (f"今天练习了第 {i} 段。", stamp))
        segments = json.dumps([{"ja": f"{i} 回目だね。", "zh": f"已经是第 {i} 次啦。"}], ensure_ascii=False)
        db.execute("INSERT INTO messages(conversation_id,role,ja,zh,segments,created_at)"
                   " VALUES('c','character','返事','回复',?,?)", (segments, stamp))
        if events and i % 101 == 0:
            db.execute("INSERT INTO conversation_events(conversation_id,kind,created_at) VALUES('c','hung_up',?)",
                       (stamp,))
    db.commit()
    def read():
        if hasattr(store, "read_prompt_record"):
            entries, total = store.read_prompt_record(db, "c", 20)
        else:
            entries = store.read_record(db, "c")
            total = sum(isinstance(e, store.Message) and e.role == "user" for e in entries)
        return chat_history([e for e in entries if isinstance(e, store.Message)], 20), total

    history, total = read()
    assert total == n
    digest = hashlib.sha256(repr(history).encode()).hexdigest()
    times = []
    for _ in range(samples):
        then = time.perf_counter_ns()
        read()
        times.append((time.perf_counter_ns() - then) / 1e6)
    db.close()
    return dict(turns=n, events=events, median_ms=statistics.median(times), samples=times, digest=digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=15)
    args = parser.parse_args()
    print(json.dumps([measure(n, e, args.samples) for n in (20, 1000, 10000) for e in (False, True)]))
