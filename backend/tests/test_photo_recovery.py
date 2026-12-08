import asyncio
import json

import pytest

from eidolon.photo_prompt import read_tag
from eidolon.photo_recovery import recover_photo_tag
from eidolon.photos import CAN_SEND_WORN
from eidolon.reply_format import Segment


ASK = "方便给我发一张你此刻的自拍吗？想看看你现在的样子。"
TAG = "shot: selfie\nframing: upper body\nplace: backstage\noutfit: current stand\naction: smile"


class Model:
    def __init__(self, answer="{}"):
        self.answer = answer
        self.calls = 0

    async def stream(self, messages):
        self.calls += 1
        yield self.answer[:3]
        yield self.answer[3:]


def recover(model, line, request=ASK, scene="stage", context="此刻在侧台"):
    return asyncio.run(recover_photo_tag(model, request, [Segment(zh=line)], context, CAN_SEND_WORN, scene))


def test_observed_handover_reuses_the_actual_scene_without_another_call():
    model = Model()
    tag = recover(model, "……呵呵，好吧。那么，给。")
    assert read_tag(tag).shot == "selfie" and read_tag(tag).place == ("backstage",)
    assert model.calls == 0


@pytest.mark.parametrize("reply", ["现在不方便发，改天吧。", "可以哦，稍微等一下。", "今は無理、また今度ね。",
                                  "那张合照很好看，我也很喜欢。"])
def test_decline_or_defer_never_calls_a_model_or_starts_a_picture(reply):
    model = Model()
    assert recover(model, reply) is None and model.calls == 0


def test_recovery_requires_evidence_in_her_own_reply_and_valid_fields():
    words = "相机里刚拍的这一张，现在传过去喽。"
    model = Model(json.dumps({"evidence":"现在传过去喽", "tag":TAG}, ensure_ascii=False))
    specific = "请发一张拿着麦克风的自拍。"
    assert recover(model, words, request=specific) == TAG and model.calls == 1
    for bad in ["{}", "not JSON", json.dumps({"evidence":"不是她说的", "tag":TAG}),
                json.dumps({"evidence":words, "tag":"shot: selfie"}),
                json.dumps({"evidence":words, "tag":TAG+"<photo>"})]:
        assert recover(Model(bad), words, request=specific) is None


def test_personal_photo_recovery_does_not_override_a_requested_scenery_shot():
    words = "那就给你看我窗外的雪景啦。"
    landscape = "shot: scenery\nplace: outdoors\nsubject: snow"
    model = Model(json.dumps({"evidence":"窗外的雪景", "tag":landscape}, ensure_ascii=False))
    tag = recover(model, words, request="发一张窗外的雪景给我好吗？", scene="cold", context="此刻正在下雪")
    assert read_tag(tag).shot == "scenery" and model.calls == 1


def test_model_failure_keeps_the_original_turn():
    class Unavailable:
        async def stream(self, messages):
            raise OSError("unavailable")
            yield
    assert recover(Unavailable(), "我这就传过去。", request="请发一张拿着麦克风的自拍。") is None
