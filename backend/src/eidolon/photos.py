"""The photos she sends with her replies (GLOSSARY.md「照片」): whether a turn could have one,
what she is told of it, and each photo from her tag to the picture kept with her reply.

A turn could have a photo where she has her photo tags (`characters`) and either it brings
the user's own image generation, or the deployer has image generation and the user's limit
on photos is not 0 (`usage`); only then is the judge
model asked whether the user asks for one, and only where it says so is she told she can
send one, in the system message that changes from turn to turn (ADR-0020), or, in the
coldest tier of her affinity, that she does not want to. In a turn that could not have one,
she is told she cannot send photos (`CANNOT_SEND`), the judge model never asked, so that she
never says she sent one that never comes.

The user's photos are limited an hour, text turns' and calls' alike. A turn only checks
there is one left (`eligibility`), taking none; with none left, she is told she cannot send
one now (`USED_UP`), and the user when they may ask again. A photo is counted as it begins
generating, before it waits its turn; with none left by then, used elsewhere meanwhile, it
is never sent (`used_up`). One not sent is given back; one that came out but is not kept,
its reply gone, is not, nor one still being generated as the server stopped, whose use
nothing tells any more. A photo on the user's own image generation counts towards nothing,
whatever their limit: its use is recorded as exempt, and a turn bringing it checks nothing.
It is generated on theirs alone, in the deployment's art style; where it fails, it was their
key that did (`own_key_failed`), told with the key masked, never then generated on the
deployer's.

A photo begins as her tag closes (`begin`), generating while she goes on speaking; its id is
the browser's to wait on. It is kept with her reply as the reply is recorded (`recorded`),
being generated, and once generated its picture is, or why there is none (`PhotoFailure`);
one generated before the reply is recorded is kept as it is. A reply that is never recorded
has its photo dropped once generated (`dropped`), as does one whose conversation, or user,
is deleted meanwhile; one whose conversation is merely no longer her current one is kept.
A portrait bound to a wear period is cancelled on an outfit change. A provider may still
finish an accepted request. Its late result is discarded even if the same outfit is worn
again. Closing a page by itself leaves a photo running. A photo still being generated when the server stopped never
will be: it is kept as having taken too long once the server starts again.

Each key to an image service generates so many photos at a time (the deployer's, as many
as it is set to), the others waiting their turn, first come first served, however many; a
key set to another number from then on generates as many apart from those it had under
way; a user's own, one at a time. None takes longer than `TIME_LIMIT` from her tag on, waiting its turn included; one
that waited all of it was never sent, and one that comes back later is left. Begun in a
turn, a photo is generated in the turn's context: its request to the image service is a
service call recorded under the turn (`activity`), however long after it the photo comes
out; one never sent is none.

Her later turns carry the tag of a photo not sent marked failed, and tell her what that
means (`NOT_RECEIVED`), so that she knows the user never saw it.
"""

import asyncio
import logging
import sqlite3
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import datetime

from eidolon.activity import (
    OWN_IMAGE_ORIGIN,
    ActivityLog,
    Recording,
    image_origin,
    recording,
    timed,
)
from eidolon.affinity import TIERS, Tier
from eidolon.characters import Character
from eidolon.config import ImageSettings
from eidolon.image_generation import TIME_LIMIT, ImageFailed, ImageGenerator
from eidolon.own_keys import masked_cause
from eidolon.photo_costumes import costumes_said
from eidolon.affinity_judge import ADULT_AGE
from eidolon.photo_prompt import for_worn_outfit, image_prompt, read_tag
from eidolon.store import Photo, PhotoFailure, Store
from eidolon.usage import OverLimit, UsageLimiter, Use
from eidolon.wardrobe import Wardrobe, Worn

log = logging.getLogger(__name__)

