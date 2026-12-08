"""本地部署专用的密钥读写与「测一下这个接口通不通」。"""

from __future__ import annotations

import asyncio
import os
import re
import sqlite3
import tempfile
from datetime import datetime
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
    if judge_provider(keys) == "jev":
        keys[JUDGE_CARD_KEY] = keys.get("JEV_API_KEY", "")
    return keys


def from_page(values: dict[str, str]) -> dict[str, str]:
    """把设置页提交的值换成要写进 .env 的值。

    - 「好感度判断」一栏总会带上 JUDGE_PROVIDER=bailian：现在用的是 Jev 时，不改服务商，
      把 Key 写给 JEV_API_KEY，免得填了 Jev 的 Key 反而把判断模型切坏。
    """
    out = {k: (v or "").strip() for k, v in values.items()}
    if out.get("JUDGE_PROVIDER") == "bailian" and judge_provider() == "jev":
        out.pop("JUDGE_PROVIDER")
        if JUDGE_CARD_KEY in out:
            out["JEV_API_KEY"] = out.pop(JUDGE_CARD_KEY)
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
                url = "https://api.novelai.net/user/subscription"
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

    app.include_router(router)
