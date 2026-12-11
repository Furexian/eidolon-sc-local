"""自定义主题：玩家上传的图片/视频，替换启动画面、聊天背景、人物列表背景和一个装饰相框。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

SLOTS: tuple[str, ...] = ("splash", "chat", "list", "settings", "settings_list", "sidebar", "play", "icon")
"""五个位置：封面加载、聊天背景、人物列表、侧边栏、软件图标。"""

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
VIDEO_SUFFIXES = {".mp4", ".webm"}
ALLOWED = IMAGE_SUFFIXES | VIDEO_SUFFIXES
MAX_BYTES = 200 * 1024 * 1024


def theme_dir() -> Path:
    override = os.environ.get("EIDOLON_THEME_DIR")
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[3] / "theme"


import os  # noqa: E402  （放在后面只为让上面的函数读得到环境变量）


def find(slot: str) -> Path | None:
    folder = theme_dir()
    if not folder.exists():
        return None
    for path in folder.iterdir():
        if path.stem == slot and path.suffix.lower() in ALLOWED:
            return path
    return None


DEFAULT_STYLE = {
    "title": "#ffbad6",
    "glow": "rgba(255,186,214,0.35)",
    "shadow": "rgba(0,0,0,0.8)",
    "subtitle": "rgba(255,255,255,0.5)",
    "auto": True,
    "stand_fade": "1000ms",
}


def style_file() -> Path:
    return theme_dir() / "style.json"


def read_style() -> dict:
    path = style_file()
    if not path.exists():
        return dict(DEFAULT_STYLE)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return dict(DEFAULT_STYLE)
    merged = dict(DEFAULT_STYLE)
    merged.update({k: v for k, v in data.items() if k in DEFAULT_STYLE or k == "bright"})
    return merged


def write_style(data: dict) -> None:
    path = style_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def average_brightness(path: Path) -> float | None:
    """封面平均亮度（0 暗 ~ 1 亮），给自动配色用。"""
    try:
        from PIL import Image
    except Exception:  # noqa: BLE001
        return None
    try:
        img = Image.open(path).convert("L").resize((32, 32))
        pixels = list(img.getdata())
        return round(sum(pixels) / len(pixels) / 255, 3)
    except Exception:  # noqa: BLE001
        return None


def add_theme_routes(app) -> None:
    router = APIRouter()

    @router.get("/api/local/theme")
    def read_theme() -> dict:
        """每个位置现在有没有自定义文件，以及它的版本（用来避免浏览器缓存）。"""
        slots = {}
        for slot in SLOTS:
            path = find(slot)
            if path is None:
                slots[slot] = None
            else:
                slots[slot] = {
                    "url": f"/api/local/theme/file?slot={slot}",
                    "version": int(path.stat().st_mtime),
                    "video": path.suffix.lower() in VIDEO_SUFFIXES,
                }
        return {"dir": str(theme_dir()), "slots": slots}

    @router.post("/api/local/theme")
    async def upload_theme(request: Request, slot: str = "", name: str = "") -> dict:
        """上传一个文件替换这个位置（原始字节，文件名走 ?name=）；同位置的旧文件会被删掉。"""
        if slot not in SLOTS:
            raise HTTPException(404, "没有这个位置")
        suffix = Path(name).suffix.lower()
        if suffix not in ALLOWED:
            raise HTTPException(400, "只支持常见图片格式或 mp4/webm 视频")
        body = await request.body()
        if len(body) > MAX_BYTES:
            raise HTTPException(413, "文件太大（上限 200 MB）")
        folder = theme_dir()
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.iterdir():
            if old.stem == slot:
                old.unlink(missing_ok=True)
        (folder / f"{slot}{suffix}").write_bytes(body)
        if slot == "icon":
            _make_ico(folder / f"{slot}{suffix}")
        if slot == "splash":
            # 「自动配色」按封面亮度选深/浅色标题：上传时算好存进 style.json（视频算不了，按暗处理）。
            _remember_brightness(folder / f"{slot}{suffix}" if suffix in IMAGE_SUFFIXES else None)
        return {"ok": True, "slot": slot}

    @router.delete("/api/local/theme/slot")
    def reset_theme(slot: str = "") -> dict:
        """恢复默认：删掉这个位置的自定义文件。"""
        if slot not in SLOTS:
            raise HTTPException(404, "没有这个位置")
        for old in theme_dir().iterdir() if theme_dir().exists() else []:
            if old.stem == slot:
                old.unlink(missing_ok=True)
        if slot == "splash":
            _remember_brightness(None)
        return {"ok": True}

    @router.delete("/api/local/theme")
    def reset_all() -> dict:
        """全部恢复默认。"""
        folder = theme_dir()
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)
        return {"ok": True}

    @router.get("/api/local/theme/file")
    def theme_file(slot: str = "") -> FileResponse:
        if slot not in SLOTS:
            raise HTTPException(404, "没有这个位置")
        path = find(slot)
        if path is None:
            raise HTTPException(404, "还没有上传")
        return FileResponse(path)

    @router.get("/api/local/splash-style")
    def read_splash_style() -> dict:
        """启动画面标题的颜色设置，和封面的平均亮度。"""
        return read_style()

    @router.put("/api/local/splash-style")
    def save_splash_style(body: dict) -> dict:
        """保存玩家自己调的颜色；auto 为真时按封面亮度自动配色。"""
        current = read_style()
        for key in ("title", "glow", "shadow", "subtitle", "auto", "stand_fade"):
            if key in body:
                current[key] = body[key]
        write_style(current)
        return current

    app.include_router(router)

def _remember_brightness(path: Path | None) -> None:
    """把封面的平均亮度写进 style.json 的 bright（没有封面或算不出来时去掉）。"""
    style = read_style()
    bright = average_brightness(path) if path is not None else None
    if bright is None:
        style.pop("bright", None)
    else:
        style["bright"] = bright
    write_style(style)


def _make_ico(path: Path) -> None:
    """把上传的图标转成多尺寸 .ico，供 Windows 快捷方式和窗口使用。"""
    try:
        from PIL import Image
    except Exception:  # noqa: BLE001
        return
    try:
        art = Image.open(path).convert("RGBA")
        side = min(art.size)
        art = art.crop(
            ((art.width - side) // 2, (art.height - side) // 2,
             (art.width + side) // 2, (art.height + side) // 2)
        ).resize((512, 512), Image.LANCZOS)
        art.save(
            path.with_name("icon.ico"),
            sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
        )
    except Exception:  # noqa: BLE001
        pass
