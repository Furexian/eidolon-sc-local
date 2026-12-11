"""自动来电的调度：每分钟看一眼，该不该让某位角色打过来。

规则都在 `call_settings` 里：两个开关、时段、频率、冷却、约定。这里只负责按规则挑时刻、
把「她要打来了」放进一个待接队列，等前端来取；真正接通常话由前端发起（和用户自己按下
通话键是同一条路径）。

约定优先于一切：到点就打，不看时段；但总开关关着就不打。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from eidolon import call_settings as cs

log = logging.getLogger(__name__)

TICK_SECONDS = 60
"""多久看一次。"""

INVITE_TTL = timedelta(minutes=2)
"""一通来电在待接队列里最多等多久：前端五秒取一次、响三十秒，过了这么久还没回填，
多半是没有窗口在取（软件最小化到托盘以外、前端没起来），记成没接，别把后面的来电都堵住。"""

DEFAULT_TIMEZONE = "Asia/Shanghai"

# 自动来电在这一段里的哪一分钟：由角色、时段和当天算出一个固定值（见 `_chosen_now`），
# 同一天同一段只会挑同一个时刻，不掷骰子，所以这个时段里她一定会打来一次。


@dataclass(frozen=True)
class Invite:
    character_id: str
    kind: str
    """auto：自动来电；appointment：约定；agent：她自己想打（自主通话）。"""
    at: str
    appointment_id: int | None = None

    def shown(self) -> dict:
        return {
            "character_id": self.character_id,
            "kind": self.kind,
            "at": self.at,
            "appointment_id": self.appointment_id,
        }


def window_of(windows: list[dict], minute: int) -> dict | None:
    for window in windows:
        if cs.inside(window, minute):
            return window
    return None


def within_limits(
    now: datetime,
    attempts: list,
    effective: dict,
    *,
    min_gap: timedelta | None = None,
    timezone: str = "UTC",
) -> bool:
    """频率与冷却：每天几次、每周几次、两次之间隔多久、拒接和未接的冷却。
    「每天」按制作人所在时区（`timezone`）的日期算。"""
    zone = ZoneInfo(timezone)
    today = now.astimezone(zone).date()
    week_ago = now - timedelta(days=7)
    recent = [row for row in attempts if _at(row) >= week_ago]
    today_rows = [row for row in recent if _at(row).astimezone(zone).date() == today]
    if len(today_rows) >= effective["per_day"]:
        return False
    if len(recent) >= effective["per_week"]:
        return False
    if min_gap is None:
        gap = timedelta(minutes=effective["min_gap_minutes"])
    else:
        gap = min_gap
    if recent and now - max(_at(row) for row in recent) < gap:
        return False
    last = recent[-1] if recent else None
    if last is not None:
        result = last["result"]
        if result == "declined":
            until = _at(last) + timedelta(minutes=effective["decline_cooldown_minutes"])
            if now < until:
                return False
        if result == "missed":
            until = _at(last) + timedelta(minutes=effective["miss_cooldown_minutes"])
            if now < until:
                return False
    return True


def _at(row) -> datetime:
    value = row["at"] if not isinstance(row, dict) else row["at"]
    return datetime.fromisoformat(value).astimezone(UTC)


class CallScheduler:
    """待接队列 + 每分钟的判断。一个后端只有一份，`assembly.Backend` 起停它。"""

    def __init__(
        self,
        db_path,
        characters,
        clock,
        user_id: str | None,
        timezone: str | None = None,
        rng: random.Random | None = None,
    ) -> None:
        """`timezone` 为 None 时每次按制作人档案里的时区算（没填就是上海）。"""
        self._db_path = db_path
        self._characters = characters
        self._clock = clock
        self._user_id = user_id
        self._timezone = timezone
        self._rng = rng or random.Random()
        self._invites: dict[str, Invite] = {}
        self._task: asyncio.Task | None = None

    # ------------------------------------------------------------ 起停

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self.keep_calling())

    async def aclose(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    async def keep_calling(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001 - 调度出错不该拖垮后端
                log.warning("call scheduler tick failed", exc_info=True)
            await asyncio.sleep(TICK_SECONDS)

    # ------------------------------------------------------------ 队列

    def pending(self) -> list[Invite]:
        self._expire()
        return list(self._invites.values())

    def _expire(self) -> None:
        """待接太久、没人回填的来电记成没接，约定的记成没守约。"""
        now = self._clock().astimezone(UTC)

        def waited(invite: Invite) -> timedelta:
            try:
                return now - datetime.fromisoformat(invite.at).astimezone(UTC)
            except ValueError:
                return timedelta(0)

        stale = [invite for invite in self._invites.values() if waited(invite) > INVITE_TTL]
        if not stale:
            return
        user = self._user_id or self._first_user()
        for invite in stale:
            self._invites.pop(invite.character_id, None)
            log.info("没人接起 %s 的来电（%s），记成没接", invite.character_id, invite.kind)
            if not user:
                continue
            try:
                db = cs.connect(self._db_path)
            except Exception:  # noqa: BLE001
                continue
            try:
                cs.record_attempt(db, user, invite.character_id, invite.kind, "missed", now)
                if invite.appointment_id is not None:
                    cs.close_appointment(db, invite.appointment_id, "missed")
            finally:
                db.close()

    def agent_allowed(self, character_id: str, user_id: str | None = None) -> bool:
        """她现在能不能自己打电话（自主通话开关解析后的结果）。"""
        user = user_id or self._user_id or self._first_user()
        if not user:
            return False
        db = cs.connect(self._db_path)
        try:
            global_settings, character = cs.settings_for(db, user, character_id)
            return bool(cs.effective(global_settings, character)["agent"])
        finally:
            db.close()

    def take(self, character_id: str) -> Invite | None:
        return self._invites.pop(character_id, None)

    def suggest(self, character_id: str, user_id: str | None = None) -> bool:
        """她自己想打（自主通话）：开关关着就不打，开着就放进待接队列，等前端来取。"""
        if not self.agent_allowed(character_id, user_id):
            return False
        self._put(Invite(character_id, "agent", self._clock().astimezone(UTC).isoformat()))
        return True

    def _put(self, invite: Invite) -> None:
        # 一次只响一通：已经有别的角色在等接听，就让她等下一轮，不叠两层电话。
        self._expire()
        if self._invites:
            return
        log.info("她要在 %s 打来了：%s（%s）", invite.at, invite.character_id, invite.kind)
        self._invites[invite.character_id] = invite

    # ------------------------------------------------------------ 判断

    async def tick(self, now: datetime | None = None) -> None:
        now = (now or self._clock()).astimezone(UTC)
        user_id = self._user_id or self._first_user()
        if not user_id:
            return
        db = cs.connect(self._db_path)
        try:
            timezone = self._timezone or _profile_timezone(db, user_id)
            global_settings, _ = cs.load(db, user_id)
            for character_id in self._characters:
                appointment = self._due_appointment(db, user_id, character_id, now)
                if appointment is not None:
                    self._put(Invite(character_id, "appointment", now.isoformat(), appointment["id"]))
                    continue
                _, character = cs.settings_for(db, user_id, character_id)
                effective = cs.effective(global_settings, character)
                if not effective["auto"]:
                    continue
                local = now.astimezone(ZoneInfo(timezone))
                minute = local.hour * 60 + local.minute
                window = window_of(effective["windows"], minute)
                if window is None:
                    continue
                attempts = cs.attempts_since(db, user_id, now - timedelta(days=7))
                mine = [row for row in attempts if row["character_id"] == character_id]
                if not within_limits(now, mine, effective, timezone=timezone):
                    continue
                if not self._chosen_now(character_id, window, local.date(), minute):
                    continue
                self._put(Invite(character_id, "auto", now.isoformat()))
        finally:
            db.close()

    def _chosen_now(self, character_id: str, window: dict, day, minute: int) -> bool:
        """这一分钟是不是她挑中的那一刻：同一角色、同一时段、同一天，挑中的分钟固定，
        所以只要这个时段在、又没被频率拦住，她一定会在里面打来一次。"""
        start = cs.parse_clock(window["start"])
        length = cs.window_minutes(window)
        if length <= 0:
            return False
        seed = "{}|{}|{}|{}".format(
            character_id, window["start"], window["end"], day.isoformat()
        )
        offset = int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16) % length
        elapsed = (minute - start) % (24 * 60)
        return elapsed >= offset

    def _due_appointment(self, db, user_id: str, character_id: str, now: datetime):
        for row in cs.pending_appointments(db, user_id):
            if row["character_id"] != character_id:
                continue
            at = datetime.fromisoformat(row["at"]).astimezone(UTC)
            if at <= now:
                return row
        return None

    def _first_user(self) -> str | None:
        try:
            db = cs.connect(self._db_path)
        except Exception:  # noqa: BLE001
            return None
        try:
            row = db.execute("SELECT id FROM users ORDER BY rowid LIMIT 1").fetchone()
            return row[0] if row else None
        finally:
            db.close()


def _profile_timezone(db, user_id: str) -> str:
    """制作人档案里填的时区；没填、填的认不出来、档案表还没建，都按上海。"""
    try:
        row = db.execute(
            "SELECT timezone FROM producer_profiles WHERE user_id = ?", (user_id,)
        ).fetchone()
    except Exception:  # noqa: BLE001 - 表还没建
        return DEFAULT_TIMEZONE
    zone = row[0] if row else None
    if zone:
        try:
            ZoneInfo(zone)
            return zone
        except Exception:  # noqa: BLE001
            pass
    return DEFAULT_TIMEZONE


SCHEDULER: CallScheduler | None = None
"""正在跑的那一份；本地接口从这里取待接来电。"""
