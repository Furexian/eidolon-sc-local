"""本地部署专用的密钥读写与「测一下这个接口通不通」。"""

from __future__ import annotations

import asyncio
import os
import re
import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

from eidolon.config import database_path_from_env
from eidolon.database import copy_database, quick_check

# 允许在设置页里填写的变量（只碰这些，其余行原样保留）
EDITABLE: tuple[str, ...] = (
    "CHAT_LLM_API_KEY",
    "CHAT_LLM_BASE_URL",
    "CHAT_LLM_MODEL",
    "BACKGROUND_LLM_API_KEY",
    "BACKGROUND_LLM_BASE_URL",
    "BACKGROUND_LLM_MODEL",
    "FISH_AUDIO_API_KEY",
    "FISH_AUDIO_MODEL",
    "STT_PROVIDER",
    "DASHSCOPE_API_KEY",
    "BAILIAN_STT_MODEL",
    "SONIOX_API_KEY",
    "EMBEDDING_PROVIDER",
    "SILICONFLOW_API_KEY",
    "RERANK_MODEL",
    "JUDGE_PROVIDER",
    "CLOUDFLARE_API_TOKEN",
    "CLOUDFLARE_ACCOUNT_ID",
    "BAILIAN_JUDGE_API_KEY",
    "JEV_API_KEY",
    "JEV_BASE_URL",
    "JEV_MODEL",
    "NOVELAI_API_KEY",
    "NOVELAI_BASE_URL",
    "NOVELAI_MODEL",
    "NOVELAI_API_FORMAT",
)

JUDGE_CARD_KEY = "BAILIAN_JUDGE_API_KEY"
"""设置页「好感度判断」一栏读写的变量名。前端是编译好的产物，这一栏固定写百炼的变量
（并附带 JUDGE_PROVIDER=bailian）；后端在这里把它换成当前真正在用的判断服务。"""


def _is_secret(name: str) -> bool:
    return name.endswith("_API_KEY") or name.endswith("_TOKEN")


def judge_provider(keys: dict[str, str] | None = None) -> str:
    """.env 里现在用的判断服务；没写就是默认的 jev（与 config.judge_from_env 一致）。"""
    keys = read_keys() if keys is None else keys
    return (keys.get("JUDGE_PROVIDER") or os.environ.get("JUDGE_PROVIDER") or "jev").strip()


def keys_for_page() -> dict[str, str]:
    """给设置页看的值：「好感度判断」一栏显示当前判断服务真正在用的 Key。"""
    keys = read_keys()
    provider = judge_provider(keys)
    if provider == "jev":
        keys[JUDGE_CARD_KEY] = keys.get("JEV_API_KEY", "")
    elif provider == "cloudflare":
        keys[JUDGE_CARD_KEY] = keys.get("CLOUDFLARE_API_TOKEN", "")
    return keys


def from_page(values: dict[str, str]) -> dict[str, str]:
    """把设置页提交的值换成要写进 .env 的值。

    - 「好感度判断」一栏总会带上 JUDGE_PROVIDER=bailian（前端是编译好的产物，这一栏固定写
      百炼的变量名）。现在用的是 Jev 或 Cloudflare 时，不改服务商，把 Key 写给当前服务
      真正读的变量（JEV_API_KEY / CLOUDFLARE_API_TOKEN），免得换一个判断服务。
    - 现在用的就是百炼时，按百炼写入（Workspace ID 仍由 .env 里已有的值提供）。
    """
    out = {k: (v or "").strip() for k, v in values.items()}
    if out.get("JUDGE_PROVIDER") == "bailian":
        provider = judge_provider()
        if provider == "jev":
            out.pop("JUDGE_PROVIDER")
            if JUDGE_CARD_KEY in out:
                out["JEV_API_KEY"] = out.pop(JUDGE_CARD_KEY)
        elif provider == "cloudflare":
            out.pop("JUDGE_PROVIDER")
            if JUDGE_CARD_KEY in out:
                out["CLOUDFLARE_API_TOKEN"] = out.pop(JUDGE_CARD_KEY)
    return out

LINE = re.compile(r"^\s*([A-Z0-9_]+)\s*=\s*(.*)$")


def env_file() -> Path:
    override = os.environ.get("EIDOLON_ENV_FILE")
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[3] / ".env"


class KeysInput(BaseModel):
    values: dict[str, str]