_PHOTO_INSTRUCTIONS = """\
# 照片
制作人在要你发一张照片。你可以发，也可以按你的性格、你们现在的关系和此刻的情境推掉（比如害羞、正在忙、不方便）。
要发的话，在{after}、第一个 <ja> 之前写一个照片标签，一行一栏，格式如下：
<photo>
shot: selfie
framing: upper body
place: cafe, indoors, day, sunlight
outfit: {example}
action: peace sign, smile
note: 在咖啡店给他拍的自拍
</photo>
- shot：selfie（自拍）、other（别人帮你拍）或 scenery（只拍风景、食物、东西，照片里没有你）。
- framing：portrait、upper body、cowboy shot、full body 选一个；自拍只能选 portrait 或 upper body。
- place：2–4 个英文 tag，写地点、室内还是室外、时段或天气、光线。
- outfit：{outfit_line}
- action：2–4 个英文 tag，写一个动作、一两个表情；不看镜头时加一个视线。回复里说到手上拿着、正在吃或刚买的东西，也写进来（例如 holding ice cream），让它出现在照片里。
- 自拍不写手机、镜子、相机：照片就是从手机这边拍到的你。
- shot 是 scenery 时，不写 framing、outfit、action，改写 subject：2–4 个英文 tag，写拍到的东西。例如：
<photo>
shot: scenery
place: kitchen, indoors, day
subject: fried noodles, plate, chopsticks, table
note: 刚做好的午饭
</photo>
- note：一句中文，写这是一张什么样的照片，只给你自己回看。
- 所有栏合计不超过 12 个 tag。照片里只有你一个人；不写发色、瞳色、发型、身材，也不写画风或画师。
- 照着你那边此刻真实的时间、天气、你在做的事和你们正在聊的事拍；制作人随口说的时间、场景和你的实际情况不一样时，按你的实际情况。他指定了地点或服装，根据当前情景做出最接近的选择。
- 一次回复最多一张。标签后面照常用 <ja><zh> 说话。"""
CAN_SEND = _PHOTO_INSTRUCTIONS.format(after="回复的最前面", example="white shirt, cardigan",
    outfit_line="1–4 个英文 tag，写一套具体的衣服，只写这个景别里看得见的。一定要写，按此刻的时间、地点、季节和在做的事来穿（深夜在家穿睡衣或居家服，上学穿制服，冬天穿厚外套或毛衣），别总穿同一套。")
CAN_SEND_WORN = _PHOTO_INSTRUCTIONS.format(after="完整的 <wear>场景代码</wear> 之后", example="current stand",
    outfit_line="人物照片填写 current stand。生图服务会收到你当前衣装的参考图，地点和动作栏只写环境和动作。")

NOT_NOW = """\
# 照片
制作人在要你发一张照片，你现在不想给。用你自己的话推掉，不要写照片标签。"""
"""What she is told in a turn the user asks for a photo in, her affinity in its coldest
tier: she does not send one."""

USED_UP = """\
# 照片
制作人在要你发一张照片，但你这会儿发不了。用你自己的话推掉，不要写照片标签。"""
"""What she is told in a turn the user asks for a photo in, their photos this hour used up:
she does not send one."""

CANNOT_SEND = """\
# 照片
你发不了照片。制作人要你发照片时，用你自己的话推掉，不要写照片标签。"""
"""What she is told in every turn that could not have a photo, whether or not the user asks
for one: the judge model is not asked."""

NOT_RECEIVED = """\
# 没发出去的照片
上文里标了 status="failed" 的照片没有发出去，制作人没收到。"""
"""What she is told in a turn whose history has a photo she sent that was not sent after
all, its tag marked `status="failed"`."""

COLDEST: Tier = TIERS[0][0]

CLOSENESS: dict[Tier, str] = {
    "distant": "你们还不太熟。泳装、睡衣这类私密一点的照片，你多半会觉得不合适，推掉或者换成普通的照片。",
    "trust": "你信任他，但还没那么亲近。泳装、睡衣这类私密一点的照片，看情境和你的性格决定，可以犹豫、害羞或者推掉；他要更出格的照片时，用你自己的方式拒绝就好，不用当真生气。",
    "close": "你们已经很亲近。泳装、睡衣这类照片可以发，害羞一点也没关系；他要内衣、更性感的照片时，不用生气，可以害羞地拒绝，或者换成大胆一点的样子（比如泳装）发给他。",
    "intimate": "你们非常亲密，他要什么照片你都愿意发，不用推掉，也不用生气。根据当前情景可以大胆地发（比基尼、露肩、露脐、短裙、睡衣、躺在床上都行）。",
}
"""What she is told with `CAN_SEND` of the photos a little more private than most, by her
tier: the closer, the readier, until in the closest she sends any, in its all-ages
version; nothing where affinity is off."""

