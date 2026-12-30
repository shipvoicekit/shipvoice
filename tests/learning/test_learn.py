"""learn() on made-up calls with a stand-in model."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("livekit.agents")

from shipvoice.learning import LeftOut, Quote, Suggestion, learn, quoted
from shipvoice.redact import Turn
from tests.learning.fakes import Replies

CALL = [
    Turn("caller", "Hi, is there parking near your office?"),
    Turn("agent", "Let me get someone who knows."),
    Turn(
        "teammate",
        "Hi John, yes, there's free parking behind the building, use the Bay Street entrance.",
    ),
    Turn("caller", "And can you move my booking to Friday?"),
    Turn("teammate", "Sure, I've moved you to Friday at ten."),
    Turn("caller", "What are your hours?"),
    Turn("teammate", "We're open nine to five."),
]


LEFT_OUT = {
    "known": {"in_instructions": True},
    "one_time": {"private": True},
    "out_of_scope": {"in_scope": False},
}


def row(q, **facts):
    return {
        "question": q["question"],
        "same_as": q.get("same_as"),
        "in_scope": True,
        "in_instructions": False,
        "private": False,
        "exception": False,
        **facts,
    }


def reply(found=(), left_out=(), unanswered=()):
    """What the model says about each question of a call."""
    rows = [row(q, answered=False, quote=q["quote"], answer="") for q in unanswered]
    rows += [
        row(q, answered=True, answer_quote=q["quote"], answer=q["answer"])
        for q in found
    ]
    rows += [
        row(q, answered=True, answer="Yes.", **LEFT_OUT[q["reason"]]) for q in left_out
    ]
    return "```json\n" + json.dumps({"questions": rows}) + "\n```"


async def test_a_call_nobody_spoke_on_costs_no_model_call():
    model = Replies()
    learned = await learn([Turn("agent", "Hello?"), Turn("caller", " ")], llm=model)
    assert learned.new == [] and model.seen == []


async def test_a_question_a_teammate_answered_becomes_a_suggestion_with_their_words():
    model = Replies(
        reply(
            found=[
                {
                    "question": "Is there parking near the office?",
                    "answer": "Yes, free parking behind the building. Use the Bay Street entrance.",
                    "quote": "there's free parking behind the building, use the Bay Street entrance",
                    "same_as": None,
                }
            ],
            left_out=[
                {"question": "Can my booking move to Friday?", "reason": "one_time"},
                {"question": "What are your hours?", "reason": "known"},
            ],
        )
    )
    learned = await learn(
        CALL, llm=model, known="We are open nine to five.", call="AJ_1"
    )
    assert learned.new == [
        Suggestion(
            "Is there parking near the office?",
            "Yes, free parking behind the building. Use the Bay Street entrance.",
            (
                Quote(
                    "there's free parking behind the building, use the Bay Street entrance",
                    "AJ_1",
                ),
            ),
        )
    ]
    assert learned.left_out == [
        LeftOut("Can my booking move to Friday?", "one_time"),
        LeftOut("What are your hours?", "known"),
    ]
    sent = model.seen[0]
    assert "We are open nine to five." in sent and "teammate: Hi John" in sent


async def test_a_quote_the_teammate_never_said_is_left_out():
    model = Replies(
        reply(
            found=[
                {
                    "question": "Do you validate parking?",
                    "answer": "Yes, we validate.",
                    "quote": "we validate parking",
                    "same_as": None,
                }
            ]
        )
    )
    learned = await learn(CALL, llm=model)
    assert learned.new == []
    assert learned.left_out == [LeftOut("Do you validate parking?", "no_quote")]


async def test_words_only_the_caller_said_do_not_count_as_a_quote():
    assert quoted("is there parking near your office", CALL) is None
    assert quoted("", CALL) is None


async def test_the_quote_kept_is_the_teammates_own_words_not_the_models():
    assert (
        quoted("Free parking, behind the BUILDING", CALL)
        == "free parking behind the building"
    )
    money = [Turn("teammate", "Our fee? It's $1,500.50, not $15.")]
    assert quoted("it s 1 500 50 not 15", money) == "It's $1,500.50, not $15"


async def test_a_question_heard_before_adds_a_quote_to_that_suggestion():
    earlier = Suggestion(
        "Is there parking?",
        "Yes, behind the building.",
        (Quote("parking out back", "AJ_0"),),
        id="7",
    )
    model = Replies(
        reply(
            found=[
                {
                    "question": "Is there parking near the office?",
                    "answer": "Yes.",
                    "quote": "free parking behind the building",
                    "same_as": "7",
                }
            ]
        )
    )
    learned = await learn(CALL, llm=model, past=[earlier], call="AJ_1")
    assert learned.new == []
    bracketed = Replies(
        model_reply := reply(
            found=[
                {
                    "question": "Parking?",
                    "answer": "Yes.",
                    "quote": "free parking",
                    "same_as": "[7]",
                }
            ]
        )
    )
    assert [
        s.id for s in (await learn(CALL, llm=bracketed, past=[earlier])).repeats
    ] == ["7"]
    assert model_reply
    assert learned.repeats == [
        Suggestion(
            "Is there parking?",
            "Yes, behind the building.",
            (
                Quote("parking out back", "AJ_0"),
                Quote("free parking behind the building", "AJ_1"),
            ),
            id="7",
        )
    ]
    assert "[7] Is there parking?" in model.seen[0]


async def test_an_unknown_earlier_id_is_a_new_suggestion():
    model = Replies(
        reply(
            found=[
                {
                    "question": "Hours?",
                    "answer": "Nine to five.",
                    "quote": "nine to five",
                    "same_as": "99",
                }
            ]
        )
    )
    learned = await learn(CALL, llm=model)
    assert [s.question for s in learned.new] == ["Hours?"]


async def test_an_answer_with_a_mask_needs_a_person():
    masked = [
        Turn("caller", "Where are you?"),
        Turn("teammate", "We're at [ADDRESS], second floor."),
    ]
    model = Replies(
        reply(
            found=[
                {
                    "question": "Where is the office?",
                    "answer": "At [ADDRESS], second floor.",
                    "quote": "at [ADDRESS], second floor",
                    "same_as": None,
                }
            ]
        )
    )
    learned = await learn(masked, llm=model)
    assert learned.new[0].needs_person


@pytest.mark.parametrize("reason", ["known", "one_time", "out_of_scope"])
async def test_a_question_nobody_answered_can_be_left_out_too(reason):
    asked = row(PARKING, answered=False, quote=PARKING["quote"])
    model = Replies(json.dumps({"questions": [{**asked, **LEFT_OUT[reason]}]}))
    learned = await learn(ALONE, llm=model)
    assert learned.new == []
    assert learned.left_out == [LeftOut("Is there parking?", reason)]


async def test_a_favour_for_one_caller_is_left_out():
    asked = row(
        PARKING,
        answered=True,
        answer="Free.",
        answer_quote="there's free parking",
        exception=True,
    )
    learned = await learn(CALL, llm=Replies(json.dumps({"questions": [asked]})))
    assert learned.new == []
    assert learned.left_out == [LeftOut("Is there parking?", "one_time")]


@pytest.mark.parametrize("said", ["I'm not sure", ""])
async def test_a_question_the_agent_answered_is_not_kept(said):
    asked = row(PARKING, answered=True, quote=PARKING["quote"], answer_quote=said)
    learned = await learn(ALONE, llm=Replies(json.dumps({"questions": [asked]})))
    assert learned.new == []
    assert learned.left_out == [LeftOut("Is there parking?", "answered")]


async def test_words_the_agent_said_too_are_not_the_teammates_answer():
    turns = [
        Turn("caller", "Is there parking near your office?"),
        Turn("agent", "Yes."),
        Turn("teammate", "Yes, it's Kai here."),
    ]
    asked = row(
        PARKING,
        answered=True,
        quote=PARKING["quote"],
        answer="Yes.",
        answer_quote="Yes.",
    )
    learned = await learn(turns, llm=Replies(json.dumps({"questions": [asked]})))
    assert learned.new == []
    assert learned.left_out == [LeftOut("Is there parking?", "answered")]


async def test_a_teammates_answer_without_their_words_is_left_out_as_no_quote():
    asked = row(PARKING, answered=True, answer="Free.", answer_quote="")
    learned = await learn(CALL, llm=Replies(json.dumps({"questions": [asked]})))
    assert learned.left_out == [LeftOut("Is there parking?", "no_quote")]


async def test_true_and_false_written_as_strings_count():
    found = row(
        PARKING, answered="true", answer="Free.", answer_quote="there's free parking"
    )
    off = {**found, "question": "Who won?", "in_scope": "False"}
    model = Replies(json.dumps({"questions": [found, off]}))
    learned = await learn(CALL, llm=model)
    assert [(s.answer, s.status) for s in learned.new] == [("Free.", "open")]
    assert learned.left_out == [LeftOut("Who won?", "out_of_scope")]


async def test_a_broken_reply_is_asked_for_once_more():
    model = Replies('{"questions": [{\\"', reply(unanswered=[PARKING]))
    learned = await learn(ALONE, llm=model)
    assert [s.question for s in learned.new] == ["Is there parking?"]
    assert len(model.seen) == 2


async def test_a_reply_that_is_never_json_fails_loudly():
    model = Replies("I could not find anything.", "Nothing here.")
    with pytest.raises(ValueError):
        await learn(CALL, llm=model)
    assert len(model.seen) == 2


def test_a_symbol_touching_the_quote_is_kept():
    turns = [Turn("teammate", "It costs $15, or 5% off, call +1 for sales.")]
    assert quoted("costs 15", turns) == "costs $15"
    assert quoted("15", turns) == "$15"
    assert quoted("or 5", turns) == "or 5%"
    assert quoted("call 1", turns) == "call +1"


def test_a_quote_can_run_over_a_teammates_turns_in_a_row():
    # Speech-to-text ended Kai's answer at every sentence.
    turns = [
        Turn("caller", "Is there parking near your office?"),
        Turn("teammate", "Hi, John."),
        Turn("teammate", "This is Kai."),
        Turn("teammate", "Yes."),
        Turn("teammate", "There's free parking behind the building."),
        Turn("teammate", "Use the Bay Street entrance."),
        Turn("caller", "Great, thanks Kai."),
        Turn("teammate", "You're welcome."),
    ]
    quote = "There's free parking behind the building. Use the Bay Street entrance."
    assert quoted(quote, turns) == quote.removesuffix(".")
    assert quoted("Bay Street entrance. You're welcome", turns) is None


ALONE = [
    Turn("caller", "Hi, is there parking near your office?"),
    Turn("agent", "I'm not sure, sorry."),
]
PARKING = {
    "question": "Is there parking?",
    "quote": "is there parking near your office",
    "same_as": None,
}


async def test_a_question_nobody_answered_is_kept_with_the_callers_words():
    model = Replies(reply(unanswered=[PARKING]))
    learned = await learn(ALONE, llm=model, call="AJ_1")
    [s] = learned.new
    assert (s.status, s.answer, s.needs_person) == ("unanswered", "", True)
    assert s.quotes == (Quote("is there parking near your office", "AJ_1", "caller"),)


async def test_a_question_the_caller_never_asked_is_left_out():
    asked = {**PARKING, "quote": "I'm not sure"}  # the agent's words
    learned = await learn(ALONE, llm=Replies(reply(unanswered=[asked])))
    assert learned.new == []
    assert learned.left_out == [LeftOut("Is there parking?", "no_quote")]


async def test_a_teammates_answer_fills_in_a_question_nobody_had_answered():
    past = [Suggestion("Is there parking?", "", id="7", status="unanswered")]
    found = {
        **PARKING,
        "answer": "Free, behind the building.",
        "quote": "free parking behind the building",
        "same_as": "7",
    }
    learned = await learn(CALL, llm=Replies(reply(found=[found])), past=past)
    [s] = learned.repeats
    assert (s.id, s.status, s.answer) == ("7", "open", "Free, behind the building.")


async def test_the_same_question_word_for_word_is_merged_when_the_model_misses_it():
    past = [Suggestion("is there parking?", "", id="7", status="unanswered")]
    learned = await learn(ALONE, llm=Replies(reply(unanswered=[PARKING])), past=past)
    assert learned.new == [] and [s.id for s in learned.repeats] == ["7"]


async def test_lists_the_model_got_wrong_are_ignored():
    for wrong in ('{"questions": "none"}', '{"questions": [1, {}]}', "{}"):
        learned = await learn(ALONE, llm=Replies(wrong))
        assert learned.new == [] and learned.left_out == []


async def test_a_question_both_found_and_unanswered_in_one_reply_is_kept_once_with_its_answer():
    found = {**PARKING, "answer": "Free.", "quote": "free parking"}
    asked = {**PARKING, "question": "is there parking?"}
    model = Replies(reply(found=[found], unanswered=[asked]))
    learned = await learn(CALL, llm=model)
    assert [(s.answer, s.status) for s in learned.new] == [("Free.", "open")]


CHANGED = '{"different": true, "teammate_answer": "It is five dollars."}'
SAME = '{"different": false, "teammate_answer": "Free."}'


def approved(**facts):
    kept = Suggestion("Parking?", "Free, out back.", id="7", status="approved")
    turns = [Turn("caller", "parking?"), Turn("teammate", "it's five dollars now")]
    item = row(
        {"question": "Parking?", "same_as": "7"},
        answered=True,
        answer="Free, out back.",  # as real models do: the old one
        answer_quote="it's five dollars now",
        **facts,
    )
    return kept, turns, json.dumps({"questions": [item]})


# The instructions hold the approved answers, so the model may say it knows it.
@pytest.mark.parametrize("known", [True, False])
async def test_another_answer_to_an_approved_question_is_kept_beside_the_old_one(known):
    kept, turns, found = approved(in_instructions=known)
    model = Replies(found, CHANGED)
    [again] = (await learn(turns, llm=model, past=[kept])).repeats
    assert (again.status, again.answer) == ("approved", "Free, out back.")
    assert again.newer == "It is five dollars." and again.waits
    assert "Free, out back." in model.seen[1] and "five dollars now" in model.seen[1]


async def test_an_approved_answer_said_in_other_words_changes_nothing():
    kept, turns, found = approved()
    model = Replies(found, SAME)
    [again] = (await learn(turns, llm=model, past=[kept])).repeats
    assert again.newer == "" and not again.waits and len(again.quotes) == 1


async def test_a_favour_does_not_change_an_approved_answer():
    kept, turns, found = approved(exception=True)
    model = Replies(found, SAME)
    learned = await learn(turns, llm=model, past=[kept])
    assert learned.left_out == [LeftOut("Parking?", "one_time")]
    assert learned.repeats == []


async def test_one_callers_own_case_is_never_checked_against_an_approved_answer():
    kept, turns, found = approved(private=True)
    model = Replies(found, CHANGED)
    learned = await learn(turns, llm=model, past=[kept])
    assert learned.left_out == [LeftOut("Parking?", "one_time")]
    assert learned.repeats == [] and len(model.seen) == 1


async def test_a_new_price_the_model_takes_for_an_exception_still_comes_back():
    kept, turns, found = approved(exception=True)
    model = Replies(found, CHANGED)
    [again] = (await learn(turns, llm=model, past=[kept])).repeats
    assert again.newer == "It is five dollars."


async def test_a_check_nobody_can_read_goes_to_a_person():
    kept, turns, found = approved()
    model = Replies(found, "They differ, I think.")
    [again] = (await learn(turns, llm=model, past=[kept])).repeats
    assert again.newer == "it's five dollars now"


async def test_the_old_answer_is_never_shown_as_the_new_one():
    kept, turns, found = approved()
    copied = '{"different": true, "teammate_answer": "Free, out back."}'
    [again] = (await learn(turns, llm=Replies(found, copied), past=[kept])).repeats
    assert again.newer == "it's five dollars now"


async def test_a_favour_with_another_price_does_not_come_back():
    kept, turns, found = approved(exception=True)
    favour = CHANGED.replace("}", ', "only_this_caller": true}')
    learned = await learn(turns, llm=Replies(found, favour), past=[kept])
    assert learned.left_out == [LeftOut("Parking?", "one_time")]
    assert learned.repeats == []


async def test_a_check_that_fails_goes_to_a_person_and_loses_nothing():
    class Down(Replies):
        def chat(self, **kwargs):
            if self.seen:
                raise RuntimeError("the model is down")
            return super().chat(**kwargs)

    kept, turns, found = approved()
    turns = [*turns, Turn("caller", "open?"), Turn("teammate", "nine to five")]
    rows = json.loads(found)["questions"]
    hours = {"question": "Hours?"}
    rows.append(
        row(hours, answered=True, answer="Nine to five.", answer_quote="nine to five")
    )
    learned = await learn(turns, llm=Down(json.dumps({"questions": rows})), past=[kept])
    assert [s.newer for s in learned.repeats] == ["it's five dollars now"]
    assert [s.question for s in learned.new] == ["Hours?"]
