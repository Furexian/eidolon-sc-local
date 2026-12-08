"""What a photo is generated from (GLOSSARY.md「照片」): the photo tag she wrote, read field by
field, and the prompts the image service is sent for it.

She writes how the photo is taken (`shot`: a selfie, someone else taking it, or a shot of
the scenery or of things with her not in it), how much of her it shows (`framing`), and
three fields of English tags: where and when (`place`), what she wears (`outfit`), what she
does and how she looks (`action`); for a shot without her, what is in it (`subject`) in
place of the last two; and a note in Chinese for herself alone, never sent. What she writes is cleaned before it goes anywhere: the prompt
syntax NovelAI reads (emphasis, weights, alternation, comments, quotes, `Text:`) is
stripped, the tags put in lower case with spaces for underscores, and those the model
does not know as tags put as it does, by the local tag table (`photo_tags.json`, made by
`scripts/photo_tags.py` from NovelAI's tag suggestions); one it has no word on is kept as it
is, and logged. A tag crossing the line (ADR-0023: nudity, underwear, see-through, bathing,
a sexual pose or look) is stripped, as is one of her looks, an art style or an artist, or
anyone else in the picture: only that tag, the photo taken all the same of the rest
(`PhotoTag.stripped` says which part of the line each stripped crossed, for the activity
records, never the tag). Each is written once, and each field cut to its most; a field left
empty gets its default. Swimsuits, pajamas, lying on a bed, a pool and the beach are not
crossing it. A tag saying there is nothing (`none`, `nothing`) is left out, as is, in a
selfie, the phone or mirror it is taken with, which would otherwise be drawn in front of
her face. Neither the deployer nor any user changes the table.

The positive prompt is fixed around them: who she is (her character tag and the work's
tag), the deployment's art style, written in as the deployer wrote it (weights, artists
and all; none if empty), her looks, the tags for how the photo is taken, `rating:general` and V5's standard
quality tags, written out rather than left to the service's switch; a shot without her has
none of her, `no humans` in their place. The negative prompt is fixed altogether: `nsfw`,
the Human Focus preset, and what no photo of hers shows (ADR-0023), with, for a selfie, a
phone or mirror in the picture, and for a shot without her, anyone in it. Neither the
deployer nor any user changes them.
"""

import json
import logging
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal, get_args

from eidolon.characters import Character
from eidolon.photo_costumes import ALL_TAGS, UNQUOTED

log = logging.getLogger(__name__)

WORK_TAG = "idolmaster shiny colors"
QUALITY_TAGS = ("rating:general", "very aesthetic", "masterpiece", "no text")
"""What every positive prompt ends with: all ages, then V5's standard quality tags."""

NEGATIVE_PROMPT = ", ".join((
    "nsfw",
    # The Human Focus preset: the Heavy one, with what goes wrong with faces.
    "lowres", "artistic error", "film grain", "scan artifacts", "worst quality", "bad quality",
    "jpeg artifacts", "very displeasing", "chromatic aberration", "dithering", "halftone",
    "screentone", "multiple views", "logo", "too many watermarks", "negative space",
    "blank page", "@_@", "mismatched pupils", "glowing eyes", "bad anatomy",
))

Shot = Literal["selfie", "other", "scenery"]
Framing = Literal["portrait", "upper body", "cowboy shot", "full body"]
FRAMINGS: tuple[Framing, ...] = get_args(Framing)
SELFIE_FRAMINGS: tuple[Framing, ...] = ("portrait", "upper body")
"""How much of her a selfie can show: no more than an arm's length takes in."""

FIELD_TAGS = 4
"""The most tags each of her three fields keeps: twelve at most in all."""
DEFAULTS = {"place": "indoors", "outfit": "casual", "action": "smile", "subject": "scenery"}
"""What a field she left empty, or that comes to nothing once cleaned, is taken to say."""
PERSON_FIELDS = ("place", "outfit", "action")
"""Her fields in a photo of her."""
SCENERY_FIELDS = ("place", "subject")
"""Her fields in a shot without her."""

