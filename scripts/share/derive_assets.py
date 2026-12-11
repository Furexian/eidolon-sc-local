"""原作素材 → 衍生内容的可复现流水线。

原作者（部署者）拿到一批立绘素材后，用它生成软件需要的衍生文件：

    app/corpus/stand/thumbnails/**/*.png     官方缩略图（原素材）
    app/corpus/stand/source/assets/spine/**  官方 Spine 立绘（原素材）
        ↓  derive
    <faces>/*.jpg                            启动画面的圆形头像
    <faces>/faces.js                         头像清单
    app/corpus/stand/outfits/<偶像>.json      衣装索引

三个子命令：

    # 1. 作者这边：把素材和衍生结果登记成清单（含每个文件的 SHA256）
    python derive_assets.py make-manifest --corpus <corpus> --faces <faces> --out assets-manifest.json

    # 2. 玩家这边：核对素材是不是同一批，然后生成全部衍生内容
    python derive_assets.py derive --corpus <corpus> --faces <faces> --manifest assets-manifest.json

    # 3. 玩家这边：只核对（不下手）
    python derive_assets.py verify --corpus <corpus> --faces <faces> --manifest assets-manifest.json

裁头像用动画人脸检测（lbpcascade_animeface）；没装 OpenCV 时退回“取不透明包围盒上半部”，
结果会和作者那批不完全一致，清单核验会指出来。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

SIZE = 160
JPEG_QUALITY = 86
PAD = 0.22
FALLBACK_RATIO = 0.55
MANIFEST_FORMAT = 1

HERE = Path(__file__).resolve().parent
CASCADE = HERE / "lbpcascade_animeface.xml"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def idol_of(stem: str) -> str:
    """衣装编号里的偶像编号：1030010010 → 1（第 5、6 位）。"""
    digits = "".join(ch for ch in stem if ch.isdigit())
    return str(int(digits[4:6])) if len(digits) >= 6 else "0"


# ---------------------------------------------------------------- 裁头像

def _readable_cascade() -> Path:
    """OpenCV 在 Windows 上按 ANSI 打开文件，路径里带中文（比如用户名是「郭」）就打不开模型，
    会静默退回「居中裁切」，头像一直是将就的水平。

    临时目录也在中文用户名下面，短路径也不管用（8.3 名里照样是「郭」），
    所以复制到 C:\\ProgramData\\Eidolon\\cache（纯 ASCII、Users 可写）再加载。"""
    try:
        str(CASCADE).encode("ascii")
        return CASCADE
    except UnicodeEncodeError:
        pass
    base = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Eidolon" / "cache"
    target = base / CASCADE.name
    try:
        if not target.exists() or target.stat().st_size != CASCADE.stat().st_size:
            base.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(CASCADE, target)
        return target
    except OSError:
        fallback = Path(tempfile.gettempdir()) / CASCADE.name
        try:
            shutil.copyfile(CASCADE, fallback)
        except OSError:
            pass
        return fallback


def _detector():
    try:
        import cv2
    except ImportError:
        return None
    if not CASCADE.exists():
        return None
    detector = cv2.CascadeClassifier(str(_readable_cascade()))
    if detector.empty():  # 模型没读进来：别拿着空分类器检测，直接算没装
        return None
    return detector


def _detect(cv2, detector, im):
    import numpy as np

    rgb = np.array(im.convert("RGB"))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    gray = cv2.equalizeHist(gray)
    faces = detector.detectMultiScale(gray, scaleFactor=1.08, minNeighbors=4, minSize=(24, 24))
    if len(faces) == 0:
        return None
    return max(faces, key=lambda f: f[2] * f[3])


def crop_face(path: Path, detector) -> tuple[object | None, bool]:
    """裁一张圆形头像；第二个返回值表示是否用了兜底（没检出脸）。"""
    from PIL import Image

    with Image.open(path) as raw:
        im = raw.convert("RGBA")
        had_face = False
        if detector is not None:
            try:
                import cv2

                face = _detect(cv2, detector, im)
            except Exception:  # noqa: BLE001 — OpenCV 说不清的错误，走兜底
                face = None
            if face is not None:
                had_face = True
                x, y, w, h = (int(v) for v in face)
                pad = int(w * PAD)
                side = w + pad * 2
                cx, cy = x + w // 2, y + h // 2
                box = (cx - side // 2, cy - side // 2, cx + side // 2, cy + side // 2)
            else:
                box = None
        else:
            box = None

        if box is None:
            bb = im.split()[-1].getbbox()
            if not bb:
                return None, not had_face
            x0, y0, x1, y1 = bb
            side = int((y1 - y0) * FALLBACK_RATIO)
            cx = (x0 + x1) // 2
            box = (cx - side // 2, y0, cx + side // 2, y0 + side)

        piece = im.crop(box)
        bg = Image.new("RGB", piece.size, (23, 23, 29))
        bg.paste(piece, mask=piece.split()[-1])
        return bg.resize((SIZE, SIZE), Image.LANCZOS), not had_face


def derive_faces(corpus: Path, faces: Path) -> dict:
    thumbs = sorted((corpus / "thumbnails").rglob("*.png"))
    detector = _detector()
    used_fallback = 0
    made = 0
    entries = []
    seen: set[str] = set()
    for i, path in enumerate(thumbs, 1):
        # 私服和演出服会用同一个衣装编号，同一张嘴只留一张
        if path.stem in seen:
            continue
        seen.add(path.stem)
        face, fallback = crop_face(path, detector)
        if face is None:
            continue
        faces.mkdir(parents=True, exist_ok=True)
        face.save(faces / f"{path.stem}.jpg", quality=JPEG_QUALITY)
        entries.append({"f": path.stem, "i": idol_of(path.stem)})
        made += 1
        used_fallback += 1 if fallback else 0
        if made % 250 == 0:
            print(f"  裁到 {made} 张……", flush=True)
    index = faces / "faces.js"
    text = "window.FACES = " + json.dumps(entries, ensure_ascii=False, separators=(",", ":")) + ";\n"
    if entries or not index.is_file():
        faces.mkdir(parents=True, exist_ok=True)
        index.write_text(text, encoding="utf-8")
        # 启动画面读的是 desktop/faces.js，和 faces/ 同级，这里顺手写一份
        if faces.name == "faces":
            (faces.parent / "faces.js").write_text(text, encoding="utf-8")
    return {"faces": made, "fallback": used_fallback, "opencv": detector is not None}


def derive_outfits(corpus: Path) -> int:
    """Use the downloaded card metadata when running with the game's backend."""
    if (corpus / "source" / "spine_manifest.json").is_file() and os.environ.get("EIDOLON_CHARACTERS_PATH"):
        from eidolon.characters import load_characters
        from eidolon.stand_outfits import make_outfit_lists

        characters = load_characters(Path(os.environ["EIDOLON_CHARACTERS_PATH"]))
        return len(make_outfit_lists(corpus, characters.values(), installed_thumbnails=True).lists)
    outfits = corpus / "outfits"
    outfits.mkdir(parents=True, exist_ok=True)
    by_idol: dict[str, list[dict]] = {}
    for group, kind in (("stand", "everyday"), ("stand_costume", "stage")):
        root = corpus / "source" / "assets" / "spine" / "idols" / group
        if not root.is_dir():
            continue
        for wear in sorted(p for p in root.iterdir() if p.is_dir()):
            idol = idol_of(wear.name)
            cards = by_idol.setdefault(idol, [])
            card = next((c for c in cards if c["id"] == wear.name), None)
            if card is None:
                card = {"id": wear.name, "name": wear.name, "type": "?", "everyday": None, "stage": None}
                cards.append(card)
            thumb = corpus / "thumbnails" / group / f"{wear.name}.png"
            slot = {
                "id": f"{group}/{wear.name}",
                "url": f"../spine/idols/{group}/{wear.name}/",
                "thumbnail": f"../thumbnails/{group}/{wear.name}.png" if thumb.exists() else None,
            }
            card[kind] = slot
    for idol, cards in by_idol.items():
        (outfits / f"{idol}.json").write_text(
            json.dumps({"idol_id": int(idol), "cards": cards}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    return len(by_idol)


# ---------------------------------------------------------------- 清单

def make_manifest(corpus: Path, faces: Path, out: Path, provenance: dict | None = None) -> None:
    sources = []
    for group in ("thumbnails", "source/assets/spine"):
        root = corpus / group
        if not root.is_dir():
            continue
        for path in sorted(p for p in root.rglob("*") if p.is_file()):
            sources.append({
                "path": path.relative_to(corpus).as_posix(),
                "bytes": path.stat().st_size,
                "sha256": sha256(path),
            })
    derived = []
    for path in sorted(faces.glob("*.jpg")) + [faces / "faces.js"]:
        if path.is_file():
            derived.append({
                "path": path.name,
                "sha256": sha256(path),
            })
    recipes = {
        "faces": {
            "input": "thumbnails/**/*.png",
            "size": SIZE,
            "jpeg_quality": JPEG_QUALITY,
            "crop": {
                "detector": "lbpcascade_animeface (OpenCV)",
                "scale_factor": 1.08,
                "min_neighbors": 4,
                "min_size": [24, 24],
                "pad": PAD,
                "fallback": "alpha bbox 上半部，height*0.55 的正方形",
            },
            "cascade_sha256": sha256(CASCADE) if CASCADE.exists() else None,
        },
        "outfits": {"input": "source/assets/spine/idols/**", "idol_of": "编号第 5、6 位"},
    }
    manifest = {
        "format": MANIFEST_FORMAT,
        "about": "原作素材清单与衍生规则：玩家核对来源后可在本地生成同样的衍生内容。",
        "sources": sources,
        "derived": derived,
        "provenance": provenance or {},
        "recipes": recipes,
    }
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"清单写出：{out}（原素材 {len(sources)} 个，衍生 {len(derived)} 个）")


def verify(corpus: Path, faces: Path, manifest_path: Path) -> int:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    missing, changed = [], []
    for item in manifest["sources"]:
        path = corpus / item["path"]
        if not path.exists():
            missing.append(item["path"])
        elif sha256(path) != item["sha256"]:
            changed.append(item["path"])
    print(f"原素材：{len(manifest['sources'])} 个 | 缺 {len(missing)} | 内容不同 {len(changed)}")
    for name in missing[:5]:
        print("  缺：", name)
    for name in changed[:5]:
        print("  不同：", name)

    same = diff = absent = 0
    for item in manifest["derived"]:
        path = faces / item["path"]
        if not path.exists():
            absent += 1
        elif sha256(path) == item["sha256"]:
            same += 1
        else:
            diff += 1
    print(f"衍生：{len(manifest['derived'])} 个 | 一致 {same} | 不同 {diff} | 还没有 {absent}")
    return 0 if not missing and not changed else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="原作素材 → 衍生内容的可复现流水线")
    sub = parser.add_subparsers(dest="cmd", required=True)

    for name in ("make-manifest", "derive", "verify"):
        p = sub.add_parser(name)
        p.add_argument("--corpus", type=Path, required=True, help="app/corpus/stand")
        p.add_argument("--faces", type=Path, required=True, help="头像输出目录（桌面外壳的 faces）")
        p.add_argument("--manifest", type=Path, default=Path("assets-manifest.json"))
        if name == "make-manifest":
            p.add_argument("--out", type=Path, default=None)
            p.add_argument("--source", default="", help="这批素材从哪来（可留空）")
            p.add_argument("--collected-at", default="", help="收集日期，如 2026-12-06")
            p.add_argument("--collected-by", default="", help="谁收集的")
    args = parser.parse_args(argv)

    if args.cmd == "make-manifest":
        make_manifest(
            args.corpus, args.faces, args.out or args.manifest,
            {
                "source": args.source,
                "collected_at": args.collected_at,
                "collected_by": args.collected_by,
                "note": "素材版权归原作方；这里只记录来源与生成规则，不含授权声明。",
            },
        )
        return 0

    if args.cmd == "verify":
        return verify(args.corpus, args.faces, args.manifest)

    # derive
    if args.manifest.exists():
        verify(args.corpus, args.faces, args.manifest)
    print("生成衣装索引……", flush=True)
    idols = derive_outfits(args.corpus)
    print("裁头像……", flush=True)
    stats = derive_faces(args.corpus, args.faces)
    print(
        f"完成：{idols} 位偶像的衣装索引，{stats['faces']} 张头像"
        f"（其中 {stats['fallback']} 张用了兜底裁法）"
    )
    if not stats["opencv"]:
        print("提示：没装 OpenCV，头像会和作者那批不完全一致。装一下更接近：", flush=True)
        print("      pip install opencv-python-headless", flush=True)
    if args.manifest.exists():
        print("核对作者清单：")
        verify(args.corpus, args.faces, args.manifest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
