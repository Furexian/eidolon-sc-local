"""把 characters/avatars/<角色>.jpg 生成多尺寸 ico，供桌面端按当前角色换图标。

用法：
    python make_character_icons.py --avatars app/characters/avatars --out icons
"""

from __future__ import annotations

import argparse
from pathlib import Path

SIZES = (16, 32, 48, 64, 128, 256)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--avatars", type=Path, default=Path("app/characters/avatars"))
    parser.add_argument("--out", type=Path, default=Path("icons"))
    args = parser.parse_args()

    from PIL import Image

    args.out.mkdir(parents=True, exist_ok=True)
    made = 0
    for path in sorted(args.avatars.glob("*.jpg")):
        with Image.open(path) as raw:
            im = raw.convert("RGBA")
            # 方形裁切，居中
            side = min(im.size)
            left = (im.width - side) // 2
            top = (im.height - side) // 2
            im = im.crop((left, top, left + side, top + side))
            biggest = im.resize((256, 256), Image.LANCZOS)
            biggest.save(args.out / f"{path.stem}.ico", sizes=[(s, s) for s in SIZES])
        made += 1
    print(f"生成 {made} 个图标 -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
