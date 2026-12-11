"""自动来电与自主通话的设置：全局一份，每个角色一份。

存三张表：`call_settings`（时段、频率、两个开关）、`call_appointments`（约定好的来电）、
`call_attempts`（每次打过来的结果）。都在本地 SQLite 里，路径和别的表一致
（`EIDOLON_DATABASE_PATH`，默认 backend/data/eidolon.db）。

时段是 24 小时制，允许跨零点（结束早于开始算第二天），每条至少 30 分钟，条数不限。
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

from eidolon.config import database_path_from_env

GLOBAL = "global"
CHARACTER = "character"

DEFAULT_WINDOWS = (
    {"start": "12:00", "end": "13:00"},
    {"start": "18:00", "end": "19:00"},
    {"start": "21:00", "end": "23:00"},
)
"""每个角色出厂自带的三个时段；全局默认不开，所以她一个都不会打。"""

MIN_WINDOW_MINUTES = 30
"""一条时段至少要有半个小时，她在这半小时里自己挑时刻。"""

_SWITCHES = ("inherit", "on", "off")

INHERIT = -1
"""角色的频率与冷却存成这个值时跟随全局；全局的频率不会是它。"""

FREQUENCIES = (
    "per_day", "per_week", "min_gap_minutes", "decline_cooldown_minutes", "miss_cooldown_minutes",
)
_OLD_DEFAULTS = (1, 3, 240, 360, 1440)
"""以前角色没有「跟随全局」时存下的出厂频率：迁移时当作没动过。"""

_SCHEMA = """
CREATE TABLE IF NOT EXISTS call_settings (
    user_id TEXT NOT NULL,
    scope TEXT NOT NULL,
    character_id TEXT NOT NULL DEFAULT '',
    auto TEXT NOT NULL DEFAULT 'inherit',
    agent TEXT NOT NULL DEFAULT 'inherit',
    windows TEXT NOT NULL DEFAULT '[]',
    per_day INTEGER NOT NULL DEFAULT 1,
    per_week INTEGER NOT NULL DEFAULT 3,
    min_gap_minutes INTEGER NOT NULL DEFAULT 240,
    decline_cooldown_minutes INTEGER NOT NULL DEFAULT 360,
    miss_cooldown_minutes INTEGER NOT NULL DEFAULT 1440,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, scope, character_id)
);

CREATE TABLE IF NOT EXISTS call_appointments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS call_appointments_by_time ON call_appointments(user_id, at);