class TestInput(BaseModel):
    service: str
    values: dict[str, str] = {}


class CallSettingsInput(BaseModel):
    scope: str = "character"
    character_id: str = ""
    values: dict = {}


class CallResultInput(BaseModel):
    result: str
    """answered / declined / missed。"""


class CharacterInput(BaseModel):
    character_id: str


class AppointmentInput(BaseModel):
    character_id: str
    at: str
    """约好的时刻，ISO 8601；到点就打，不看时段。"""


def read_keys() -> dict[str, str]:
    path = env_file()
    found: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            match = LINE.match(line)
            if match and match.group(1) in EDITABLE:
                found[match.group(1)] = match.group(2).strip()
    return found


def write_keys(values: dict[str, str]) -> None:
    path = env_file()
    if not path.exists():
        path.write_text("", encoding="utf-8")
    text = path.read_bytes().decode("utf-8", errors="ignore")
    newline = "\r\n" if "\r\n" in text else "\n"  # 保持原来的换行风格
    lines = text.splitlines()
    remaining = {k: v for k, v in values.items() if k in EDITABLE}
    out: list[str] = []
    for line in lines:
        match = LINE.match(line)
        name = match.group(1) if match else None
        if name in remaining:
            out.append(f"{name}={remaining.pop(name)}")
        else:
            out.append(line)
    for name, value in remaining.items():
        out.append(f"{name}={value}")
    path.write_bytes((newline.join(out).rstrip() + newline).encode("utf-8"))


def _value(values: dict[str, str], name: str, fallback: str = "") -> str:
    """表单里的值优先，没填就用 .env 里已有的。"""
    given = (values.get(name) or "").strip()
    if given:
        return given
    return read_keys().get(name, "") or fallback


