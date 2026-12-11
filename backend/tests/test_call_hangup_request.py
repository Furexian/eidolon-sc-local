import asyncio

import pytest

from eidolon import engine
from eidolon.affinity_judge import ModelAffinityJudge
from eidolon.hangup_judge import HANG_UP, HANG_UP_THRESHOLD, QUESTIONS, read_asked
from eidolon.judge import JudgeError
from eidolon.reply_format import ActionTags


class _Character:
    id = "rinze"
    name = "杜野凛世"


class _JudgeModel:
    """Answers the hang-up question as told, remembering what it was asked."""

    def __init__(self, answers):
        self.answers = answers
        self.asked = []

    async def ask(self, state, questions):
        self.asked.append((state, questions))
        if isinstance(self.answers, Exception):
            raise self.answers
        return self.answers


def test_the_judge_model_decides_at_its_threshold():
    assert read_asked({HANG_UP: {"noul": HANG_UP_THRESHOLD}})
    assert not read_asked({HANG_UP: {"noul": HANG_UP_THRESHOLD - 0.01}})
    with pytest.raises(JudgeError):
        read_asked({})


@pytest.mark.asyncio
async def test_the_affinity_judge_asks_only_the_hang_up_question():
    model = _JudgeModel({HANG_UP: {"noul": 0.9}})
    judge = ModelAffinityJudge(model, thresholds=None)
    assert await judge.asks_to_hang_up(_Character(), [], "挂了吧")
    [(state, questions)] = model.asked
    assert questions == QUESTIONS
    assert "挂了吧" in state.values()


@pytest.mark.asyncio
async def test_an_unreadable_answer_leaves_the_call_up():
    judge = ModelAffinityJudge(_JudgeModel({"other": {}}), thresholds=None)
    assert not await judge.asks_to_hang_up(_Character(), [], "挂了吧")


@pytest.mark.asyncio
async def test_a_judge_that_fails_or_is_slow_leaves_the_call_up():
    failing = ModelAffinityJudge(_JudgeModel(JudgeError("down")), thresholds=None)
    assert not await engine._asks_to_hang_up(failing, _Character(), [], "挂了吧")

    never: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
    assert not await engine._answered(never, 0.01)
    done: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
    done.set_result(True)
    assert await engine._answered(done, 0.01)


def test_the_regex_fallback_is_gone():
    # 「我考试挂了」「你刚才怎么挂了」这类话不再由关键词直接判成要挂电话。
    assert not hasattr(engine, "asked_to_hang_up")


def test_written_tags_are_understood_however_they_are_written():
    for raw, hangup, call in (
        ("<hangup/>……", True, False),
        ("<hangup />……", True, False),
        ("＜hangup/＞……", True, False),
        ("<hangup>……", True, False),
        ("<HANG UP/>……", True, False),
        ("<call/>喂", False, True),
    ):
        tags = ActionTags()
        rest = tags.feed(raw) + tags.finish()
        assert tags.hangup is hangup, raw
        assert tags.call is call, raw
        assert "<" not in rest and "＜" not in rest, raw


def test_a_tag_split_across_chunks_is_held_back_however_it_is_written():
    for parts in (
        ["<hang", "up/>你好"],
        ["<HANG", "UP/>你好"],
        ["< hang", "up />你好"],
        ["＜Hang", "-up/＞你好"],
        ["<", "call/>你好"],
    ):
        tags = ActionTags()
        out = "".join(tags.feed(p) for p in parts) + tags.finish()
        assert out == "你好", parts
        assert tags.hangup or tags.call, parts


def test_other_tags_and_text_are_not_held_back():
    tags = ActionTags()
    assert tags.feed("<ja>はい</ja><zh>好") == "<ja>はい</ja><zh>好"
    assert tags.feed("</zh>") == "</zh>"
    assert tags.feed("a < b") == "a < b"
    assert not tags.hangup and not tags.call