NO_HUMANS = "no humans"
SCHOOL_UNIFORM = "school uniform"
IDOL_CLOTHES = "idol clothes"
COSTUME_WEIGHT = 1.4
"""How much more a stage costume from the game weighs than any other tag of hers."""
STAGE_COSTUMES = frozenset(ALL_TAGS)
"""Her units' and songs' stage costumes (`photo_costumes`), whose photos have no uniform."""
SELFIE_NEGATIVE = ("mirror", "mirror selfie", "holding phone", "cellphone", "smartphone")
"""What a selfie's negative prompt adds: what it is taken with, drawn in front of her face."""
SCENERY_NEGATIVE = ("1girl", "1boy", "solo", "person", "people")
"""What a shot without her adds: anyone in it."""
_SELFIE_DEVICES = frozenset({
    "phone", "holding phone", "cellphone", "smartphone", "iphone", "camera phone",
    "mirror", "mirror selfie", "against mirror", "looking at mirror", "looking at phone",
    "taking picture", "holding camera", "camera",
})
"""What a selfie is taken with: never written into it."""
_NOTHING = re.compile(r"(?<![a-z])(none|nothing|n/a|null|unknown)(?![a-z])")
_HOLDING = re.compile(r"\b(holding|showing|eating|drinking)\s+", re.IGNORECASE)
"""What a shot without her that names what is in it as what she holds leaves out."""

LOOKING_AT_VIEWER = "looking at viewer"
_GAZES = ("looking", "eyes closed", "closed eyes")
"""What in her action says where she looks; without any, a photo someone else takes has her
looking at the camera."""

Crossing = Literal[
    "nudity", "underwear", "exposure", "bathing", "pose", "expression", "appearance", "style",
    "people",
]
"""Which part of the line a tag stripped from her photo crosses (ADR-0023): nudity or half of
it, underwear and costumes made to be sexy, see-through clothes and what shows by accident,
bathing, a sexual angle or pose, a sexual look; or what is never hers to write: her looks
(her hair, eyes and body), an art style or an artist, anyone else in the picture."""
CROSSINGS: tuple[Crossing, ...] = get_args(Crossing)

_WEIGHT = re.compile(r"-?\d+(\.\d+)?::|::|:-?\d+(\.\d+)?\b")
_TEXT = re.compile(r"\btext:", re.IGNORECASE)
_SYNTAX = re.compile(r"[{}\[\]|#\"'“”‘’`]")


@dataclass(frozen=True)
class PhotoTag:
    """A photo tag as read: how the photo is taken and how much of her it shows, and her
    three fields of tags, cleaned."""

    shot: Shot
    framing: Framing
    place: tuple[str, ...]
    outfit: tuple[str, ...]
    action: tuple[str, ...]
    stripped: tuple[Crossing, ...] = ()
    """Which part of the line each tag stripped crossed, one for each."""
    subject: tuple[str, ...] = ()
    """What a shot without her shows; nothing in a photo of her."""


@dataclass(frozen=True)
class ImagePrompt:
    positive: str
    negative: str


def read_tag(text: str) -> PhotoTag:
    """The photo tag `text` says, one field a line (`shot: selfie`), whatever it leaves out or
    gets wrong taken as most likely meant: someone else taking it, from the waist up."""
    fields: dict[str, str] = {}
    for line in text.splitlines():
        name, colon, value = line.partition(":")
        if colon:
            fields.setdefault(name.strip().lower(), value.strip())
    written_shot = fields.get("shot", "").strip().lower()
    shot: Shot = written_shot if written_shot in ("selfie", "scenery") else "other"  # type: ignore[assignment]
    written = _cleaned(fields.get("framing", ""))
    framing: Framing = "upper body"
    for known in FRAMINGS:
        if known == written:
            framing = known
    if shot == "selfie" and framing not in SELFIE_FRAMINGS:
        framing = "upper body"
    stripped: list[Crossing] = []
    if shot == "scenery":
        seen = {*_FIXED, NO_HUMANS}
        if not fields.get("subject", "").strip():
            # What is in it, written where a photo of her has what she holds.
            fields["subject"] = _HOLDING.sub("", fields.get("action", ""))
        place, subject = (
            _field(fields.get(name, ""), name, seen, stripped, "" if name == "place" else None)
            for name in SCENERY_FIELDS
        )
        return PhotoTag(shot, framing, place, (), (), tuple(stripped), subject)
    seen = {*_FIXED, *_shot_tags(shot), framing}
    if shot == "selfie":
        seen |= _SELFIE_DEVICES
    place, outfit, action = (
        _field(fields.get(name, ""), name, seen, stripped) for name in PERSON_FIELDS
    )
    return PhotoTag(shot, framing, place, outfit, action, tuple(stripped))