async def _probe(service: str, values: dict[str, str]) -> tuple[bool | None, str]:
    """调用一次最小的请求，判断密钥对不对。返回 (是否通过, 说明)；None 表示没有便宜的测法。"""
    timeout = httpx.Timeout(15.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        if service in ("chat", "memory"):
            key = _value(values, "CHAT_LLM_API_KEY") if service == "chat" else _value(
                values, "BACKGROUND_LLM_API_KEY"
            ) or _value(values, "CHAT_LLM_API_KEY")
            base = (
                _value(values, "CHAT_LLM_BASE_URL")
                if service == "chat"
                else _value(values, "BACKGROUND_LLM_BASE_URL") or _value(values, "CHAT_LLM_BASE_URL")
            ) or "https://api.deepseek.com/v1"
            model = (
                _value(values, "CHAT_LLM_MODEL")
                if service == "chat"
                else _value(values, "BACKGROUND_LLM_MODEL") or _value(values, "CHAT_LLM_MODEL")
            ) or "deepseek-chat"
            if not key:
                return False, "没有填 API Key"
            try:
                res = await client.post(
                    base.rstrip("/") + "/chat/completions",
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json={"model": model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 1},
                )
            except Exception as e:  # noqa: BLE001
                return False, f"连不上接口：{e.__class__.__name__}"
            if res.status_code == 200:
                return True, "对话接口可用"
            return False, f"返回 {res.status_code}：{res.text[:120]}"

        if service == "embedding":
            key = _value(values, "SILICONFLOW_API_KEY")
            if not key:
                return False, "没有填硅基流动的 API Key"
            try:
                res = await client.post(
                    "https://api.siliconflow.cn/v1/embeddings",
                    headers={"Authorization": f"Bearer {key}"},
                    json={"model": "BAAI/bge-m3", "input": "ping"},
                )
            except Exception as e:  # noqa: BLE001
                return False, f"连不上接口：{e.__class__.__name__}"
            if res.status_code != 200:
                return False, f"返回 {res.status_code}：{res.text[:120]}"
            # 「记忆」一栏同一个 Key 还管重排：一起测。
            ok, message = await _probe("rerank", values)
            if not ok:
                return False, f"嵌入可用，但重排不行：{message}"
            return True, "嵌入和重排接口都可用"

        if service == "rerank":
            key = _value(values, "SILICONFLOW_API_KEY")
            if not key:
                return False, "没有填硅基流动的 API Key"
            model = _value(values, "RERANK_MODEL", "Qwen/Qwen3-Reranker-0.6B")
            try:
                res = await client.post(
                    "https://api.siliconflow.cn/v1/rerank",
                    headers={"Authorization": f"Bearer {key}"},
                    json={"model": model, "query": "ping", "documents": ["ping", "pong"]},
                )
            except Exception as e:  # noqa: BLE001
                return False, f"连不上接口：{e.__class__.__name__}"
            if res.status_code == 200:
                return True, "重排接口可用"
            return False, f"返回 {res.status_code}：{res.text[:120]}"

        if service == "tts":
            key = _value(values, "FISH_AUDIO_API_KEY")
            if not key:
                return False, "没有填 Fish Audio 的 API Key"
            model = _value(values, "FISH_AUDIO_MODEL", "s2.1-pro-free")
            # 模型列表接口不验证 Key（随便填也返回 200），改问钱包：Key 不对一定是 401。
            try:
                res = await client.get(
                    "https://api.fish.audio/wallet/self/api-credit",
                    headers={"Authorization": f"Bearer {key}"},
                )
            except Exception as e:  # noqa: BLE001
                return False, f"连不上接口：{e.__class__.__name__}"
            if res.status_code == 200:
                try:
                    credit = res.json().get("credit")
                except Exception:  # noqa: BLE001
                    credit = None
                if credit is not None:
                    try:
                        if float(credit) <= 0:
                            return False, f"Key 有效，但余额为 {credit}"
                    except (TypeError, ValueError):
                        pass
                    return True, f"Fish Audio 可用（余额 {credit}，当前模型 {model}）"
                return True, f"Fish Audio 可用（当前模型 {model}）"
            if res.status_code == 403:
                # Key 本身被接受了，只是没有 billing:read 权限，看不到余额。
                return True, f"Fish Audio Key 有效（这个 Key 没有查余额的权限；当前模型 {model}）"
            if res.status_code == 401:
                return False, "Key 无效或被拒"
            return False, f"返回 {res.status_code}：{res.text[:120]}"

        if service == "judge":
            values = from_page(values)
            provider = judge_provider()
            if provider == "jev":
                # 现在用的是 Jev（默认经 OpenRouter）：Jev 是决策模型，不走 chat/completions。
                # 用软件自己的 Jev 客户端问一个最小的问题（与百炼启动检查同一个问题），
                # 测的就是软件真正会走的那条路。
                from eidolon.judge import _CHECK_QUESTION, JevJudge, JudgeError, JudgeRefused

                key = _value(values, "JEV_API_KEY")
                if not key:
                    return False, "没有填判断模型（Jev）的 API Key"
                base = _value(values, "JEV_BASE_URL", "https://openrouter.ai/api/v1")
                model = _value(values, "JEV_MODEL", "typesafe/jev-1.13")
                judge = JevJudge(key, model, base, httpx.AsyncClient(timeout=timeout))
                try:
                    await judge.reply({"测试": "设置页测试"}, {"check": _CHECK_QUESTION})
                except JudgeRefused as e:
                    if e.status in (401, 403):
                        return False, "Key 无效或被拒"
                    if e.status == 402:
                        return False, "余额不足"
                    return False, f"返回 {e.status}：{str(e)[:120]}"
                except JudgeError as e:
                    return False, f"连不上接口：{str(e)[:120]}"
                finally:
                    await judge.aclose()
                return True, f"判断模型可用（Jev：{model}）"
            token = _value(values, "CLOUDFLARE_API_TOKEN")
            account = _value(values, "CLOUDFLARE_ACCOUNT_ID")
            if provider == "cloudflare" and token and account:
                try:
                    res = await client.get(
                        f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/models/search?per_page=1",
                        headers={"Authorization": f"Bearer {token}"},
                    )
                except Exception as e:  # noqa: BLE001
                    return False, f"连不上接口：{e.__class__.__name__}"
                if res.status_code == 200:
                    return True, "判断模型可用"
                return False, f"返回 {res.status_code}：{res.text[:120]}"
            # 百炼判断模型只认 BAILIAN_JUDGE_API_KEY（不会退回去用语音识别的 Key）。
            key = _value(values, "BAILIAN_JUDGE_API_KEY")
            if not key:
                return False, "没有填 API Key"
            try:
                res = await client.get(
                    "https://dashscope.aliyuncs.com/api/v1/models",
                    headers={"Authorization": f"Bearer {key}"},
                )
            except Exception as e:  # noqa: BLE001
                return False, f"连不上接口：{e.__class__.__name__}"
            if res.status_code == 200:
                return True, "判断模型可用（百炼）"
            if res.status_code in (401, 403):
                return False, "Key 无效或被拒"
            return False, f"返回 {res.status_code}"

        if service == "stt":
            key = _value(values, "DASHSCOPE_API_KEY")
            if not key:
                return False, "没有填阿里云百炼的 Key"
            try:
                res = await client.get(
                    "https://dashscope.aliyuncs.com/api/v1/models",
                    headers={"Authorization": f"Bearer {key}"},
                )
            except Exception as e:  # noqa: BLE001
                return False, f"连不上接口：{e.__class__.__name__}"
            if res.status_code == 200:
                return True, "百炼 Key 可用（语音识别需要真正录一段音才算完）"
            if res.status_code in (401, 403):
                return False, "Key 无效或被拒"
            return False, f"返回 {res.status_code}"

        if service == "image":
            key = _value(values, "NOVELAI_API_KEY")
            if not key:
                return False, "没有填生图的 API Key"
            fmt = _value(values, "NOVELAI_API_FORMAT", "novelai")
            if fmt == "openai":
                base = _value(values, "NOVELAI_BASE_URL", "https://api.openai.com/v1")
                url = base.rstrip("/") + "/models"
            else:
                # NovelAI 没有不花点数的生图测试；账户接口会先验 Key：Key 不对一定是 401。
                # 这个接口在生图用的主机上（image.novelai.net）；旧的 api.novelai.net 已停用，会返回 400。
                base = _value(values, "NOVELAI_BASE_URL", "https://image.novelai.net")
                url = base.rstrip("/") + "/user/subscription"
            try:
                res = await client.get(url, headers={"Authorization": f"Bearer {key}"})
            except Exception as e:  # noqa: BLE001
                return False, f"连不上接口：{e.__class__.__name__}"
            if res.status_code in (401, 403):
                return False, "Key 无效或被拒"
            if res.status_code == 200:
                return True, "生图接口验证通过（未生成图片）"
            if res.status_code == 404:
                return False, "找不到生图验证接口（404），请检查地址和接口格式"
            if res.status_code == 429:
                return None, "生图接口限流（429），请稍后再试"
            return False, f"生图接口返回 {res.status_code}"

    return None, "这类没有便宜的测法"


def add_local_routes(app) -> None:
    router = APIRouter()

    @router.get("/api/local/api-keys")
    def read_local_keys() -> dict:
        """每个变量当前的值，以及 .env 的位置。"""
        return {"path": str(env_file()), "keys": keys_for_page()}

    @router.put("/api/local/api-keys")
    def save_local_keys(body: KeysInput) -> dict:
        """写进 .env。桌面端会监听文件变化并重启后端。
        密钥为空时拒绝保存（以前会把已有的密钥清成空行，聊天直接不能用）。"""
        values = from_page(body.values)
        empty = [k for k, v in values.items() if _is_secret(k) and not v]
        if empty:
            raise HTTPException(400, "API Key 不能为空：没有保存，原来的密钥保持不变")
        try:
            write_keys(values)
        except OSError as e:
            raise HTTPException(500, f"写入 .env 失败：{e}") from None
        return {"ok": True}

    @router.post("/api/local/test")
    async def test_service(body: TestInput) -> dict:
        """用给出的值（没填就用 .env 里的）真调一次最小请求，验证密钥是否正确。"""
        ok, message = await _probe(body.service, body.values)
        return {"ok": ok, "message": message}

    def db_file() -> Path:
        # 和后端自己打开的是同一个文件：默认 data/eidolon.db（相对后端工作目录），
        # 设了 EIDOLON_DATABASE_PATH 就跟着它走。
        return database_path_from_env().resolve()

    @router.get("/api/local/backup")
    async def download_backup() -> FileResponse:
        """把数据库整个打包下载：聊天记录、记忆、好感度、礼物都在里面。"""
        path = db_file()
        if not path.exists():
            raise HTTPException(404, "还没有数据库")
        fd, tmp = tempfile.mkstemp(prefix="eidolon-export-", suffix=".db", dir=path.parent)
        os.close(fd)
        try:
            await asyncio.to_thread(copy_database, path, Path(tmp))
        except sqlite3.Error as e:
            Path(tmp).unlink(missing_ok=True)
            raise HTTPException(500, f"导出失败：{e}") from None
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        return FileResponse(
            tmp,
            filename=f"eidolon-backup-{stamp}.db",
            background=BackgroundTask(lambda: Path(tmp).unlink(missing_ok=True)),
        )

    @router.get("/api/local/backup/info")
    def backup_info() -> dict:
        path = db_file()
        if not path.exists():
            return {"exists": False}
        return {
            "exists": True,
            "size": path.stat().st_size,
            "mtime": datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
        }

    @router.post("/api/local/restore")
    async def restore_backup(request: Request) -> dict:
        """接收上传的 .db，替换当前数据库；旧的先另存一份。"""
        path = db_file()
        body = await request.body()
        if len(body) < 4096:
            raise HTTPException(400, "文件太小，不像是数据库")
        if body[:16] != b"SQLite format 3\x00":
            raise HTTPException(400, "不是 SQLite 数据库文件")
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        upload = path.with_name(f"eidolon.db.upload-{stamp}")

        def replace() -> None:
            # 不能直接覆盖 .db 文件：后端还开着它，旧的 -wal/-shm 也还在，
            # 下次打开时 SQLite 会把旧 WAL 回放到新库上，库就坏了。
            # 改为：先校验上传的库，再把旧库（含 WAL）完整另存，最后用在线备份写进正在用的库。
            upload.write_bytes(body)
            try:
                result = quick_check(upload)
                if result != "ok":
                    raise HTTPException(400, f"数据库文件已损坏：{result}")
                if path.exists():
                    copy_database(path, path.with_name(f"eidolon.db.bak-{stamp}"))
                copy_database(upload, path)
            finally:
                upload.unlink(missing_ok=True)

        try:
            await asyncio.to_thread(replace)
        except sqlite3.Error as e:
            raise HTTPException(400, f"导入失败：{e}") from None
        return {"ok": True, "saved": str(path)}

    # ---------------------------------------------------------------- 自动来电与自主通话


    def call_db():
        from eidolon import call_settings as call_config

        return call_config.connect()

    def local_user(db) -> str:
        row = db.execute("SELECT id FROM users ORDER BY rowid LIMIT 1").fetchone()
        if row is None:
            raise HTTPException(409, "还没有用户")
        return row[0]

    @router.get("/api/local/call-settings")
    def read_call_settings(characters: str = "") -> dict:
        """全局一份 + 每个角色一份；带 `characters=a,b` 时把这些角色的有效设置也一起给。"""
        from eidolon import call_settings as call_config

        db = call_db()
        try:
            user = local_user(db)
            global_settings, stored = call_config.load(db, user)
            wanted = [c for c in characters.split(",") if c]
            result = {}
            for cid in dict.fromkeys([*wanted, *stored]):
                g, ch = call_config.settings_for(db, user, cid)
                result[cid] = {
                    "settings": ch.shown(),
                    "effective": call_config.effective(g, ch),
                    "stored": cid in stored,
                }
            return {
                "global": global_settings.shown(),
                "characters": result,
                "defaults": {"windows": [dict(w) for w in call_config.DEFAULT_WINDOWS]},
            }
        finally:
            db.close()

    @router.put("/api/local/call-settings")
    def write_call_settings(body: CallSettingsInput) -> dict:
        from eidolon import call_settings as call_config

        if body.scope not in (call_config.GLOBAL, call_config.CHARACTER):
            raise HTTPException(400, "scope 只能是 global 或 character")
        if body.scope == call_config.CHARACTER and not body.character_id:
            raise HTTPException(400, "character_id 不能为空")
        db = call_db()
        try:
            user = local_user(db)
            try:
                saved = call_config.save(
                    db, user, body.scope, body.character_id, body.values
                )
            except call_config.BadWindow as e:
                raise HTTPException(400, str(e)) from None
            except ValueError as e:
                raise HTTPException(400, str(e)) from None
            return {"ok": True, "settings": saved.shown()}
        finally:
            db.close()

    @router.post("/api/local/call-settings/test")
    def test_call_pipeline() -> dict:
        """只自检，不弹来电：表能写、能读回、时段算法正常。"""
        from eidolon import call_settings as call_config

        db = call_db()
        try:
            user = local_user(db)
            probe = datetime.now(UTC)
            call_config.record_attempt(db, user, "__test__", "auto", "selfcheck", probe)
            rows = call_config.attempts_since(db, user, probe.replace(microsecond=0))
            ok = any(r["character_id"] == "__test__" for r in rows)
            db.execute("DELETE FROM call_attempts WHERE character_id='__test__'")
            db.commit()
            windows = call_config.normalize_windows(list(call_config.DEFAULT_WINDOWS))
            span = call_config.window_minutes(windows[-1])
            return {
                "ok": ok and span >= call_config.MIN_WINDOW_MINUTES,
                "message": "来电链路自检通过" if ok else "自检失败：记录写不进去",
                "windows": len(windows),
            }
        finally:
            db.close()

    @router.get("/api/local/calls/pending")
    def pending_calls() -> dict:
        """她在等的那几通电话：前端轮询到这里，弹来电界面，接听仍走用户拨号那条路。"""
        from eidolon import call_scheduler

        scheduler = call_scheduler.SCHEDULER
        if scheduler is None:
            return {"invites": []}
        return {"invites": [invite.shown() for invite in scheduler.pending()]}


    @router.post("/api/local/calls/{character_id}/result")
    async def call_result(character_id: str, body: CallResultInput, request: Request) -> dict:
        from eidolon import call_scheduler
        from eidolon import call_settings as call_config

        if body.result not in ("answered", "declined", "missed", "busy"):
            raise HTTPException(400, "result 只能是 answered / declined / missed / busy")
        scheduler = call_scheduler.SCHEDULER
        invite = scheduler.take(character_id) if scheduler is not None else None
        recorded = "missed" if body.result == "busy" else body.result
        db = call_db()
        try:
            user = local_user(db)
            call_config.record_attempt(
                db, user, character_id, invite.kind if invite else "auto", recorded
            )
            if invite is not None and invite.appointment_id is not None:
                status = "kept" if body.result == "answered" else "missed"
                call_config.close_appointment(db, invite.appointment_id, status)
        finally:
            db.close()
        # 约定来电才谈得上守约和毁约：自动来电没接、忙线都不扣好感。
        backend = getattr(request.app.state, "backend", None)
        if backend is not None and invite is not None and invite.appointment_id is not None:
            affinities = backend.affinities
            step = (
                affinities.appointment_kept
                if body.result == "answered"
                else affinities.appointment_missed
            )
            try:
                await backend.database.write(step, user, character_id)
            except Exception:  # noqa: BLE001 - 好感算不出来也别让通话结果失败
                pass
        # 没接和忙线各留一条括号旁白：她多久之前打来过、这是第几次。
        if backend is not None and body.result in ("missed", "busy"):
            at = invite.at if invite is not None else datetime.now(UTC).isoformat()
            try:
                conversation = await backend.store.current_conversation(user, character_id)
                if conversation is not None:
                    await backend.store.missed_call(conversation.id, at)
            except Exception:  # noqa: BLE001 - 旁白写不进去也不影响结果
                pass
        return {"ok": True}

    @router.post("/api/local/calls/appointments")
    def create_appointment(body: AppointmentInput) -> dict:
        """约她到点打来：约定优先于时段，也不占当天的次数。"""
        from eidolon import call_settings as call_config

        try:
            at = datetime.fromisoformat(body.at)
        except ValueError:
            raise HTTPException(400, "时间格式不对，要 ISO 8601") from None
        if at.tzinfo is None:
            at = at.replace(tzinfo=UTC)
        db = call_db()
        try:
            user = local_user(db)
            appointment = call_config.add_appointment(db, user, body.character_id, at)
            return {"ok": True, "id": appointment}
        finally:
            db.close()

    @router.get("/api/local/calls/appointments")
    def list_appointments() -> dict:
        from eidolon import call_settings as call_config

        db = call_db()
        try:
            user = local_user(db)
            rows = call_config.pending_appointments(db, user)
            return {
                "appointments": [
                    {"id": row["id"], "character_id": row["character_id"], "at": row["at"]}
                    for row in rows
                ]
            }
        finally:
            db.close()

    @router.post("/api/local/calls/suggest")
    def suggest_call(body: CharacterInput) -> dict:
        """她自己想打（自主通话）：开关关着就不打。也给「测一下」用。"""
        from eidolon import call_scheduler

        scheduler = call_scheduler.SCHEDULER
        if scheduler is None:
            raise HTTPException(503, "调度器还没起来")
        ok = scheduler.suggest(body.character_id)
        return {"ok": ok}

    app.include_router(router)
