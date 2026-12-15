"""下载立绘的入口：先选下载范围（全部 / 只挑几个角色），再依次跑完拉取、索引、缩略图、头像。

放在 runtime/scripts/ 下。所有路径都从本文件的位置推出来，没有写死盘符，
整个包挪到别的目录、别的电脑、别人的桌面都一样能用。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent          # runtime/scripts
RUNTIME = HERE.parent                            # runtime
ROOT = RUNTIME.parent                            # 包根目录

BACKEND = RUNTIME / "backend"
FRONTEND = RUNTIME / "frontend"
CHARACTERS = RUNTIME / "characters" / "characters.toml"
BUILD = RUNTIME / "app" / "corpus" / "stand"
FACES = RUNTIME / "desktop" / "faces"
MANIFEST = RUNTIME / "assets-manifest.json"

SECTION = "[[characters]]"
SELECTION_NAME = ".stand-selection.toml"


def python_exe() -> Path:
    for candidate in (
        BACKEND / ".venv" / "Scripts" / "python.exe",
        BACKEND / ".venv" / "bin" / "python",
    ):
        if candidate.is_file():
            return candidate
    raise SystemExit("找不到后端运行环境：runtime/backend/.venv")


def node_exe() -> Path | None:
    for candidate in (
        RUNTIME / "tools" / "node" / "node.exe",
        RUNTIME / "tools" / "node" / "bin" / "node",
    ):
        if candidate.is_file():
            return candidate
    return None


def split_characters(text: str):
    """把 characters.toml 拆成三份：开头的内容、每个 [[characters]] 段、其他顶层段。

    不重新序列化，保持原文一字不差，注释和格式都不会丢。
    """
    preamble: list[str] = []
    blocks: list[list[str]] = []
    others: list[list[str]] = []
    current: list[str] | None = None
    kind = ""
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped.startswith("["):
            if current is not None:
                (blocks if kind == "char" else others).append(current)
            kind = "char" if stripped == SECTION else "other"
            current = [line]
        elif current is None:
            preamble.append(line)
        else:
            current.append(line)
    if current is not None:
        (blocks if kind == "char" else others).append(current)
    return preamble, blocks, others


def field_of(block: list[str], name: str) -> str | None:
    pattern = re.compile(r"^\s*" + re.escape(name) + r"\s*=\s*(.+?)\s*$")
    for line in block:
        matched = pattern.match(line)
        if matched:
            value = matched.group(1)
            if value.startswith('"') and value.endswith('"'):
                value = value[1:-1]
            return value
    return None


def load_roster(path: Path):
    text = path.read_text(encoding="utf-8", errors="replace")
    preamble, blocks, others = split_characters(text)
    roster = []
    for index, block in enumerate(blocks):
        idol_id = field_of(block, "idol_id")
        if not idol_id:
            continue
        roster.append(
            {
                "block": index,
                "id": field_of(block, "id") or "",
                "name": field_of(block, "name") or "",
                "name_zh": field_of(block, "name_zh") or "",
                "idol_id": idol_id,
            }
        )
    return preamble, blocks, others, roster


def display_name(entry: dict) -> str:
    name = entry["name"]
    zh = entry["name_zh"]
    if zh and zh != name:
        return f"{name}（{zh}）"
    return name


def choose_characters(roster: list[dict]) -> list[dict] | None:
    print()
    print(f"共 {len(roster)} 位角色可以下载：")
    print()
    for number, entry in enumerate(roster, 1):
        print(f"  {number:>2}. {display_name(entry)}")
    print()
    print("输入编号并回车，可以多选：")
    print("  例：1,3,5    或者    1-5    或者    1 3 7-9")
    print("输入 0 返回上一层。")
    while True:
        answer = input("编号：").strip()
        if answer == "0":
            return None
        if not answer:
            print("没有输入编号，重新来一次。")
            continue
        try:
            picked = parse_selection(answer, len(roster))
        except ValueError as error:
            print(f"看不懂这个输入：{error}，重新来一次。")
            continue
        chosen = [roster[number - 1] for number in picked]
        print()
        print(f"已选 {len(chosen)} 位：" + "、".join(display_name(item) for item in chosen))
        confirm = input("直接回车开始下载，输入 n 重新选：").strip().lower()
        if confirm in ("", "y", "yes"):
            return chosen
        print()


def parse_selection(text: str, count: int) -> list[int]:
    picked: set[int] = set()
    for token in re.split(r"[,，、;；\s]+", text.strip()):
        if not token:
            continue
        span = re.fullmatch(r"(\d+)\s*[-~至]\s*(\d+)", token)
        if span:
            low, high = int(span.group(1)), int(span.group(2))
            if low > high:
                low, high = high, low
            picked.update(range(low, high + 1))
        elif token.isdigit():
            picked.add(int(token))
        else:
            raise ValueError(token)
    if not picked:
        raise ValueError("空")
    wrong = [number for number in picked if number < 1 or number > count]
    if wrong:
        raise ValueError(f"{wrong[0]} 超出 1 到 {count}")
    return sorted(picked)


def write_selection(preamble, blocks, others, chosen: list[dict], path: Path) -> None:
    chunks = list(preamble)
    for entry in chosen:
        chunks.extend(blocks[entry["block"]])
    for section in others:
        chunks.extend(section)
    path.write_text("".join(chunks), encoding="utf-8", newline="")


def eidolon_env(characters_file: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": str(BACKEND / "src"),
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "EIDOLON_CHARACTERS_PATH": str(characters_file),
            "EIDOLON_STAND_BUILD_PATH": str(BUILD),
        }
    )
    return env


def run(command: list, cwd: Path, env: dict[str, str], title: str) -> int:
    print()
    print("=" * 64)
    print(title)
    print("=" * 64)
    sys.stdout.flush()
    try:
        with subprocess.Popen(
            [str(part) for part in command], cwd=str(cwd), env=env
        ) as process:
            return process.wait()
    except FileNotFoundError as error:
        print(f"启动失败：{error}")
        return 1
    except KeyboardInterrupt:
        print()
        print("已中断。已经下载的都保留着，再运行一次会接着下。")
        return 130


def ensure_thumbnails() -> None:
    node = node_exe()
    if node is None:
        print("      没找到 Node，跳过缩略图，启动画面会没有头像。")
        return
    cli = FRONTEND / "node_modules" / "playwright" / "cli.js"
    if not cli.is_file():
        print("      缺少 Playwright，跳过缩略图，启动画面会没有头像。")
        return
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    browsers = Path(local_app_data) / "ms-playwright" if local_app_data else None
    env = os.environ.copy()
    env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    if browsers is not None and not browsers.is_dir():
        run([node, cli, "install", "chromium"], FRONTEND, env, "首次需要下载渲染器，约 120 MB，稍等……")
    run(
        [node, FRONTEND / "scripts" / "stand-thumbnails.mts", "--build", BUILD],
        FRONTEND,
        env,
        "正在渲染衣装缩略图（约 2000 张，十分钟左右）……",
    )


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

    # 只走到「选完角色」为止，不真的下载。方便验证菜单和名单，也给不放心的人先看一眼。
    arguments = sys.argv[1:]
    dry_run = "--dry-run" in arguments
    # 图形界面用：--list 只列角色，--all 下全部，--ids a,b 只下这几位；都不带就是原来的交互菜单。
    list_only = "--list" in arguments
    download_all = "--all" in arguments
    picked_ids: list[str] = []
    if "--ids" in arguments:
        position = arguments.index("--ids")
        if position + 1 < len(arguments):
            picked_ids = [part.strip() for part in arguments[position + 1].split(",") if part.strip()]

    if not CHARACTERS.is_file():
        raise SystemExit(f"找不到角色配置：{CHARACTERS}")

    preamble, blocks, others, roster = load_roster(CHARACTERS)
    if not roster:
        raise SystemExit("characters.toml 里没有配了 idol_id 的角色，无从下载。")
    if list_only:
        import json

        print(json.dumps(roster, ensure_ascii=False))
        return 0

    print("=" * 64)
    print("立绘下载")
    print("=" * 64)
    print()
    print("这个脚本会从 ShinyColorsDB 下载立绘素材，全部角色约 2 GB。")
    print("需要的时间：全部下载大约半小时到一小时（每套衣装约 1 秒，约 1900 套）。")
    print()
    print("中途关掉没关系，下次再运行会接着下载，已经下过的不会重复拉取。")
    print("素材版权不属于本软件，仅供自己使用；不要转载、不要商用。")

    chosen = None
    if picked_ids:
        chosen = [entry for entry in roster if entry["id"] in picked_ids]
        if not chosen:
            raise SystemExit("--ids 里的角色一个都没对上。")
    elif not download_all:
        while True:
            print()
            print("请选择下载范围：")
            print("  1. 下载全部角色")
            print("  2. 只下载几个角色（可多选）")
            answer = input("输入 1 或 2 后回车：").strip()
            if answer == "1":
                break
            if answer == "2":
                chosen = choose_characters(roster)
                if chosen is not None:
                    break
                continue
            print("只能输入 1 或 2。")

    python = None
    selection_file = CHARACTERS.parent / SELECTION_NAME
    try:
        if chosen is None:
            characters_file = CHARACTERS
            print()
            print(f"范围：全部 {len(roster)} 位角色。")
        else:
            characters_file = selection_file
            print()
            print(f"范围：{len(chosen)} 位角色。")

        if dry_run:
            picked = chosen if chosen is not None else roster
            print()
            print("（dry-run）只验证选择，不下载。选中 " + f"{len(picked)} 位：")
            for entry in picked:
                print("  - " + display_name(entry))
            return 0

        if chosen is not None:
            try:
                write_selection(preamble, blocks, others, chosen, selection_file)
            except OSError as error:
                print()
                print(f"写不了临时角色文件（{selection_file}）：{error}")
                print("把这个目录的写入权限放开，或者把整个包放到可写的盘上再试。")
                return 1
        python = python_exe()
        BUILD.mkdir(parents=True, exist_ok=True)
        env = eidolon_env(characters_file)

        code = run(
            [
                python, "-m", "eidolon", "stand", "fetch",
                "--build", BUILD, "--characters", characters_file,
            ],
            BACKEND,
            env,
            "正在下载立绘……",
        )
        if code != 0:
            print()
            print("下载中断了。可以重新运行本脚本接着下，已经下过的不会重来。")
            return code

        code = run(
            [
                python, "-m", "eidolon", "stand", "outfits",
                "--build", BUILD, "--characters", characters_file,
            ],
            BACKEND,
            env,
            "正在生成衣装索引……",
        )
        if code != 0:
            print()
            print("生成衣装索引失败，后面的步骤没法继续。")
            return code

        ensure_thumbnails()

        run(
            [
                python, HERE / "share" / "derive_assets.py", "derive",
                "--corpus", BUILD, "--faces", FACES, "--manifest", MANIFEST,
            ],
            BACKEND,
            env,
            "正在裁剪头像……",
        )

        print()
        print("全部完成，可以双击「启动游戏.bat」了。")
        return 0
    finally:
        try:
            selection_file.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print()
        print("已中断。")
        raise SystemExit(130)
