"""Where each character's greeting and call opener audio is, as browsers hear them.

Each greeting the character configuration has (`Character.greeting`, GLOSSARY.md「招呼」)
was voiced once in her voice and put under `greetings/<id>-<hash>.mp3` (`greeting_path`);
each call opener (`Character.call_opener`, GLOSSARY.md「开场白」) under
`call-openers/<id>-<hash>.mp3` (`call_opener_path`). The hash is of what she says, cues and
all, of her voice, and of the readings it uses, so a greeting whose words, voice or readings
changed is at an address no browser has cached.

本地版：服务器版的 `eidolon greeting upload`（用 Fish Audio 合成后上传到 S3 存储桶）已删除，
这里只保留算地址的部分。
"""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass

from eidolon.characters import Character, ScriptedLine

GREETINGS_DIR = "greetings"
CALL_OPENERS_DIR = "call-openers"
FISH_TTS_HTTP_URL = "https://api.fish.audio/v1/tts"
_HASH_LENGTH = 12


@dataclass(frozen=True)
class _Kind:
    """Greetings, or call openers: where they go, and which line of hers it is."""

    directory: str
    of: Callable[[Character], ScriptedLine | None]

    def path(self, character: Character) -> str | None:
        """Where her line of this kind is in the bucket, as the command puts it there; None
        without one, or without a voice to say it in."""
        line = self.of(character)
        if line is None or not character.voice_id.strip():
            return None
        said = f"{character.voice_id}\n{line.text}"
        said += "".join(f"\n{r.written}\t{r.phonemes}" for r in line.readings)
        digest = hashlib.sha256(said.encode()).hexdigest()
        return f"{self.directory}/{character.id}-{digest[:_HASH_LENGTH]}.mp3"


_GREETINGS = _Kind(GREETINGS_DIR, lambda c: c.greeting)
_CALL_OPENERS = _Kind(CALL_OPENERS_DIR, lambda c: c.call_opener)


def greeting_path(character: Character) -> str | None:
    """Where her greeting's audio is in the bucket, as the command puts it there; None
    without a greeting, or without a voice to say it in."""
    return _GREETINGS.path(character)


def call_opener_path(character: Character) -> str | None:
    """Where her call opener's audio is in the bucket, as the command puts it there; None
    without a call opener, or without a voice to say it in."""
    return _CALL_OPENERS.path(character)


def call_poster_path(character: Character) -> str:
    """Where her card for the landing page's incoming call is in the bucket. The deployer puts
    it there by hand (docs/deploy.md「来电卡图」); this command does not touch it."""
    return f"call-posters/{character.id}.webp"


def voxels_path(character: Character) -> str:
    """Where her voxel figure for the landing page's act about memory is in the bucket. The
    deployer puts it there by hand (docs/deploy.md「体素小人」); this command does not touch it."""
    return f"landing-voxels/{character.id}.json"


LANDING_MEMORY_STILL_PATH = "landing-memory/still.webp"
"""Where the landing page's act about memory, rendered as one picture, is in the bucket. The
deployer puts it there by hand (docs/deploy.md「第 5 幕的静止图」); this command does not touch it."""
