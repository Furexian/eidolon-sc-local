import asyncio
import base64
import io
import json
import zipfile
from email import policy
from email.parser import BytesParser
from pathlib import Path

import httpx
import pytest
from PIL import Image

from eidolon.activity import ActivityLog
from eidolon.characters import load_characters
from eidolon.clock import utc_now
from eidolon.config import ImageSettings, UsageLimits
from eidolon.data_access import Database
from eidolon.image_generation import ImageGenerator
from eidolon.photo_prompt import ImagePrompt, for_worn_outfit, image_prompt, read_tag
from eidolon.photos import Photos
from eidolon.reply_format import Segment
from eidolon.stand_outfits import OUTFIT_FILES, outfit_directory, source_directory
from eidolon.store import NewPhoto, Store, add_turn
from eidolon.usage import UsageLimiter
from eidolon.wardrobe import Wardrobe, WearPrefix, clothing_tags, current_activity_scene, photo_scene


HER = load_characters(Path(__file__).parents[2] / "characters/characters.toml")["natsuha"]
DAILY, STAGE, HOME, SPORT = HER.default_outfit, "stand_costume/1040130010", "stand/1030130020", "stand/1030130030"


def install(root):
    cards = []
    for outfit, name in [(DAILY, "日常"), (STAGE, "演出"), (HOME, "パジャマ"), (SPORT, "ジャージ")]:
        folder = outfit_directory(source_directory(root), outfit)
        folder.mkdir(parents=True)
        for file in OUTFIT_FILES:
            (folder / file).touch()
        kind = "stage" if outfit == STAGE else "everyday"
        cards.append({"id": outfit.split("/")[1], "name": name, kind: {"id": outfit}})
    (root / "outfits").mkdir()
    (root / "outfits/13.json").write_text(json.dumps({"cards": cards}), encoding="utf-8")


def png(size=(72, 96), color="green"):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


def test_streaming_header_and_older_photo_format():
    prefix = WearPrefix()
    text = []
    scenes = []
    for c in " \n<wear>stage</wear><ja>歌うよ</ja>":
        scene, chunk = prefix.feed(c)
        text.append(chunk)
        if scene:
            scenes.append(scene)
    assert scenes == ["stage"] and "".join(text) == "<ja>歌うよ</ja>"
    assert WearPrefix().feed("<ja>今から</ja>") == (None, "<ja>今から</ja>")
    assert WearPrefix().feed("<wear>unknown</wear><ja>") == (None, "<ja>")
    assert photo_scene(("concert stage", "night")) == "stage"
    assert photo_scene(("cafe",)) is None


def test_current_activity_ignores_watched_events_negations_and_plans():
    assert current_activity_scene("她此刻在卧室整理昨晚演唱会的照片。") == "home"
    assert current_activity_scene("她此刻在教室整理昨晚舞台的照片。") == "school"
    assert current_activity_scene("她此刻在卧室观看演唱会直播。") == "home"
    assert current_activity_scene("她此刻不在舞台。") is None
    assert current_activity_scene("她正在谈起健身房的事情。") is None
    assert current_activity_scene("她此刻在侧台打算明天去健身房。") == "stage"
    assert current_activity_scene("她此刻在健身房，明天才有演唱会。") == "sport"
    assert current_activity_scene("周三（明天）学校上课\n现在（下午）你正在舞蹈练习。") == "sport"
    assert current_activity_scene("你正在计划明天去海边。") is None


