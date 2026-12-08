"""The installed outfits a character can wear, and each user's current wear period."""

import asyncio
import hashlib
import io
import json
import re
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC
from functools import lru_cache, partial
from pathlib import Path
from weakref import WeakValueDictionary

from PIL import Image, UnidentifiedImageError

from eidolon.characters import Character
from eidolon.clock import Clock, utc_now
from eidolon.data_access import Database
from eidolon.scene import ActivityWindow
from eidolon.stand_outfits import (
    OUTFIT_FILES, SourceLayoutError, list_path, outfit_directory, read_manifest, source_directory,
)

SCENES = {
    "stage": ("舞台、正式演出或演出彩排", ()),
    "home": ("居家休息、准备睡觉", ("パジャマ", "ルームウェア", "部屋着", "pajama")),
    "sport": ("运动、健身、舞蹈练习", ("ジャージ", "スポーツウェア", "体操服", "sportswear")),
    "school": ("在学校上课", ("制服", "セーラー服", "スクールユニフォーム", "school uniform")),
    "cold": ("寒冷、冬天的室外", ("コート", "マフラー", "冬服", "winter coat")),
    "beach": ("海边游泳、泳池", ("水着", "mizugi", "スイムウェア", "swimsuit")),
    "casual": ("普通日常和其他场合", ()),
}
WARDROBE_RULE = (
    "每次回复的最前面先输出 <wear>场景代码</wear>，再按原格式输出照片或台词。"
    "根据你此刻的实际活动、时间和地点选择一个代码，谈到过去或未来的活动不算。"
    + "；".join(f"{key}={value[0]}" for key, value in SCENES.items())
    + "。应用会从已安装立绘中换上最合适的一套。人物照片沿用穿着的立绘，"
      "不要在照片标签的其他栏另写衣服。"
)
_ID = re.compile(r"(?:stand|stand_costume)/[0-9]{10}")

# A model that only follows the older photo format still explicitly describes the present place.
_PLACES = {
    "stage": ("stage", "concert", "backstage"), "sport": ("gym", "fitness", "training room"),
    "home": ("bedroom", "home", "living room"), "school": ("classroom", "school"),
    "cold": ("snow", "snowy", "blizzard"), "beach": ("beach", "swimming pool", "poolside"),
}


def photo_scene(places: tuple[str, ...]) -> str | None:
    location = " ".join(places)
    return next((scene for scene, words in _PLACES.items()
                 if any(re.search(r"\b" + word + r"\b", location) for word in words)), None)


def current_activity_scene(context: str) -> str | None:
    """Resolve a concrete present activity in her own context, excluding reported plans."""
    activities = re.findall(r"(?:正在|此刻(?:在)?|现在在|已经回到|刚回到)([^。！？\n]+)", context)
    cues = {"stage": ("演唱会", "舞台", "侧台", "演出后台", "正式演出", "安可"), "sport": ("健身", "运动场", "体育馆", "舞蹈练习"),
            "home": ("卧室", "家里", "家中", "准备睡觉"), "school": ("教室", "学校上课"),
            "cold": ("下雪", "雪地", "寒风"), "beach": ("泳池", "海边", "沙滩", "游泳")}
    for activity in reversed(activities):
        present = re.split(r"昨晚|昨天|先前|上次|过去|明天|等会|打算|计划|准备去|想起|回忆|回看|观看|收看|看直播|"
                           r"看(?:演唱会|舞台|健身)|聊(?:起|到)|谈(?:起|到)|假如|如果", activity, maxsplit=1)[0]
        if re.search(r"^(?:并不|并非|不是|不在|没有)", present.strip()):
            continue
        matches = [(present.index(word), scene) for scene, words in cues.items()
                   for word in words if word in present]
        if matches:
            return min(matches)[1]
    return None


class WearPrefix:
    """Consume the optional scene header even when the model streams it one token at a time."""

    def __init__(self):
        self.pending = ""
        self.done = False

    def feed(self, text: str) -> tuple[str | None, str]:
        if self.done:
            return None, text
        self.pending += text
        data = self.pending.lstrip()
        lower = data.lower()
        if "<wear>".startswith(lower) or (lower.startswith("<wear>") and "</wear>" not in lower and len(data) < 64):
            return None, ""
        self.done = True
        if lower.startswith("<wear>") and (end := lower.find("</wear>")) >= 0:
            scene = lower[6:end].strip()
            return scene if scene in SCENES else None, data[end+7:]
        return None, self.pending