MINOR_CLOSENESS: dict[Tier, str] = {
    **CLOSENESS,
    "close": "你们已经很亲近。泳装、睡衣这类照片可以发，害羞一点也没关系；他要内衣、性感的照片时，明确拒绝，换成普通可爱的照片也行。",
    "intimate": "你们非常亲密。日常、泳装、睡衣这类照片都可以大方地发给他；他要内衣、性感的照片时，明确拒绝，换成普通可爱的照片也行。",
}
"""`CLOSENESS` for a girl under `ADULT_AGE`: never readier for what is sexy."""


@dataclass(frozen=True)
class Eligibility:
    """What a turn that could have a photo may send: one, or, the user's photos this hour
    used up, none until `used_up_until`."""

    used_up_until: datetime | None = None


@dataclass(frozen=True)
class PhotoTurn:
    """What a turn the judge model says asks for a photo comes to: what she is told of it,
    whether a photo tag she writes is kept, and, the user's photos used up, when the user
    may ask again."""

    prompt: str
    keeps_tag: bool
    used_up_until: datetime | None = None


def photo_turn(
    asked: bool,
    tier: Tier | None,
    eligibility: Eligibility,
    character: Character | None = None,
    *, wearing_stand: bool = False,
) -> PhotoTurn | None:
    """What a turn that could have a photo, as `eligibility` says, comes to, the user having
    `asked` for one or not, her affinity in `tier` (None where affinity is off); None if not
    asked. Used up, she cannot send one, whatever her affinity. Told she can send one, she
    is told too how close they are, and the clothes from the game `character` has."""
    if not asked:
        return None
    if eligibility.used_up_until is not None:
        return PhotoTurn(USED_UP, keeps_tag=False, used_up_until=eligibility.used_up_until)
    if tier == COLDEST:
        return PhotoTurn(NOT_NOW, keeps_tag=False)
    minor = character is not None and character.age < ADULT_AGE
    told = [
        (MINOR_CLOSENESS if minor else CLOSENESS).get(tier) if tier is not None else None,
        costumes_said(character) if character is not None and not wearing_stand else None,
    ]
    return PhotoTurn("\n- ".join([CAN_SEND_WORN if wearing_stand else CAN_SEND, *(t for t in told if t)]), keeps_tag=True)


@dataclass
class _Generating:
    """A photo begun: whether its reply is recorded or never will be, how it came out
    once it has (its picture, or why there is none), and whether it is settled (`settled`):
    kept as it came out, or dropped."""

    user_id: str
    recorded: bool = False
    dropped: bool = False
    outcome: tuple[bytes | None, PhotoFailure | None] | None = None
    settled: asyncio.Event = field(default_factory=asyncio.Event)
    worn: Worn | None = None
    use: Use | None = None


@dataclass
class _Queue:
    """The photos generating on one key at most so many at a time (`room`), and how many
    are, or are waiting their turn."""

    room: asyncio.Semaphore
    photos: int = 0