@pytest.mark.asyncio
async def test_published_schedule_controls_idle_portrait_and_inflight_photo(tmp_path):
    from datetime import UTC, datetime, timedelta
    from time import monotonic
    from eidolon.job_list import load_job_list
    from eidolon.schedule import Schedules

    install(tmp_path)
    db = Database(tmp_path / "schedule.db")
    catalog = load_job_list(Path(__file__).parents[2] / "characters/jobs.toml")
    jobs = {job.id: job for job in catalog}
    first = datetime(2026, 12, 7, 2, 59, 59, tzinfo=UTC)  # just before noon in Tokyo
    started = monotonic()
    offset = timedelta()
    def clock():
        return first + offset + timedelta(seconds=monotonic() - started)
    try:
        store = Store(db)
        user = (await store.create_user("producer")).id
        def old_schedule(conn):
            from eidolon.schedule import _SCHEMA
            conn.executescript(_SCHEMA)
            for slot, name in enumerate(("reading", "stamina-training")):
                job = jobs[name]
                conn.execute("INSERT INTO weekly_jobs VALUES(?,?,?,?,?,?,?,?,?,?)",
                             (name, "2026-12-07", slot, HER.id, name, job.name, job.note, job.category, 1, None))
                conn.execute("INSERT INTO schedule_placements VALUES(?,?,?,?,?,?,NULL)",
                             (user, "2026-12-07", name, 0, slot, first.isoformat()))
        await db.write(old_schedule)
        schedules = Schedules(db, clock, lambda: True, [HER.id], catalog)
        wardrobe = Wardrobe(db, tmp_path, schedules.activity_in, clock)
        offset = timedelta(hours=-7)
        before_work = await wardrobe.state(user, HER, "Asia/Tokyo")
        assert not before_work.scheduled and before_work.window.next_change is not None
        offset = timedelta(hours=7)
        # A suspended machine can sleep through the entire job and wake in casual clothes again.
        assert not await db.read(before_work.current_in)
        offset = timedelta()
        started = monotonic()
        state = await wardrobe.state(user, HER, "Asia/Tokyo")
        assert (state.id, state.window.current.location, state.window.current.name) == (HOME, "家中", "看书")
        assert (await wardrobe.for_scene(state, HER, "stage")).id == HOME
        manual = await wardrobe.manual(user, HER, STAGE, state.revision, False, "Asia/Tokyo")
        assert manual.manual and await wardrobe.save_reference(manual, png())
        convo = await store.create_conversation(user, HER.id)
        await db.write(lambda conn: add_turn(conn, convo.id, "picture", [Segment("はい", "好")],
                                             photo=NewPhoto("pending", "shot: selfie")))
        changed, idle = await asyncio.wait_for(asyncio.gather(
            wardrobe.wait_changed(manual), wardrobe.poll(user, HER, manual.revision, "Asia/Tokyo")
        ), 4)
        assert changed is None and idle.id == SPORT and not idle.manual
        assert idle.window.current.location == "健身房" and idle.revision > manual.revision
        assert not await db.read(manual.current_in)
        assert await store.finish_photo("pending", b"arrived late", None, manual) is None
        offset = timedelta(hours=6)
        assert not await db.read(idle.current_in)  # even before the viewer has polled again
        assert (await wardrobe.state(user, HER, "Asia/Tokyo")).id == DAILY
        assert (await wardrobe.state(user, HER, "America/Chicago")).id == DAILY
    finally:
        await db.close()


@pytest.mark.parametrize(("location", "cue", "expected_scene", "expected_outfit"), [
    ("你此刻正在正式演出的侧台。", "sport", "stage", STAGE),
    ("她此刻在卧室整理昨晚演唱会的照片。", "home", "home", HOME),
    ("她此刻在教室整理昨晚舞台的照片。", "stage", "school", DAILY),
])
def test_present_location_is_worn_before_inference(tmp_path, monkeypatch, location, cue, expected_scene, expected_outfit):
    from eidolon.assembly import build
    from eidolon.config import LLMSettings, Settings
    from eidolon.engine import TurnDone
    from eidolon.llm import TurnLLMs

    install(tmp_path)
    monkeypatch.setenv("EIDOLON_STAND_BUILD_PATH", str(tmp_path))
    config = Settings(tmp_path / "stage.db", Path(__file__).parents[2] / "characters/characters.toml",
                      LLMSettings("http://localhost", "", "unused"), stand_assets_url="http://localhost/stands")

    async def check():
        backend = build(config)
        try:
            lines = backend.her_now.lines
            monkeypatch.setattr(backend.her_now, "lines", lambda *a: [*lines(*a), location])
            user = await backend.store.create_user("制作人")
            convo = await backend.store.create_conversation(user.id, HER.id)
            wardrobe = backend.photos.wardrobe
            assert (await wardrobe.state(user.id, HER)).id == DAILY
            saw = []

            class StaleModel:
                async def stream(self, messages, tools=(), **kwargs):
                    saw.append((await wardrobe.state(user.id, HER)).id)
                    yield f"<wear>{cue}</wear><ja>はい。</ja><zh>嗯。</zh>"

            model = StaleModel()
            events = [event async for event in backend.engine.turn(convo, "你现在在做什么？", TurnLLMs(model, model))]
            assert saw == [expected_outfit] and any(isinstance(event, TurnDone) for event in events)
            state = await wardrobe.state(user.id, HER)
            assert (state.scene, state.id) == (expected_scene, expected_outfit)
        finally:
            await backend.aclose()
    asyncio.run(check())


