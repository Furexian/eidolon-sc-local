"""Shots without her, selfies without what they are taken with, and the judge and her
instructions told how close she and the user are."""

from eidolon.affinity_judge import LEVEL, OUT_OF_LINE, QUESTIONS, affinity_questions
from eidolon.photo_prompt import NEGATIVE_PROMPT, read_tag
from eidolon.photos import CAN_SEND, CLOSENESS, Eligibility, photo_turn


def test_a_scenery_shot_has_only_what_she_says_is_in_it():
    tag = read_tag("shot: scenery\nplace: window, night\nsubject: night sky, moon, 1girl, 1boy")
    assert tag.shot == "scenery"
    assert (tag.place, tag.subject, tag.outfit, tag.action) == (
        ("window", "night"), ("night sky", "moon"), (), (),
    )
    assert tag.stripped == ("people",)


def test_a_scenery_shot_with_nothing_said_is_of_the_scenery():
    assert read_tag("shot: scenery").subject == ("scenery",)


def test_a_scenery_shot_naming_what_she_holds_is_of_that():
    tag = read_tag("shot: scenery\nplace: kitchen\noutfit: sweater\naction: holding bowl, udon")
    assert (tag.subject, tag.outfit) == (("bowl", "udon"), ())


def test_a_selfie_drops_the_phone_and_mirror_and_nothing_is_left_out():
    tag = read_tag(
        "shot: selfie\noutfit: none visible\naction: holding phone, mirror, smile"
    )
    assert tag.outfit == ("casual",)
    assert tag.action == ("smile",)


def test_the_judge_is_told_how_close_they_are_only_where_known():
    assert affinity_questions() is QUESTIONS
    told = affinity_questions(tier="intimate")
    for key in (LEVEL, OUT_OF_LINE):
        assert "非常亲密" in told[key]["instructions"]
        assert "非常亲密" not in QUESTIONS[key]["instructions"]


def test_she_is_told_how_close_they_are_with_the_photo_rules():
    turn = photo_turn(True, "close", Eligibility())
    assert turn is not None and turn.prompt == f"{CAN_SEND}\n- {CLOSENESS['close']}"
    unaffected = photo_turn(True, None, Eligibility())
    assert unaffected is not None and unaffected.prompt == CAN_SEND
    assert NEGATIVE_PROMPT.startswith("nsfw")


def test_she_is_told_the_clothes_from_the_game_she_has():
    from pathlib import Path

    from eidolon.characters import load_characters
    from eidolon.photo_costumes import costumes_of

    characters = load_characters(Path(__file__).parents[2] / "characters" / "characters.toml")
    assert [c.tags for c in costumes_of(characters["toru"])] == [
        "school uniform", "noctchill (idolmaster), idol clothes", "clear marine calm (idolmaster)",
    ]
    assert [c.tags for c in costumes_of(characters["chiyuki"])] == [
        "alstroemeria (idolmaster), idol clothes",
    ]
    assert costumes_of(characters["hazuki"]) == ()
    turn = photo_turn(True, "intimate", Eligibility(), characters["kogane"])
    assert turn is not None and "l'antica (idolmaster), idol clothes" in turn.prompt


def test_clothes_from_the_game_are_kept_whatever_their_words():
    tag = read_tag(
        "shot: other\noutfit: l'antica (idolmaster), houkago climax girls (idolmaster)"
    )
    assert tag.outfit == ("l'antica (idolmaster)", "houkago climax girls (idolmaster)")
    assert tag.stripped == ()


def test_a_minor_is_never_readier_for_what_is_sexy():
    from pathlib import Path

    from eidolon.characters import load_characters
    from eidolon.photos import MINOR_CLOSENESS

    characters = load_characters(Path(__file__).parents[2] / "characters" / "characters.toml")
    for minor in ("koito", "kaho", "asahi"):
        turn = photo_turn(True, "intimate", Eligibility(), characters[minor])
        assert turn is not None and MINOR_CLOSENESS["intimate"] in turn.prompt
        told = affinity_questions(tier="intimate", age=characters[minor].age)
        assert "未成年" in told[OUT_OF_LINE]["instructions"]
    turn = photo_turn(True, "intimate", Eligibility(), characters["chiyuki"])
    assert turn is not None and CLOSENESS["intimate"] in turn.prompt
    assert "未成年" not in affinity_questions(tier="intimate", age=23)[OUT_OF_LINE]["instructions"]


def test_in_the_closest_tier_asking_a_grown_up_for_any_photo_costs_nothing():
    from pathlib import Path

    from eidolon.affinity import Judged
    from eidolon.characters import load_characters
    from eidolon.engine import _photo_forgiven

    characters = load_characters(Path(__file__).parents[2] / "characters" / "characters.toml")
    rude = Judged(1, out_of_line=True)
    assert _photo_forgiven(rude, True, "intimate", characters["chiyuki"]) == Judged(2)
    in_her_days = Judged(1, days="period", considerate=0)
    assert _photo_forgiven(in_her_days, True, "intimate", characters["chiyuki"]) == Judged(2, days="period")
    assert _photo_forgiven(rude, True, "intimate", characters["koito"]) == rude
    assert _photo_forgiven(rude, True, "close", characters["chiyuki"]) == rude
    assert _photo_forgiven(rude, False, "intimate", characters["chiyuki"]) == rude


def test_a_stage_costume_weighs_more_and_keeps_her_school_uniform_out():
    from pathlib import Path

    from eidolon.characters import load_characters
    from eidolon.photo_prompt import image_prompt

    characters = load_characters(Path(__file__).parents[2] / "characters" / "characters.toml")
    prompt = image_prompt(
        characters["mei"], read_tag("shot: other\noutfit: straylight (idolmaster), idol clothes")
    )
    assert "1.4::straylight (idolmaster)::, 1.4::idol clothes::" in prompt.positive
    assert prompt.negative.endswith(", school uniform")
    plain = image_prompt(characters["mei"], read_tag("shot: other\noutfit: idol clothes"))
    assert "::" not in plain.positive and plain.negative == NEGATIVE_PROMPT