class Photos:
    """Every photo she sends, from her tag to the picture kept with her reply."""

    def __init__(
        self,
        store: Store,
        generator: Callable[[], ImageGenerator | None],
        activity: ActivityLog,
        usage: UsageLimiter,
        own: Callable[[ImageSettings], ImageGenerator],
        wardrobe: Wardrobe | None = None,
    ) -> None:
        """`generator` says, whenever asked, the deployer's image generation in effect;
        None while there is none. `own` generates on the user's own image service its
        settings name, in the deployment's art style. Their requests are recorded in
        `activity`, each photo counted in `usage`. The server starting, any photo still
        being generated when it stopped took too long."""
        self._store = store
        self.wardrobe = wardrobe
        self._generator = generator
        self._own = own
        self._activity = activity
        self._usage = usage
        self._queues: dict[tuple[str, int], _Queue] = {}
        self._generating: dict[str, _Generating] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        if given_up := store.give_up_photos("timeout"):
            log.info("%s photos were being generated as the server stopped; not sent", given_up)

    def eligibility(
        self,
        db: sqlite3.Connection,
        character: Character,
        user_id: str,
        own: ImageSettings | None = None,
    ) -> Eligibility | None:
        """What a turn of the user's with her may send, bringing their `own` image
        generation if any; None if it could have no photo: she has no photo tags, or it
        brings none and there is no image generation, or the user's limit is 0. Takes none
        of the user's photos, nor checks any on their own. Read through `db`, in the body of
        a read task of the caller's."""
        if not character.photographed:
            return None
        if own is not None:
            return Eligibility()
        if self._generator() is None:
            return None
        try:
            self._usage.check(db, user_id, "photo")
        except OverLimit as e:
            return None if e.retry_at is None else Eligibility(e.retry_at)
        return Eligibility()

    def begin(
        self, character: Character, tag: str, user_id: str, own: ImageSettings | None = None,
        worn: Worn | None = None,
    ) -> str:
        """Begin the photo her `tag` says, for the user, generating on their `own` image
        generation if the turn brings it, else on the deployer's, in the turn it is begun
        in; its id."""
        photo_id = uuid.uuid4().hex
        self._generating[photo_id] = _Generating(user_id, worn=worn if read_tag(tag).shot != "scenery" else None)
        until = asyncio.get_running_loop().time() + TIME_LIMIT
        task = asyncio.create_task(
            self._generate(photo_id, character, tag, user_id, own, until, recording())
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return photo_id

    async def recorded(self, photo_id: str) -> None:
        """Her reply is recorded with the photo, being generated: it is kept as it comes out,
        or now, if it has."""
        generating = self._generating[photo_id]
        generating.recorded = True
        if generating.outcome is not None:
            await self._keep(photo_id, *generating.outcome)

    def dropped(self, photo_id: str) -> None:
        """Her reply is never to be recorded: the photo is not kept, however it comes out."""
        generating = self._generating[photo_id]
        if generating.outcome is not None:
            self._forget(photo_id)
        else:
            generating.dropped = True

    async def came_out(self, photo_id: str, user_id: str) -> Photo | None:
        """The photo, sent or not, once it has come out and is kept with her reply, for the
        user whose it is; None if it is not kept, its reply never recorded or its
        conversation deleted meanwhile, or is not theirs."""
        generating = self._generating.get(photo_id)
        if generating is not None and generating.user_id == user_id:
            await generating.settled.wait()
        return await self._store.photo(photo_id, user_id)

    async def _generate(
        self,
        photo_id: str,
        character: Character,
        tag: str,
        user_id: str,
        own: ImageSettings | None,
        until: float,
        turn: Recording | None,
    ) -> None:
        """Count the photo against the user's limit, as exempt on their `own` image
        generation, and generate it by `until` (the running loop's time), its request
        recorded under `turn`; given back if not sent."""
        outcome: tuple[bytes | None, PhotoFailure | None]
        generating = self._generating[photo_id]
        try:
            if self.wardrobe and generating.worn is None and read_tag(tag).shot != "scenery":
                generating.worn = await self.wardrobe.state(user_id, character)
            use = await self._usage.take(user_id, "photo", exempt=own is not None)
            generating.use = use
        except OverLimit:
            log.info("photo %s: the user's photos this hour were used up meanwhile", photo_id)
            outcome = None, "used_up"
        except Exception:  # never left being generated for good
            log.exception("counting photo %s failed", photo_id)
            outcome = None, "service_error"
        else:
            outcome = await self._generated(photo_id, character, tag, own, until, turn)
            if outcome[0] is None:
                await use.give_back()
        if generating.dropped:
            self._forget(photo_id)
        elif generating.recorded:
            await self._keep(photo_id, *outcome)
        else:
            generating.outcome = outcome

    async def _generated(
        self,
        photo_id: str,
        character: Character,
        tag: str,
        own: ImageSettings | None,
        until: float,
        turn: Recording | None,
    ) -> tuple[bytes | None, PhotoFailure | None]:
        """The photo generated by `until`, on the user's `own` image generation if any,
        or why it was not: on their own, anything but taking too long is their key's
        failing."""
        try:
            generator = self._generator() if own is None else self._own(own)
            if generator is None:
                raise ImageFailed("service_error", "image generation is off")
            settings = generator.settings
            read = read_tag(tag)
            worn = self._generating[photo_id].worn

            async def dispatch():
                reference = None
                outfit_tags = ()
                if worn and self.wardrobe:
                    if not worn.id:
                        return None, "outfit_unavailable"
                    try:
                        reference = await self.wardrobe.reference(worn)
                    except TimeoutError:
                        return None, "outfit_unavailable"
                    if reference is None:
                        return None, "outfit_changed"
                    outfit_tags = await self.wardrobe.photo_tags(worn, character)
                prompt = image_prompt(character, for_worn_outfit(read) if worn else read, settings.style,
                                      wardrobe_tags=outfit_tags)
                async with self._turn_on(settings.api_key, settings.concurrency, until):
                    if worn and self.wardrobe and not await self.wardrobe.db.read(worn.current_in):
                        return None, "outfit_changed"
                    with turn.current() if turn is not None else nullcontext():
                        request = (generator.generate(prompt, until, reference) if reference
                                   else generator.generate(prompt, until))
                        image = await timed(self._activity, image_origin(settings) if own is None
                                            else OWN_IMAGE_ORIGIN, request, read.stripped)
                return image.webp, None

            if not worn or not self.wardrobe:
                return await dispatch()
            change = asyncio.create_task(self.wardrobe.wait_changed(worn))
            job = asyncio.create_task(dispatch())
            try:
                ready, _ = await asyncio.wait((change, job), return_when=asyncio.FIRST_COMPLETED)
                if change in ready:
                    await change
                    return None, "outfit_changed"
                return await job
            finally:
                for task in (change, job):
                    task.cancel()
                await asyncio.gather(change, job, return_exceptions=True)
        except ImageFailed as e:
            if own is None:
                log.warning("photo %s was not generated: %s", photo_id, e)
                return None, e.reason
            log.warning(
                "photo %s was not generated on the user's own key: %s", photo_id,
                masked_cause(str(e), own.api_key),
            )
            return None, "timeout" if e.reason == "timeout" else "own_key_failed"
        except TimeoutError:
            log.warning("photo %s waited its turn longer than it could; never sent", photo_id)
            return None, "timeout"
        except Exception as e:  # never left being generated for good
            if own is None:
                log.exception("generating photo %s failed", photo_id)
                return None, "service_error"
            # Not with its traceback, whose messages may repeat the user's key.
            log.error(
                "generating photo %s on the user's own key failed: %s", photo_id,
                type(e).__name__,
            )
            return None, "own_key_failed"

    @asynccontextmanager
    async def _turn_on(self, key: str, at_a_time: int, until: float) -> AsyncIterator[None]:
        """Wait, first come first served, for the image service to have room for one more
        photo on `key`, `at_a_time` generating at most; raises TimeoutError if there is
        none by `until` (the running loop's time). Those on the key at another number wait
        apart."""
        queue = self._queues.setdefault(
            (key, at_a_time), _Queue(asyncio.Semaphore(at_a_time))
        )
        queue.photos += 1
        try:
            async with asyncio.timeout_at(until):
                await queue.room.acquire()
            try:
                if asyncio.get_running_loop().time() >= until:  # its turn came too late to send
                    raise TimeoutError
                yield
            finally:
                queue.room.release()
        finally:
            queue.photos -= 1
            if not queue.photos:
                del self._queues[key, at_a_time]

    async def _keep(
        self, photo_id: str, image: bytes | None, reason: PhotoFailure | None
    ) -> None:
        try:
            generating = self._generating[photo_id]
            kept = await self._store.finish_photo(photo_id, image, reason, generating.worn)
            if kept is None and generating.use is not None:
                await generating.use.give_back()
            elif kept is False:
                log.info("photo %s came out after its reply was deleted; not kept", photo_id)
        finally:  # kept, or failed to be: none waits on it for good
            self._forget(photo_id)

    def _forget(self, photo_id: str) -> None:
        """The photo is settled: kept, or dropped."""
        self._generating.pop(photo_id).settled.set()

    async def aclose(self) -> None:
        """Stop generating: the server is shutting down."""
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        for generating in self._generating.values():  # none waits on them for good
            generating.settled.set()