def test_a_worn_stand_is_the_only_source_of_clothing():
    read = read_tag("shot: selfie\nplace: backstage, blue dress\noutfit: pajamas\naction: wearing leggings, smile")
    clean = for_worn_outfit(read)
    assert (clean.place, clean.outfit, clean.action) == (("backstage",), (), ("smile",))
    details = clothing_tags("パジャマ・デ・ワンワン", ("home",))
    assert "animal hood with floppy dog ears" in image_prompt(HER, clean, wardrobe_tags=details).positive
    assert clothing_tags("unknown", ("casual",)) == ()


def test_environment_manual_other_users_and_return_to_same_outfit(tmp_path):
    install(tmp_path)
    async def check():
        db = Database(tmp_path / "test.db")
        try:
            store = Store(db)
            ward = Wardrobe(db, tmp_path)
            first = (await store.create_user("one")).id
            second = (await store.create_user("two")).id
            original = await ward.state(first, HER)
            assert original.id == DAILY and original.public()["initial"]
            watching_first = ward._changes(first, HER.id)
            watching_second = ward._changes(second, HER.id)
            gym = await ward.for_scene(original, HER, "sport")
            assert watching_first.is_set() and not watching_second.is_set()
            assert gym.id == SPORT
            assert "track pants" in await ward.photo_tags(gym, HER)
            stage = await ward.for_scene(gym, HER, "stage")
            assert stage.id == STAGE and await ward.save_reference(stage, png())
            ref = await ward.reference(stage)
            assert Image.open(io.BytesIO(ref)).size == (832, 1216)
            assert (await ward.state(second, HER)).id == DAILY
            assert not (await ward.state(second, HER)).has_reference
            with pytest.raises(ValueError):
                await ward.manual(first, HER, "stand/0000000000", stage.revision, False)
            manual = await ward.manual(first, HER, DAILY, stage.revision, False)
            assert (await ward.for_scene(manual, HER, "stage")).id == DAILY
            assert (await ward.manual(first, HER, SPORT, stage.revision, False)).id == DAILY
            assert (await ward.for_scene(stage, HER, "sport")).id == STAGE  # stale turn keeps its invalid token
            assert not await db.read(stage.current_in)
            bedtime = await ward.for_scene(manual, HER, "home")
            assert bedtime.id == HOME
            returned = await ward.for_scene(bedtime, HER, "stage")
            assert returned.id == STAGE and returned.revision > stage.revision
            assert not await ward.save_reference(stage, png()) and await ward.reference(stage) is None
            assert returned.has_reference and await ward.reference(returned) == ref
            convo = await store.create_conversation(first, HER.id)
            def record(conn):
                return add_turn(conn, convo.id, "photo", [Segment("うん", "嗯")], photo=NewPhoto("late", "shot: selfie"))
            await db.write(record)
            assert await store.finish_photo("late", b"obsolete", None, stage) is None
            assert (await store.photo("late", first)).reason == "outfit_changed"
            assert await store.photo_image("late", first) is None
        finally:
            await db.close()
    asyncio.run(check())