@dataclass(frozen=True)
class Look:
    id: str
    scenes: tuple[str, ...]
    photo_tags: tuple[str, ...]


def clothing_tags(name: str, scenes: tuple[str, ...]) -> tuple[str, ...]:
    """Describe the installed look only. The source PNG supplies unnamed designs and colors."""
    if "パジャマ・デ・ワンワン" in name:
        return ("dog-themed hooded onesie", "hood up", "animal hood with floppy dog ears", "pajamas")
    if "ジャージ" in name:
        return ("tracksuit", "zip-up track jacket", "track pants")
    named = {"sport": "sportswear", "home": "pajamas", "school": "school uniform",
             "cold": "winter clothing", "beach": "swimwear", "stage": "stage costume"}
    return tuple(named[s] for s in scenes if s in named)


@dataclass(frozen=True)
class Worn:
    user: str
    character: str
    id: str | None
    revision: int
    scene: str
    manual: bool
    has_reference: bool
    asset_key: str = ""
    scheduled: str = ""
    window: ActivityWindow = field(default_factory=ActivityWindow, compare=False)
    read_activity: Callable[[sqlite3.Connection], ActivityWindow] | None = field(default=None, compare=False, repr=False)
    clock: Clock = field(default=utc_now, compare=False, repr=False)

    def during(self, other: "Worn") -> "Worn":
        return replace(self, window=other.window, read_activity=other.read_activity, clock=other.clock)

    def public(self) -> dict:
        return {"id": self.id, "revision": self.revision, "has_reference": bool(self.has_reference),
                "initial": not self.scene and not self.manual, "asset_key": self.asset_key}

    def in_window(self, db: sqlite3.Connection, scheduled: str) -> bool:
        if self.window.next_change and self.clock().astimezone(UTC) >= self.window.next_change.astimezone(UTC):
            return False
        if self.read_activity:
            active = self.read_activity(db).current
            return scheduled == (active.job_id if active and active.scene else "")
        return True

    def current_in(self, db: sqlite3.Connection) -> bool:
        if not self.in_window(db, self.scheduled):
            return False
        row = db.execute("SELECT outfit, revision FROM worn_outfits WHERE user_id=? AND character_id=?",
                         (self.user, self.character)).fetchone()
        return bool(row and row[0] == self.id and row[1] == self.revision)


@lru_cache(maxsize=256)
def _content_key(folder: Path, stamps: tuple) -> str:
    """Hash the three installed assets once per file version, including after a restart."""
    digest = hashlib.sha256(b"stand-reference-v1")
    for name, stamp in zip(OUTFIT_FILES, stamps):
        digest.update(stamp[0].to_bytes(8, "big"))
        with (folder / name).open("rb") as item:
            for block in iter(lambda: item.read(262144), b""):
                digest.update(block)
    return digest.hexdigest()


def _prepare(db: sqlite3.Connection) -> None:
    db.execute("CREATE TABLE IF NOT EXISTS worn_outfits (user_id TEXT NOT NULL REFERENCES users(id),"
               "character_id TEXT NOT NULL, outfit TEXT, revision INTEGER NOT NULL, scene TEXT NOT NULL,"
               "manual INTEGER NOT NULL, reference BLOB, asset_key TEXT NOT NULL DEFAULT '',"
               "PRIMARY KEY(user_id,character_id))")
    if "asset_key" not in {row[1] for row in db.execute("PRAGMA table_info(worn_outfits)")}:
        db.execute("ALTER TABLE worn_outfits ADD COLUMN asset_key TEXT NOT NULL DEFAULT ''")
        # Older references have no provenance. Keep the selection and re-render on first use.
        db.execute("UPDATE worn_outfits SET reference=NULL")
    if "scheduled" not in {row[1] for row in db.execute("PRAGMA table_info(worn_outfits)")}:
        db.execute("ALTER TABLE worn_outfits ADD COLUMN scheduled TEXT NOT NULL DEFAULT ''")
    db.execute("CREATE TABLE IF NOT EXISTS outfit_references (user_id TEXT NOT NULL REFERENCES users(id),"
               "character_id TEXT NOT NULL, outfit TEXT NOT NULL, asset_key TEXT NOT NULL, png BLOB NOT NULL,"
               "used INTEGER NOT NULL, PRIMARY KEY(user_id,character_id,outfit))")