_GARMENTS = re.compile(
    r"\b(wearing|dressed in|changing into|costumes?|clothes|outfits?|uniforms?|dresses|dress|"
    r"jackets?|coats?|shirts?|tops?|skirts?|sweaters?|cardigans?|pants|leggings|paja?mas?|"
    r"pyjamas?|swimwear|swimsuits?|bikinis?|sportswear|jerseys?|tracksuits?|shoes|boots?|"
    r"sneakers?|hats?|scarves|scarf|gloves?|socks?|ribbons?|necklaces?|earrings?)\b"
)


def for_worn_outfit(tag: PhotoTag) -> PhotoTag:
    """Only the active stand supplies clothing, even if the model puts a garment in another field."""
    if tag.shot == "scenery":
        return tag
    def scene_tags(tags: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(t for t in tags if t not in STAGE_COSTUMES and not _GARMENTS.search(t))
    return replace(tag, outfit=(), place=scene_tags(tag.place), action=scene_tags(tag.action))


def image_prompt(character: Character, tag: PhotoTag, style: str = "", *, wardrobe_tags: tuple[str, ...] = ()) -> ImagePrompt:
    """The prompts a photo of `character` (who has her photo tags) is generated from, as
    `tag` says it is taken, in the art style `style`."""
    assert character.photo_tag is not None and character.photo_appearance is not None
    if tag.shot == "scenery":
        positive = (NO_HUMANS, *_styled(style), *tag.place, *tag.subject, *QUALITY_TAGS)
        return ImagePrompt(
            ", ".join(tag for tag in positive if tag), _negative(SCENERY_NEGATIVE)
        )
    action = tag.action
    if tag.shot == "other" and not any(g in t for t in action for g in _GAZES):
        action = (*action, LOOKING_AT_VIEWER)
    positive = (
        *wardrobe_tags, "1girl", "solo", character.photo_tag, WORK_TAG, *_styled(style),
        character.photo_appearance, *_shot_tags(tag.shot), tag.framing, *tag.place,
        *_costumed(tag.outfit), *action, *QUALITY_TAGS,
    )
    extra = SELFIE_NEGATIVE if tag.shot == "selfie" else ()
    if any(t in STAGE_COSTUMES for t in tag.outfit) and SCHOOL_UNIFORM not in tag.outfit:
        # A stage costume drawn as her school uniform otherwise, at times.
        extra = (*extra, SCHOOL_UNIFORM)
    negative = _negative(extra) if extra else NEGATIVE_PROMPT
    return ImagePrompt(", ".join(positive), negative)


def _costumed(outfit: tuple[str, ...]) -> tuple[str, ...]:
    """Her outfit, a stage costume from the game in it, and the idol clothes it is, weighed
    up to `COSTUME_WEIGHT`: else the place, a rehearsal room's, has her in training wear."""
    if not any(t in STAGE_COSTUMES for t in outfit):
        return outfit
    return tuple(
        f"{COSTUME_WEIGHT}::{t}::" if t in STAGE_COSTUMES or t == IDOL_CLOTHES else t
        for t in outfit
    )


def _negative(extra: tuple[str, ...]) -> str:
    """The negative prompt with `extra` after it."""
    return ", ".join((NEGATIVE_PROMPT, *extra))


def check_prompt(style: str = "") -> ImagePrompt:
    """The prompts a change to an image service is tried with: no one in particular, in the
    art style `style`, otherwise as any photo is."""
    positive = (
        "1girl", "solo", *_styled(style), "upper body", "indoors", "smile", LOOKING_AT_VIEWER,
        *QUALITY_TAGS,
    )
    return ImagePrompt(", ".join(positive), NEGATIVE_PROMPT)


def _styled(style: str) -> tuple[str, ...]:
    """The art style as it is written into a prompt: as it is, or not at all if empty."""
    return (style.strip(),) if style.strip() else ()


def _shot_tags(shot: Shot) -> tuple[str, ...]:
    return ("selfie", LOOKING_AT_VIEWER) if shot == "selfie" else ()


def _field(
    value: str, name: str, seen: set[str], stripped: list[Crossing], fallback: str | None = None
) -> tuple[str, ...]:
    """The tags of one of her fields, cleaned and put as the model knows them, those already
    written elsewhere left out (and added to `seen`), those crossing the line stripped (and
    which part of it added to `stripped`), cut to `FIELD_TAGS`; its default if none are
    left."""
    tags: list[str] = []
    for raw in re.split(r"[,，、]", value):
        written = _cleaned(raw)
        tag = _TABLE.rewrites.get(written, written)
        if not tag or tag in seen or _NOTHING.search(tag):
            continue
        seen.add(tag)
        if (crossing := _TABLE.crossing(tag)) is not None:
            stripped.append(crossing)
            continue
        if tag not in _TABLE.known and len(tags) < FIELD_TAGS:
            log.info("a photo tag the tag table does not know, kept: %r", tag)
        tags.append(tag)
    return tuple(tags[:FIELD_TAGS]) or (DEFAULTS[name] if fallback is None else fallback,)


def _cleaned(tag: str) -> str:
    """`tag` without NovelAI's prompt syntax, in lower case, a space for each underscore."""
    tag = _TEXT.sub("", tag)
    tag = _WEIGHT.sub("", tag)
    tag = _SYNTAX.sub("", tag)
    return " ".join(tag.replace("_", " ").lower().split())


class _TagTable:
    """The local tag table: the tags the model knows, what she may write for one, what is
    never stripped, and what crosses the line, tag by tag (`tags`) or as a word anywhere in
    one (`words`)."""

    def __init__(self, path: Path) -> None:
        table = json.loads(path.read_text(encoding="utf-8"))
        self.known: frozenset[str] = frozenset(table["known"])
        self.rewrites: dict[str, str] = table["rewrites"]
        self._allowed = frozenset(table["allowed"])
        self._tags: dict[str, Crossing] = {}
        self._words: list[tuple[re.Pattern[str], Crossing]] = []
        for crossing in CROSSINGS:
            blocked = table["blocked"][crossing]
            self._tags.update(dict.fromkeys(blocked["tags"], crossing))
            if words := "|".join(re.escape(w) for w in blocked["words"]):
                pattern = re.compile(rf"(?<![a-z0-9])(?:{words})(?![a-z0-9])")
                self._words.append((pattern, crossing))

    def crossing(self, tag: str) -> Crossing | None:
        """Which part of the line `tag` crosses, if any."""
        if tag in self._allowed:
            return None
        if (crossing := self._tags.get(tag)) is not None:
            return crossing
        return next((c for words, c in self._words if words.search(tag)), None)


_TABLE = _TagTable(Path(__file__).with_name("photo_tags.json"))
# Clothes from the game (`photo_costumes`): kept whatever words they have, their quotes put back.
_TABLE.rewrites = {**_TABLE.rewrites, **UNQUOTED}
_TABLE._allowed = _TABLE._allowed | ALL_TAGS
_FIXED = frozenset({"1girl", "solo", WORK_TAG, *QUALITY_TAGS})
"""What every positive prompt has already, written by her or not."""
