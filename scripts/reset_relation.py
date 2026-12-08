"""离线维护工具，只清理指定用户与角色的好感度和记忆。

数据库位置与后端一致：先看环境变量 EIDOLON_DATABASE_PATH，再看 app/.env 里的同名设置，
都没有就是默认的 app/backend/data/eidolon.db（相对路径按后端的工作目录 app/backend 解析）。
"""

import argparse
import os
import re
import sqlite3
import sys
from pathlib import Path

directory = Path(__file__).resolve().parent
root = directory.parent if directory.name == "scripts" else directory
app = root / "app" if (root / "app" / "backend").is_dir() else root
BACKEND = Path(os.environ.get("EIDOLON_BACKEND_DIR") or app / "backend")
ENV_FILE = Path(os.environ.get("EIDOLON_ENV_FILE") or app / ".env")
DEFAULT_DB = "data/eidolon.db"


def database_path() -> Path:
    value = os.environ.get("EIDOLON_DATABASE_PATH", "").strip()
    if not value and ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            match = re.match(r"^\s*EIDOLON_DATABASE_PATH\s*=\s*(.*)$", line)
            if match:
                value = match.group(1).strip().strip('"').strip("'")
    path = Path(value or DEFAULT_DB)
    return path if path.is_absolute() else BACKEND / path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("character_id")
    parser.add_argument("--user", help="用户标识。只有一个用户时可省略")
    args = parser.parse_args()
    db_path = database_path()
    if not db_path.exists():
        print(f"找不到数据库：{db_path}", file=sys.stderr)
        return 1
    db = sqlite3.connect(db_path, timeout=30)
    try:
        sys.path.insert(0, str(BACKEND / "src"))
        from eidolon.database import clear_relationship_facts
        with db:
            db.execute("BEGIN IMMEDIATE")
            users = [r[0] for r in db.execute("SELECT id FROM users WHERE ? IS NULL OR id=? LIMIT 2",
                                             (args.user, args.user))]
            if len(users) != 1:
                parser.error("请用 --user 指定一个存在的用户")
            clear_relationship_facts(db, users[0], args.character_id)
        print(f"已清理指定用户与 {args.character_id} 的好感度和记忆")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