CREATE TABLE IF NOT EXISTS call_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    result TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS call_attempts_by_time ON call_attempts(user_id, at);
"""

_CLOCK = re.compile(r"^(\d{1,2}):(\d{2})$")


class BadWindow(ValueError):
    """时段写得不对：时间格式、长度不足、互相重叠。"""


@dataclass(frozen=True)
class Settings:
    scope: str = GLOBAL
    character_id: str = ""
    auto: str = "inherit"
    agent: str = "inherit"
    windows: tuple[dict, ...] = ()
    per_day: int = 1
    per_week: int = 3
    min_gap_minutes: int = 240
    decline_cooldown_minutes: int = 360
    miss_cooldown_minutes: int = 1440

    def shown(self) -> dict:
        return {
            "scope": self.scope,
            "character_id": self.character_id,
            "auto": self.auto,
            "agent": self.agent,
            "windows": [dict(w) for w in self.windows],
            "per_day": self.per_day,
            "per_week": self.per_week,
            "min_gap_minutes": self.min_gap_minutes,
            "decline_cooldown_minutes": self.decline_cooldown_minutes,
            "miss_cooldown_minutes": self.miss_cooldown_minutes,
        }


def database_file() -> Path:
    return database_path_from_env()


def connect(path: Path | None = None) -> sqlite3.Connection:
    target = path or database_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(target, timeout=30)
    db.row_factory = sqlite3.Row
    db.executescript(_SCHEMA)
    _migrate(db)
    return db


def _migrate(db: sqlite3.Connection) -> None:
    """一次性迁移：以前角色的频率没有「跟随全局」，存的都是出厂值；
    五项都还是出厂值的，当作没动过，改成跟随全局。"""
    db.execute("CREATE TABLE IF NOT EXISTS call_settings_meta (key TEXT PRIMARY KEY)")
    if db.execute("SELECT 1 FROM call_settings_meta WHERE key = 'frequency_inherit'").fetchone():
        return
    db.execute(
        "UPDATE call_settings SET per_day = ?, per_week = ?, min_gap_minutes = ?,"
        " decline_cooldown_minutes = ?, miss_cooldown_minutes = ?"
        " WHERE scope = ? AND per_day = ? AND per_week = ? AND min_gap_minutes = ?"
        " AND decline_cooldown_minutes = ? AND miss_cooldown_minutes = ?",
        (*([INHERIT] * len(FREQUENCIES)), CHARACTER, *_OLD_DEFAULTS),
    )
    db.execute("INSERT INTO call_settings_meta (key) VALUES ('frequency_inherit')")
    db.commit()


def _frequency(value, scope: str) -> int:
    """全局的频率不小于 0；角色的小于 0 一律算跟随全局。"""
    number = int(value)
    if scope == CHARACTER and number < 0:
        return INHERIT
    return max(number, 0)


def _inheriting(character_id: str) -> Settings:
    """没存过的角色：两个开关、时段、频率都跟随全局。"""
    return Settings(
        CHARACTER, character_id, "inherit", "inherit", (),
        **{name: INHERIT for name in FREQUENCIES},
    )


# ---------------------------------------------------------------- 时段

def parse_clock(value: str) -> int:
    """「21:35」→ 1295（分）。非法的时间自动归位到最近的合法值，不抛错：
    25:00 → 23:59，12:70 → 13:10。24:00 就是午夜，算 0（作结束时间即跨到零点）。"""
    matched = _CLOCK.match((value or "").strip())
    if not matched:
        return 0
    total = int(matched.group(1)) * 60 + int(matched.group(2))
    if total == 24 * 60:
        return 0
    return min(max(total, 0), 24 * 60 - 1)


def format_clock(minutes: int) -> str:
    minutes %= 24 * 60
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def window_minutes(window: dict) -> int:
    """一条时段的长度；结束早于开始算跨零点。"""
    start = parse_clock(str(window.get("start", "")))
    end = parse_clock(str(window.get("end", "")))
    span = (end - start) % (24 * 60)
    return span


def normalize_windows(windows) -> list[dict]:
    """整理成 {"start": "HH:MM", "end": "HH:MM"} 并校验：每条至少 30 分钟，不许重叠。"""
    cleaned: list[dict] = []
    for window in windows or []:
        if not isinstance(window, dict):
            continue
        start = format_clock(parse_clock(str(window.get("start", ""))))
        end = format_clock(parse_clock(str(window.get("end", ""))))
        cleaned.append({"start": start, "end": end})
    for window in cleaned:
        if window["start"] == window["end"]:
            raise BadWindow(f"{window['start']} 开始和结束一样，这条等于没设")
        span = window_minutes(window)
        if span < MIN_WINDOW_MINUTES:
            raise BadWindow(
                f"{window['start']}–{window['end']} 只有 {span} 分钟，至少要 {MIN_WINDOW_MINUTES} 分钟"
            )
    for i in range(len(cleaned)):
        for j in range(i + 1, len(cleaned)):
            if _overlap(cleaned[i], cleaned[j]):
                raise BadWindow(
                    f"{cleaned[i]['start']}–{cleaned[i]['end']} 和 "
                    f"{cleaned[j]['start']}–{cleaned[j]['end']} 重叠了"
                )
    return cleaned


def _spans(window: dict) -> list[tuple[int, int]]:
    """一条时段在一天内占的分钟区间；跨零点拆成两段。"""
    start = parse_clock(window["start"])
    end = parse_clock(window["end"])
    if end > start:
        return [(start, end)]
    return [(start, 24 * 60), (0, end)]


def _overlap(a: dict, b: dict) -> bool:
    for start_a, end_a in _spans(a):
        for start_b, end_b in _spans(b):
            if start_a < end_b and start_b < end_a:
                return True
    return False


def inside(window: dict, minute: int) -> bool:
    """一天里的第 `minute` 分钟在不在这个时段里。"""
    return any(start <= minute < end for start, end in _spans(window))


# ---------------------------------------------------------------- 读写设置

def _row_to_settings(row: sqlite3.Row) -> Settings:
    try:
        windows = json.loads(row["windows"] or "[]")
    except ValueError:
        windows = []
    scope = row["scope"]
    return Settings(
        scope=scope,
        character_id=row["character_id"],
        auto=row["auto"] if row["auto"] in _SWITCHES else "inherit",
        agent=row["agent"] if row["agent"] in _SWITCHES else "inherit",
        windows=tuple(w for w in windows if isinstance(w, dict)),
        **{name: _frequency(row[name], scope) for name in FREQUENCIES},
    )


def load(db: sqlite3.Connection, user_id: str) -> tuple[Settings, dict[str, Settings]]:
    """全局一份、每个角色一份。没有的角色按「三个默认时段 + 跟随全局」算出来。"""
    rows = db.execute(
        "SELECT * FROM call_settings WHERE user_id = ?", (user_id,)
    ).fetchall()
    by_scope = {(row["scope"], row["character_id"]): _row_to_settings(row) for row in rows}
    global_settings = by_scope.get(
        (GLOBAL, ""),
        Settings(GLOBAL, "", auto="off", agent="off", windows=tuple(DEFAULT_WINDOWS)),
    )
    characters: dict[str, Settings] = {}
    for (scope, character_id), s in by_scope.items():
        if scope == CHARACTER:
            characters[character_id] = s
    return global_settings, characters


def settings_for(
    db: sqlite3.Connection, user_id: str, character_id: str
) -> tuple[Settings, Settings]:
    """(`全局`, `这个角色`)；角色没存过就样样跟随全局。"""
    global_settings, characters = load(db, user_id)
    character = characters.get(character_id) or _inheriting(character_id)
    return global_settings, character


def effective(global_settings: Settings, character: Settings) -> dict:
    """两个开关解析成 on/off，时段和频率跟随或自定义。

    她的时段留空跟随全局；全局也没有时段时她不会自动打来（出厂三个时段只在全局从没
    存过时由 `load` 给出）。频率存成 `INHERIT` 的跟随全局，0 就是 0。"""
    def switch(name: str) -> str:
        value = getattr(character, name)
        return value if value != "inherit" else getattr(global_settings, name)

    def frequency(name: str) -> int:
        value = getattr(character, name)
        return value if value >= 0 else getattr(global_settings, name)

    windows = character.windows or global_settings.windows
    return {
        "auto": switch("auto") == "on",
        "agent": switch("agent") == "on",
        "windows": [dict(w) for w in windows],
        **{name: frequency(name) for name in FREQUENCIES},
    }


def save(db: sqlite3.Connection, user_id: str, scope: str, character_id: str, values: dict) -> Settings:
    """写一份设置（全局或某个角色），校验时段后落库。"""
    if scope not in (GLOBAL, CHARACTER):
        raise ValueError(f"scope 只能是 global 或 character，不是 {scope!r}")
    # 从存着的那份改起：只传了几项时，别的项保持原样，不回到出厂值。
    global_settings, characters = load(db, user_id)
    if scope == CHARACTER:
        current = characters.get(character_id) or _inheriting(character_id)
    else:
        current = global_settings
    auto = values.get("auto", current.auto)
    agent = values.get("agent", current.agent)
    if auto not in _SWITCHES:
        raise ValueError(f"auto 只能是 inherit/on/off，不是 {auto!r}")
    if agent not in _SWITCHES:
        raise ValueError(f"agent 只能是 inherit/on/off，不是 {agent!r}")
    windows = values.get("windows", None)
    cleaned = normalize_windows(windows) if windows is not None else [dict(w) for w in current.windows]
    updated = replace(
        current,
        auto=auto,
        agent=agent,
        windows=tuple(cleaned),
        **{
            name: _frequency(values.get(name, getattr(current, name)), scope)
            for name in FREQUENCIES
        },
    )
    db.execute(
        "INSERT INTO call_settings (user_id, scope, character_id, auto, agent, windows,"
        " per_day, per_week, min_gap_minutes, decline_cooldown_minutes, miss_cooldown_minutes,"
        " updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
        " ON CONFLICT(user_id, scope, character_id) DO UPDATE SET"
        " auto=excluded.auto, agent=excluded.agent, windows=excluded.windows,"
        " per_day=excluded.per_day, per_week=excluded.per_week,"
        " min_gap_minutes=excluded.min_gap_minutes,"
        " decline_cooldown_minutes=excluded.decline_cooldown_minutes,"
        " miss_cooldown_minutes=excluded.miss_cooldown_minutes, updated_at=excluded.updated_at",
        (
            user_id, scope, updated.character_id, updated.auto, updated.agent,
            json.dumps([dict(w) for w in updated.windows], ensure_ascii=False),
            updated.per_day, updated.per_week, updated.min_gap_minutes,
            updated.decline_cooldown_minutes, updated.miss_cooldown_minutes,
            datetime.now(UTC).isoformat(),
        ),
    )
    db.commit()
    return updated


# ---------------------------------------------------------------- 约定

def add_appointment(db: sqlite3.Connection, user_id: str, character_id: str, at: datetime) -> int:
    cursor = db.execute(
        "INSERT INTO call_appointments (user_id, character_id, at, status, created_at)"
        " VALUES (?,?,?, 'pending', ?)",
        (user_id, character_id, at.astimezone(UTC).isoformat(), datetime.now(UTC).isoformat()),
    )
    db.commit()
    return int(cursor.lastrowid or 0)


def pending_appointments(db: sqlite3.Connection, user_id: str) -> list[sqlite3.Row]:
    return db.execute(
        "SELECT * FROM call_appointments WHERE user_id=? AND status='pending' ORDER BY at",
        (user_id,),
    ).fetchall()


def close_appointment(db: sqlite3.Connection, appointment_id: int, status: str) -> None:
    db.execute("UPDATE call_appointments SET status=? WHERE id=?", (status, appointment_id))
    db.commit()


# ---------------------------------------------------------------- 记录

def record_attempt(
    db: sqlite3.Connection, user_id: str, character_id: str, kind: str, result: str,
    at: datetime | None = None,
) -> None:
    db.execute(
        "INSERT INTO call_attempts (user_id, character_id, at, kind, result) VALUES (?,?,?,?,?)",
        (
            user_id, character_id, (at or datetime.now(UTC)).astimezone(UTC).isoformat(),
            kind, result,
        ),
    )
    db.commit()


def attempts_since(db: sqlite3.Connection, user_id: str, since: datetime) -> list[sqlite3.Row]:
    return db.execute(
        "SELECT * FROM call_attempts WHERE user_id=? AND at>=? ORDER BY at",
        (user_id, since.astimezone(UTC).isoformat()),
    ).fetchall()