def test_reference_cache_migrates_and_invalidates_replaced_art(tmp_path):
    install(tmp_path)
    async def check():
        path = tmp_path / "ward.db"
        db = Database(path)
        store = Store(db)
        user = (await store.create_user("first")).id
        other = (await store.create_user("second")).id
        def legacy(conn):
            conn.execute("CREATE TABLE worn_outfits (user_id TEXT,character_id TEXT,outfit TEXT,revision INTEGER,"
                         "scene TEXT,manual INTEGER,reference BLOB,PRIMARY KEY(user_id,character_id))")
            conn.execute("INSERT INTO worn_outfits VALUES(?,?,?,17,'stage',1,?)", (user, HER.id, STAGE, b"old"))
        await db.write(legacy)
        ward = Wardrobe(db, tmp_path)
        state = await ward.state(user, HER)
        assert state.id == STAGE and state.manual and state.revision > 17 and not state.has_reference
        assert await ward.save_reference(state, png())
        original = await ward.reference(state)
        await db.close()

        db = Database(path)
        try:
            store = Store(db)
            ward = Wardrobe(db, tmp_path)
            again = await ward.state(user, HER)
            assert again.has_reference and await ward.reference(again) == original
            separate = await ward.for_scene(await ward.state(other, HER), HER, "stage")
            assert not separate.has_reference
            texture = outfit_directory(source_directory(tmp_path), STAGE) / "data.png"
            texture.write_bytes(png(color="red"))
            changed = await ward.state(user, HER)
            assert changed.id == STAGE and changed.revision > again.revision and not changed.has_reference
            assert await ward.reference(again) is None and not await ward.save_reference(again, png())
            assert await ward.save_reference(changed, png(color="red"))
            assert await ward.reference(changed) != original
            assert await db.read(lambda c: c.execute("SELECT count(*) FROM outfit_references").fetchone()[0]) == 1
        finally:
            await db.close()
    asyncio.run(check())


def test_incomplete_download_and_old_numbered_catalog(tmp_path):
    install(tmp_path)
    path = tmp_path / "outfits/13.json"
    cards = json.loads(path.read_text(encoding="utf-8"))["cards"]
    for card in cards:
        card.update(name=card["id"], type="?")
    path.write_text(json.dumps({"cards": cards}), encoding="utf-8")
    (source_directory(tmp_path) / "spine_manifest.json").write_text(json.dumps([
        {"enzaId": HOME.split("/")[1], "idolId": 13, "dressName": "パジャマ", "dressType": "Special"}
    ]), encoding="utf-8")
    (outfit_directory(source_directory(tmp_path), SPORT) / "data.atlas").unlink()
    async def check():
        db = Database(tmp_path / "test.db")
        try:
            store = Store(db)
            ward = Wardrobe(db, tmp_path)
            user = (await store.create_user("one")).id
            current = await ward.state(user, HER)
            assert (await ward.for_scene(current, HER, "home")).id == HOME
            with pytest.raises(ValueError):
                await ward.manual(user, HER, SPORT, (await ward.state(user, HER)).revision, False)
        finally:
            await db.close()
    asyncio.run(check())


