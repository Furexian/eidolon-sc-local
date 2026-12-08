import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from eidolon.data_access import Database
from eidolon.store import Store
from eidolon.titles import TITLED_AT, Titles
from eidolon.voice_services import CallService


def test_first_desktop_requests_share_one_initialized_user(tmp_path):
    async def check():
        db = Database(tmp_path / "startup.db")
        try:
            store = Store(db)
            now = datetime.now(UTC)
            users = await asyncio.gather(*(store.local_producer(now) for _ in range(16)))
            assert len({u.id for u in users}) == 1 and all(u.consented_at == now.isoformat() for u in users)
            assert await store.list_users() == [users[0]]
            assert await store.local_producer(now + timedelta(days=1)) == users[0]
        finally:
            await db.close()
    asyncio.run(check())


def test_first_callers_share_one_real_webrtc_handler():
    def make():
        from eidolon.call import Calls
        return Calls(SimpleNamespace(ice_servers=[]), None, None, None, None, None, None, None, None)
    async def check():
        service = CallService(make)
        assert not service.in_call("unused") and service.active is None
        await service.aclose()
        calls = await asyncio.gather(*(service.ready() for _ in range(4)))
        assert all(call is service.get() for call in calls)
        assert calls[0].in_progress == 0
        await service.aclose()
    asyncio.run(check())


def test_title_keeps_first_three_turns_and_waits_for_foreground(tmp_path):
    class Model:
        def __init__(self):
            self.prompts = []

        async def stream(self, prompt):
            self.prompts.append(prompt)
            yield "练习计划"

    async def check():
        db = Database(tmp_path / "titles.db")
        try:
            store = Store(db)
            user = await store.create_user("local")
            conversation = await store.create_conversation(user.id, "natsuha")
            titles = Titles(store, {"natsuha": SimpleNamespace(name="夏叶")}, {})
            model = Model()
            released = []
            with titles.foreground(user.id):
                titles.after_turn(conversation, TITLED_AT, model, lambda: lambda: released.append(True))
                await asyncio.sleep(.015)
            with titles.foreground(user.id):
                reader = asyncio.create_task(titles.settle(user.id))
                await asyncio.sleep(.015)
                assert not model.prompts
            await titles.settle(user.id)
            await reader
            assert (await store.get_conversation(conversation.id)).title == "练习计划"
            assert len(model.prompts) == 1 and released == [True] and not titles._foreground
            await titles.aclose()
        finally:
            await db.close()
    asyncio.run(check())
