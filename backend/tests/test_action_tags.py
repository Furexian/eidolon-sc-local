from eidolon.reply_format import ActionTags


def test_action_tags_are_stripped_and_remembered():
    tags = ActionTags()
    assert tags.feed("<call/>") == ""
    assert tags.call and not tags.hangup
    out = tags.feed("<ja>hi</ja>")
    assert "<call/>" not in out and "hi" in out


def test_a_tag_split_across_chunks_is_held_back():
    tags = ActionTags()
    first = tags.feed("hello <cal")
    assert first == "hello "
    second = tags.feed("l/> world")
    assert tags.call
    assert second == " world"


def test_hangup_tag():
    tags = ActionTags()
    tags.feed("bye <hangup/>")
    assert tags.hangup and not tags.call
    assert "hangup" not in tags.finish()


def test_the_call_hint_is_not_in_the_shared_format():
    from eidolon.reply_format import CALL_HINT, DIRECTED_FORMAT_INSTRUCTIONS, FORMAT_INSTRUCTIONS

    assert "<call/>" in CALL_HINT
    assert "<call/>" not in FORMAT_INSTRUCTIONS
    assert "<call/>" not in DIRECTED_FORMAT_INSTRUCTIONS