@pytest.mark.parametrize("scheduled", [False, True])
def test_switch_cancels_an_in_flight_portrait_and_a_queued_portrait(tmp_path, scheduled):
    from datetime import timedelta
    from eidolon.scene import Activity, ActivityWindow

    install(tmp_path)
    async def check():
        db = Database(tmp_path / "queue.db")
        store = Store(db)
        now = utc_now()
        boundary = now + timedelta(seconds=1)
        shift = timedelta()
        running = False
        def clock():
            return utc_now() + shift if running else now
        def window(conn, **kwargs):
            if clock() >= boundary:
                return ActivityWindow()
            return ActivityWindow(Activity("rehearsal", "彩排", "舞台", "stage", now, boundary), boundary)
        ward = Wardrobe(db, tmp_path, window if scheduled else None, clock)
        called = []
        cancelled = asyncio.Event()

        class HeldImages:
            settings = ImageSettings("test", concurrency=1)

            async def generate(self, prompt, until, reference):
                called.append(reference)
                try:
                    await asyncio.Future()
                finally:
                    cancelled.set()

        generator = HeldImages()
        photos = Photos(store, lambda: generator, ActivityLog(db, utc_now),
                        UsageLimiter(db, UsageLimits(photos_per_hour=2), utc_now), lambda _: generator, ward)
        try:
            user_id = (await store.create_user("one")).id
            conversation = await store.create_conversation(user_id, HER.id)
            worn = await ward.for_scene(await ward.state(user_id, HER), HER, "stage")
            assert await ward.save_reference(worn, png())
            tag = "shot: selfie\nplace: backstage"
            ids = [photos.begin(HER, tag, user_id, worn=worn) for _ in range(2)]
            def record(conn, pid):
                return add_turn(conn, conversation.id, "photo", [Segment("はい", "好")], photo=NewPhoto(pid, tag))
            for photo_id in ids:
                await db.write(record, photo_id)
                await photos.recorded(photo_id)
            async with asyncio.timeout(4):
                while not called or not any(q.photos == 2 for q in photos._queues.values()):
                    await asyncio.sleep(0.01)
                if scheduled:
                    shift = now - utc_now()
                    running = True  # the schedule ends without a conversation or an open viewer
                else:
                    await ward.manual(user_id, HER, DAILY, worn.revision, False)
                results = await asyncio.gather(*(photos.came_out(pid, user_id) for pid in ids))
            assert len(called) == 1 and cancelled.is_set()
            assert all(result.status == "failed" and result.reason == "outfit_changed" for result in results)
            assert await db.read(lambda conn: conn.execute("SELECT COUNT(*) FROM usage").fetchone()[0]) == 0
        finally:
            await photos.aclose()
            await db.close()
    asyncio.run(check())


@pytest.mark.parametrize("mode", ["relay", "official", "novelai", "scenery", "official_scenery"])
def test_reference_on_the_image_service_wire(mode):
    async def check():
        source = png(color="purple")
        official = mode.startswith("official")
        scenery = mode.endswith("scenery")
        result = png((1024, 1536) if official else (832, 1216))
        def receive(request):
            if mode == "novelai":
                body = json.loads(request.content)
                assert request.url.path.endswith("/ai/generate-image") and body["action"] == "img2img"
                assert base64.b64decode(body["parameters"]["image"]) == source
                archive = io.BytesIO()
                with zipfile.ZipFile(archive, "w") as z:
                    z.writestr("picture.png", result)
                return httpx.Response(200, content=archive.getvalue())
            if scenery:
                assert request.url.path.endswith("/images/generations")
                assert "image" not in json.loads(request.content)
                assert json.loads(request.content)["size"] == ("1024x1536" if official else "832x1216")
            else:
                assert request.url.path.endswith("/images/edits")
                envelope = ("Content-Type: " + request.headers["content-type"] + "\r\n\r\n").encode() + request.content
                parts = {p.get_param("name", header="content-disposition"): p.get_payload(decode=True)
                         for p in BytesParser(policy=policy.default).parsebytes(envelope).iter_parts()}
                assert parts["image"] == source and b"exact clothes" in parts["prompt"]
                assert parts["size"] == (b"1024x1536" if mode == "official" else b"832x1216")
                if mode == "official":
                    assert not {"negative_prompt", "response_format"}.intersection(parts)
            return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(result).decode()}]})
        async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as client:
            settings = ImageSettings("test", "https://api.openai.com/v1" if official else "http://local/v1",
                                     api_format="novelai" if mode == "novelai" else "openai")
            image = await ImageGenerator(settings, client).generate(ImagePrompt("stage", "text"),
                         asyncio.get_running_loop().time() + 5, None if scenery else source)
        assert Image.open(io.BytesIO(image.webp)).size == (832, 1216)
    asyncio.run(check())
