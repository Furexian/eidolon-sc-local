"""Call signalling types, speech configuration, and on-demand access to the media pipeline."""
from __future__ import annotations

import asyncio
import importlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol

import httpx

from eidolon.config import (
    DEFAULT_BAILIAN_STT_MODEL, DEFAULT_FISH_AUDIO_MODEL, FREE_FISH_AUDIO_MODELS, OWN_KEYS_PROXIED,
    FishAudioModel, SttKey, SttProvider,
)
from eidolon.greetings import FISH_TTS_HTTP_URL
from eidolon.own_keys import OwnKeyRejected
from eidolon.proxy import ProxyRoutes, masked, open_client
from eidolon.readings import Reading

if TYPE_CHECKING:
    from eidolon.call import Calls
    from pipecat.services.stt_service import STTService
    from pipecat.services.tts_service import TTSService

Quality = Literal["low", "standard", "high"]


class CallNotFound(Exception):
    """No such call, or not the user's."""

    def __init__(self) -> None:
        super().__init__("通话不存在")


class CallsBusy(Exception):
    """There are as many calls as there may be at once (`UsageLimits.concurrent_calls`)."""

    def __init__(self) -> None:
        super().__init__("现在打电话的人太多，稍后再试")


class StillPlacing(Exception):
    """The user's last call is still being placed, not yet answered."""

    def __init__(self) -> None:
        super().__init__("上一通电话还在拨，稍后再试")


class CallFailed(Exception):
    """The call could not be set up; it did not count towards the user's limit."""

    def __init__(self) -> None:
        super().__init__("无法建立通话")


@dataclass(frozen=True)
class CallOptions:
    """How the browser wants a new call: muted or not, at what quality, and the time zone
    its device reports."""

    muted: bool = False
    quality: Quality = "standard"
    device_timezone: str | None = None


@dataclass(frozen=True)
class SessionDescription:
    """A WebRTC offer from the browser."""

    sdp: str
    type: str


@dataclass(frozen=True)
class IceCandidate:
    """One of the browser's ICE candidates; an empty `candidate` marks the end of them."""

    candidate: str
    sdp_mid: str
    sdp_mline_index: int


@dataclass(frozen=True)
class Hearing:
    """Speech recognition for one call, and how long, in seconds since the user was last
    heard, a follow-on may take to be transcribed by it; after that it came to nothing (a
    cough, say) and the turn is replied to again as it was."""

    stt: STTService
    follow_on_timeout: float


class Speech(Protocol):
    """The outside services a call hears and speaks with, on whoever's key is given, a
    user's `own` or the deployer's: through the proxy or direct, as the proxy settings have
    it for each apart (GLOSSARY.md「网络代理」)."""

    def stt(self, key: SttKey, *, own: bool) -> Hearing:
        """Speech recognition for one call, in Chinese and Japanese, by the service `key`
        is for."""
        ...

    def tts(
        self, api_key: str, model: FishAudioModel, voice_id: str, sample_rate: int, *, own: bool
    ) -> TTSService:
        """Speech synthesis for one call, with `model`, in the character's voice."""
        ...

    async def check_stt(self, provider: SttProvider, api_key: str, *, own: bool) -> SttKey:
        """The key as calls are to use it, with the region a DashScope key works in. Raises
        OwnKeyRejected saying why, unless `api_key` works for `provider`."""
        ...

    async def check_tts(self, api_key: str, model: FishAudioModel, *, own: bool) -> None:
        """Raise OwnKeyRejected saying why, unless `api_key` works for Fish Audio with
        `model`."""
        ...

    async def voice_a_word(self, api_key: str, model: FishAudioModel, voice_id: str) -> None:
        """Have Fish Audio voice a word with `model` in `voice_id`, on the deployer's
        `api_key`, as the service status tries it; raises whatever says why it did not."""
        ...