class Wardrobe:
    def __init__(self, db: Database, root: Path, activity=None, clock: Clock = utc_now):
        self.db = db
        self.root = root
        self._activity = activity
        self._clock = clock
        self._catalogs: dict[int, tuple[int, float, tuple[Look, ...]]] = {}
        self._waiters: WeakValueDictionary[tuple[str, str], asyncio.Event] = WeakValueDictionary()
        db.prepare(_prepare)

    def _asset_key(self, outfit: str | None) -> str:
        if not outfit:
            return ""
        folder = outfit_directory(source_directory(self.root), outfit)
        try:
            stamps = tuple((s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_ino)
                           for s in ((folder / name).stat() for name in OUTFIT_FILES))
            return _content_key(folder, stamps)
        except OSError:
            return ""

    def _catalog(self, character: Character) -> tuple[Look, ...]:
        if character.idol_id is None:
            return ()
        path = self.root / list_path(character.idol_id)
        try:
            modified = path.stat().st_mtime_ns
            cached = self._catalogs.get(character.idol_id)
            if cached and cached[0] == modified and cached[1] > time.monotonic():
                return cached[2]
            cards = json.loads(path.read_text(encoding="utf-8"))["cards"]
        except (OSError, ValueError, KeyError, TypeError):
            return ()
        if not isinstance(cards, list):
            return ()
        source = source_directory(self.root)
        legacy = {}
        if any(isinstance(c, dict) and c.get("type") == "?" for c in cards):
            try:
                legacy = {str(entry.get("enzaId")): f"{entry.get('dressName', '')} {entry.get('dressType', '')}"
                          for entry in (read_manifest(source) or []) if str(entry.get("idolId")) == str(character.idol_id)}
            except (OSError, SourceLayoutError):
                pass
        looks = []
        for card in cards:
            if not isinstance(card, dict):
                continue
            name = f"{card.get('name', '')} {card.get('type', '')} {legacy.get(card.get('id'), '')}".lower()
            for kind in ("everyday", "stage"):
                item = card.get(kind)
                outfit = item.get("id") if isinstance(item, dict) else None
                if not isinstance(outfit, str) or not _ID.fullmatch(outfit):
                    continue
                folder = outfit_directory(source, outfit)
                if not all((folder / filename).is_file() for filename in OUTFIT_FILES):
                    continue
                applicable = tuple(key for key, (_, words) in SCENES.items()
                                   if any(w in name for w in words)
                                   and not (key == "school" and any(w in name for w in ("喫茶", "カフェ", "メイド"))))
                scenes = ("stage", *applicable) if kind == "stage" else applicable or ("casual",)
                looks.append(Look(outfit, scenes, clothing_tags(name, scenes)))
        result = tuple(looks)
        self._catalogs[character.idol_id] = modified, time.monotonic() + 15, result
        return result

    async def photo_tags(self, state: Worn, character: Character) -> tuple[str, ...]:
        looks = await asyncio.to_thread(self._catalog, character)
        return next((look.photo_tags for look in looks if look.id == state.id), ())

    def _changes(self, user: str, character: str) -> asyncio.Event:
        key = (user, character)
        waiting = self._waiters.get(key)
        if waiting is None:
            waiting = asyncio.Event()
            self._waiters[key] = waiting
        return waiting

    def _notify(self, user: str, character: str) -> None:
        waiting = self._waiters.pop((user, character), None)
        if waiting is not None:
            waiting.set()

    @staticmethod
    def _read(db: sqlite3.Connection, user: str, character: str) -> Worn | None:
        row = db.execute("SELECT w.outfit,w.revision,w.scene,w.manual,r.outfit IS NOT NULL,w.asset_key,w.scheduled"
                         " FROM worn_outfits w LEFT JOIN outfit_references r"
                         " USING(user_id,character_id,outfit,asset_key) WHERE w.user_id=? AND w.character_id=?",
                         (user, character)).fetchone()
        return Worn(user, character, *row) if row else None

    async def state(self, user: str, character: Character, zone: str | None = None) -> Worn:
        state = await self._installed(user, character)
        if self._activity is None or not state.id:
            return state
        reader = partial(self._activity, user_id=user, character_id=character.id, device_timezone=zone)
        for attempt in range(2):
            window = await self.db.read(reader)
            state = replace(state, window=window, read_activity=reader, clock=self._clock)
            active = window.current
            scheduled = active.job_id if active and active.scene else ""
            if state.scheduled == scheduled:
                return state
            scene = active.scene if active and active.scene else "casual"
            changed = await self.for_scene(state, character, scene, scheduled=scheduled)
            if changed.scheduled == scheduled or attempt == 1:
                return changed
            # The time slot, installed assets, or manual selection changed during I/O.
            state = await self._installed(user, character)
            if not state.id:
                return state
        return state

    async def _installed(self, user: str, character: Character) -> Worn:
        looks = await asyncio.to_thread(self._catalog, character)
        ids = [look.id for look in looks]
        fallback = character.default_outfit if character.default_outfit in ids else next(iter(ids), None)
        state = await self.db.read(self._read, user, character.id)
        target = state.id if state and state.id in ids else fallback
        asset = await asyncio.to_thread(self._asset_key, target)
        if target and not asset:
            # Recheck an installation removed between catalog refreshes.
            self._catalogs.pop(character.idol_id, None)
            looks = await asyncio.to_thread(self._catalog, character)
            target = next((look.id for look in looks if look.id == character.default_outfit),
                          looks[0].id if looks else None)
            asset = await asyncio.to_thread(self._asset_key, target)
        if state and state.id == target and state.asset_key == asset:
            return state

        def reconcile(db):
            current = self._read(db, user, character.id)
            if current is None:
                db.execute("INSERT INTO worn_outfits(user_id,character_id,outfit,revision,scene,manual,asset_key)"
                           " VALUES(?,?,?,1,'',0,?)", (user, character.id, target, asset))
            elif state and current.revision == state.revision:
                db.execute("UPDATE worn_outfits SET scene=CASE WHEN outfit IS ? THEN scene ELSE '' END,"
                           "manual=CASE WHEN outfit IS ? THEN manual ELSE 0 END,outfit=?,asset_key=?,revision=revision+1"
                           " WHERE user_id=? AND character_id=?", (target, target, target, asset, user, character.id))
            return self._read(db, user, character.id)
        state = await self.db.write(reconcile)
        self._notify(user, character.id)
        return state

    async def wear(self, current: Worn, outfit: str, scene: str, manual: bool, *, keep_snapshot=False,
                   scheduled: str | None = None) -> Worn:
        asset = await asyncio.to_thread(self._asset_key, outfit)
        if not asset:
            return current
        def change(db):
            expected = current.scheduled if scheduled is None else scheduled
            if not current.in_window(db, expected):
                return current
            changed = db.execute("UPDATE worn_outfits SET outfit=?,scene=?,manual=?,asset_key=?,scheduled=?,"
                       "revision=revision+(outfit IS NOT ? OR asset_key!=?)"
                       " WHERE user_id=? AND character_id=? AND revision=? AND scene=? AND manual=? AND scheduled=?",
                       (outfit, scene, manual, asset, expected,
                        outfit, asset, current.user, current.character, current.revision, current.scene,
                        current.manual, current.scheduled))
            if keep_snapshot and not changed.rowcount:
                return current
            if changed.rowcount:
                db.execute("UPDATE outfit_references SET used=? WHERE user_id=? AND character_id=? AND outfit=?",
                           (time.time_ns(), current.user, current.character, outfit))
            return self._read(db, current.user, current.character)
        updated = await self.db.write(change)
        self._notify(current.user, current.character)
        return updated.during(current)

    async def manual(self, user: str, character: Character, outfit: str, revision: int, importing: bool,
                     zone: str | None = None) -> Worn:
        current = await self.state(user, character, zone)
        if current.revision != revision or importing and not current.public()["initial"]:
            return current
        if outfit not in {look.id for look in await asyncio.to_thread(self._catalog, character)}:
            raise ValueError("该角色没有安装这套立绘")
        return await self.wear(current, outfit, current.scene, True)

    async def for_scene(self, start: Worn, character: Character, scene: str, *, scheduled: str | None = None) -> Worn:
        if not start.id or scene not in SCENES or (scheduled is None and start.scheduled):
            return start
        if scene == start.scene:
            if scheduled is None or scheduled == start.scheduled:
                return start
            return await self.wear(start, start.id, scene, start.manual, scheduled=scheduled)
        looks = await asyncio.to_thread(self._catalog, character)
        matches = [look.id for look in looks if scene in look.scenes]
        if not matches:
            matches = [look.id for look in looks if "casual" in look.scenes]
        if not matches:
            matches = [look.id for look in looks if look.id.startswith("stand/")]
        if start.manual and not start.scene:
            return await self.wear(start, start.id, scene, True, keep_snapshot=scheduled is None, scheduled=scheduled)
        preferred = (start.id, character.default_outfit)
        outfit = next((i for i in preferred if i in matches), None) or next(iter(matches), start.id)
        return await self.wear(start, outfit, scene, False, keep_snapshot=scheduled is None, scheduled=scheduled)

    async def _wait(self, wake: asyncio.Event, state: Worn) -> None:
        limit = 15.0
        if boundary := state.window.next_change:
            remaining = (boundary.astimezone(UTC) - self._clock().astimezone(UTC)).total_seconds()
            if remaining > 0:
                limit = min(limit, remaining)
        try:
            await asyncio.wait_for(wake.wait(), limit)
        except TimeoutError:
            pass

    async def poll(self, user: str, character: Character, after: int | None, zone: str | None = None) -> Worn:
        try:
            async with asyncio.timeout(15):
                while True:
                    wake = self._changes(user, character.id)
                    state = await self.state(user, character, zone)
                    if after != state.revision:
                        return state
                    await self._wait(wake, state)
        except TimeoutError:
            return await self.state(user, character, zone)

    async def save_reference(self, state: Worn, raw: bytes) -> bool:
        png = await asyncio.to_thread(normalize_reference, raw)
        def save(db):
            if not state.asset_key or not state.current_in(db):
                return False
            db.execute("INSERT INTO outfit_references VALUES(?,?,?,?,?,?) ON CONFLICT(user_id,character_id,outfit)"
                       " DO UPDATE SET asset_key=excluded.asset_key, png=excluded.png, used=excluded.used"
                       " WHERE outfit_references.asset_key!=excluded.asset_key",
                       (state.user, state.character, state.id, state.asset_key, png, time.time_ns()))
            # Bound the cache per character. Her current portrait is always the most recently used.
            db.execute("DELETE FROM outfit_references WHERE rowid IN (SELECT rowid FROM outfit_references"
                       " WHERE user_id=? AND character_id=? ORDER BY used DESC, rowid DESC LIMIT -1 OFFSET 8)",
                       (state.user, state.character))
            return True
        saved = await self.db.write(save)
        if saved:
            self._notify(state.user, state.character)
        return saved

    async def reference(self, state: Worn) -> bytes | None:
        def read(db):
            row = db.execute("SELECT r.png FROM worn_outfits w LEFT JOIN outfit_references r"
                             " USING(user_id,character_id,outfit,asset_key) WHERE w.user_id=? AND w.character_id=?"
                             " AND w.outfit=? AND w.revision=?", (state.user, state.character, state.id, state.revision)).fetchone()
            return row
        async with asyncio.timeout(18):
            while True:
                wake = self._changes(state.user, state.character)
                row = await self.db.read(read)
                if row is None:
                    return None
                if row[0]:
                    return row[0]
                await wake.wait()

    async def wait_changed(self, state: Worn) -> None:
        while True:
            wake = self._changes(state.user, state.character)
            if not await self.db.read(state.current_in):
                return
            await self._wait(wake, state)


def normalize_reference(raw: bytes) -> bytes:
    try:
        with Image.open(io.BytesIO(raw), formats=["PNG"]) as img:
            if not (64 <= img.width <= 1024 and 64 <= img.height <= 1536):
                raise ValueError("立绘参考图尺寸无效")
            rgba = img.convert("RGBA")
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("无法读取立绘参考图") from exc
    if not rgba.getbbox():
        raise ValueError("立绘参考图为空白")
    base = Image.new("RGB", (832, 1216), (238, 238, 238))
    # Fit the full-length stand to the generation canvas, preserving its proportions.
    ratio = min(base.width / rgba.width, base.height / rgba.height)
    rgba = rgba.resize((round(rgba.width * ratio), round(rgba.height * ratio)), Image.Resampling.LANCZOS)
    base.paste(rgba, ((base.width - rgba.width) // 2, (base.height - rgba.height) // 2), rgba)
    out = io.BytesIO()
    # References are used immediately. On full-length stands level 2 keeps the
    # exact pixels and a similar file size while spending less time encoding.
    base.save(out, "PNG", compress_level=2)
    return out.getvalue()
