"""The clothes from the game the image model knows by name (GLOSSARY.md「照片」): what she is
told she may write in her photo tag's `outfit`, before clothes of her own making, where the
scene suits them.

The image model knows no card's clothes by name: the Danbooru tags it learned from have none
for this game but a unit's stage costumes (`noctchill (idolmaster)` and the like, drawn as
that unit's costume with her character tag), a song's (`clear marine calm (idolmaster)`),
and, with her character tag, her own school's uniform (`school uniform`). Each is checked by
generating it: the unit tags draw a costume in that unit's colours and style, each girl's
`school uniform` her own school's. SHHis has no tag; `idol clothes` alone draws theirs.

A girl of school age (18 or younger) has her uniform; a girl in a unit, its stage costume;
the office's clerk, nothing.
"""

from dataclasses import dataclass

from eidolon.characters import Character


@dataclass(frozen=True)
class Costume:
    tags: str
    """What she writes for it, as English tags."""
    said: str
    """What it is and when she wears it, in Chinese, as she is told."""


UNITS: dict[str, tuple[str, ...]] = {
    "illumination stars (idolmaster)": ("mano", "hiori", "meguru"),
    "l'antica (idolmaster)": ("kogane", "mamimi", "sakuya", "yuika", "kiriko"),
    "houkago climax girls (idolmaster)": ("kaho", "chiyoko", "juri", "rinze", "natsuha"),
    "alstroemeria (idolmaster)": ("amana", "tenka", "chiyuki"),
    "straylight (idolmaster)": ("asahi", "fuyuko", "mei"),
    "noctchill (idolmaster)": ("toru", "madoka", "koito", "hinana"),
    "cometik (idolmaster)": ("luca", "hana", "haruki"),
}
"""Each unit's tag, drawn as its stage costume, and its members."""

UNTAGGED_UNIT_MEMBERS = ("nichika", "mikoto")
"""SHHis: no tag; `idol clothes` alone draws their costume."""

SONGS: dict[str, tuple[Costume, ...]] = {
    "noctchill (idolmaster)": (
        Costume("clear marine calm (idolmaster)", "《Clear Marine Calm》的演出服，浅蓝白色、清爽的夏日风格"),
    ),
}
"""A unit's songs whose costumes the model knows, by the unit's tag."""

SCHOOL_AGE = 18
"""The oldest she can be and still go to school in a uniform."""

ALL_TAGS: frozenset[str] = frozenset(
    {*UNITS, *(c.tags for songs in SONGS.values() for c in songs)}
)
"""Every costume tag: never stripped, whatever words it has (`girls`)."""

UNQUOTED: dict[str, str] = {tag.replace("'", ""): tag for tag in ALL_TAGS if "'" in tag}
"""A costume tag as it is once its quotes are cleaned out, and as it is."""


def costumes_of(character: Character) -> tuple[Costume, ...]:
    """The clothes from the game `character` may write, most likely worn first."""
    found: list[Costume] = []
    if character.age is not None and character.age <= SCHOOL_AGE:
        found.append(Costume("school uniform", "你学校的制服，上学、放学、在学校时穿"))
    for unit, members in UNITS.items():
        if character.id in members:
            found.append(Costume(f"{unit}, idol clothes", "你们组合的演出服，舞台、后台、彩排、拍宣传照时穿"))
            found.extend(SONGS.get(unit, ()))
    if character.id in UNTAGGED_UNIT_MEMBERS:
        found.append(Costume("idol clothes", "你们组合的演出服，舞台、后台、彩排、拍宣传照时穿"))
    return tuple(found)


def costumes_said(character: Character) -> str | None:
    """What she is told, with the photo rules, of the clothes from the game she may write;
    None if she has none."""
    costumes = costumes_of(character)
    if not costumes:
        return None
    listed = "；".join(f"`{c.tags}`（{c.said}）" for c in costumes)
    return (
        "游戏里你有的衣服，场合合适时 outfit 优先原样写这些 tag，照片会画成游戏里的样子；"
        f"场合不合适时再自己搭配：{listed}。"
    )