@dataclass(frozen=True)
class SpeechServices:
    """Soniox or Alibaba Cloud Model Studio, whichever the key is for, hears the user, the
    latter with `bailian_model`, users' own keys too, listening out for `hot_words`
    (`hot_words.hot_words`) whoever's key it is on: Soniox as its context's terms (an
    object, as its models of context version 2 take), Alibaba Cloud Model Studio as the
    task's vocabulary. Fish Audio speaks as the character, with the model the call is
    given (the deployer's, as it connected), and the readings whoever's key it is on.
    Users' own keys and the deployer's go through the proxy or direct, each as `routes`
    have it for them as each connection is opened (direct without them)."""

    bailian_model: str = DEFAULT_BAILIAN_STT_MODEL
    readings: tuple[Reading, ...] = ()
    hot_words: tuple[str, ...] = ()
    routes: ProxyRoutes | None = None

    SONIOX_MODELS_URL = "https://api.soniox.com/v1/models"
    FISH_CREDIT_URL = "https://api.fish.audio/wallet/self/api-credit"
    A_WORD = "在吗"

    def stt(self, key: SttKey, *, own: bool) -> Hearing:
        from eidolon.bailian import BailianSTTService, FOLLOW_ON_TIMEOUT as BAILIAN_FOLLOW_ON_TIMEOUT
        from eidolon.call import ProxiedSoniox, SONIOX_FOLLOW_ON_TIMEOUT
        from pipecat.services.soniox.stt import SonioxContextObject, SonioxSTTService
        from pipecat.transcriptions.language import Language

        # Either decides where an utterance starts and ends; the turn processor turns its
        # proposals into interruptions of the character's voice.
        proxy = self._proxy("stt", own)
        if key.provider == "bailian":
            bailian = BailianSTTService(
                api_key=key.api_key, model=self.bailian_model, region=key.region,
                hot_words=self.hot_words, proxy=proxy,
            )
            return Hearing(bailian, BAILIAN_FOLLOW_ON_TIMEOUT)
        soniox = ProxiedSoniox(
            proxy,
            api_key=key.api_key,
            vad_force_turn_endpoint=False,
            settings=SonioxSTTService.Settings(
                language_hints=[Language.ZH, Language.JA],
                context=SonioxContextObject(terms=list(self.hot_words)) if self.hot_words else None,
            ),
        )
        return Hearing(soniox, SONIOX_FOLLOW_ON_TIMEOUT)

    def tts(
        self, api_key: str, model: FishAudioModel, voice_id: str, sample_rate: int, *, own: bool
    ) -> TTSService:
        from eidolon.call import FishTTS
        from pipecat.services.fish.tts import FishAudioTTSService

        return FishTTS(
            api_key=api_key,
            sample_rate=sample_rate,
            settings=FishAudioTTSService.Settings(
                voice=voice_id, model=model, prosody_speed=0.9
            ),
            readings=self.readings,
            proxy=self._proxy("tts", own),
        )

    async def check_stt(self, provider: SttProvider, api_key: str, *, own: bool) -> SttKey:
        """Asks Soniox for something that costs nothing, its models; starts a task on
        DashScope and finishes it at once, sending no audio, in the region the key works
        in (see `bailian.find_region`)."""
        proxy = self._proxy("stt", own)()
        if provider == "bailian":
            from eidolon.bailian import BailianCheckFailed, find_region
            try:
                region = await find_region(api_key, self.bailian_model, proxy)
            except BailianCheckFailed as e:
                raise OwnKeyRejected(masked(str(e), proxy)) from None
            return SttKey("bailian", api_key, region)
        await self._get(self.SONIOX_MODELS_URL, api_key, proxy)
        return SttKey("soniox", api_key)

    async def check_tts(self, api_key: str, model: FishAudioModel, *, own: bool) -> None:
        """Asks for something that costs nothing: Fish Audio's balance, which a paid model
        needs some of; without any, Fish Audio refuses to open a session of it."""
        res = await self._get(self.FISH_CREDIT_URL, api_key, self._proxy("tts", own)())
        if model in FREE_FISH_AUDIO_MODELS:
            return
        try:
            credit = float(res.json()["credit"])
        except (ValueError, KeyError, TypeError):
            return  # it says otherwise than it did: a call finds out
        if credit <= 0:
            raise OwnKeyRejected(
                f"这个 key 的 API 余额是 0，用不了付费的 {model}："
                f"先去 Fish Audio 充值，或改用 {DEFAULT_FISH_AUDIO_MODEL}"
            )

    async def voice_a_word(self, api_key: str, model: FishAudioModel, voice_id: str) -> None:
        """Over Fish Audio's HTTP API, as the greetings are voiced, in mp3."""
        async with open_client(self._proxy("tts", False)(), httpx.Timeout(30, connect=10)) as client:
            res = await client.post(
                FISH_TTS_HTTP_URL,
                headers={"Authorization": f"Bearer {api_key}", "model": model},
                json={"text": self.A_WORD, "reference_id": voice_id, "format": "mp3"},
            )
        res.raise_for_status()
        if not res.content:
            raise RuntimeError("Fish Audio 没有返回音频")

    def _proxy(self, service: Literal["tts", "stt"], own: bool) -> Callable[[], str | None]:
        """Where a connection of `service` on a user's `own` key or the deployer's goes
        through, asked as it is opened; None for direct."""
        routes = self.routes
        if routes is None:
            return lambda: None
        routed = OWN_KEYS_PROXIED[service] if own else service
        return lambda: routes.proxy_for(routed)

    @staticmethod
    async def _get(url: str, api_key: str, proxy: str | None) -> httpx.Response:
        """What `url` answers on `api_key`, through `proxy` or direct; raises OwnKeyRejected
        saying why, unless it does."""
        try:
            async with open_client(proxy, httpx.Timeout(15, connect=10)) as client:
                res = await client.get(url, headers={"Authorization": f"Bearer {api_key}"})
        except httpx.HTTPError as e:
            raise OwnKeyRejected(masked(f"连不上 {httpx.URL(url).host}：{e!r}", proxy)) from None
        if res.is_error:  # cut short by whoever shows it, once they have masked the key
            raise OwnKeyRejected(f"{res.status_code} {res.text}")
        return res


class CallService:
    """Keep text, settings and photos usable while the first caller loads Pipecat."""

    def __init__(self, factory: Callable[[], Calls]):
        self._factory = factory
        self.active: Calls | None = None

    def get(self) -> Calls:
        if self.active is None:
            self.active = self._factory()
        return self.active

    async def ready(self) -> Calls:
        if self.active is None:
            # Only the import runs on a worker. Construct the single WebRTC handler on
            # the event loop, including when two callers finish that import together.
            await asyncio.to_thread(importlib.import_module, "eidolon.call")
        return self.get()

    def in_call(self, conversation_id: str) -> bool:
        return self.active is not None and self.active.in_call(conversation_id)

    async def aclose(self) -> None:
        if self.active is not None:
            await self.active.aclose()
