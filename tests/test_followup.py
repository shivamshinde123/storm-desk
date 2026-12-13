"""Follow-up questions, over the synthetic reports and scripted model of the question tests."""

import time

import pytest
from test_ask import PLAN, Script, prepared, where  # noqa: F401

from backend import store
from backend.schemas.api import Turn
from backend.workflow import ask as workflow
from backend.workflow.followup import MAX_ANSWER, standalone
from backend.workflow.planner import PlanError

HISTORY = [
    Turn(
        question="How many tornado reports in March 2025 had winds over 60 mph in Kansas?",
        answer="The highest is 70.5 mph, in SD-0001.\nFilters: date is on or after 2025-04-01.",
    )
]


@pytest.fixture
def rewrite(prepared):  # noqa: F811
    return lambda message, *questions: _rewrite(prepared, message, *questions)


def _rewrite(prepared, message, *questions):  # noqa: F811
    script = Script(*({"question": question} for question in questions))
    result = standalone(message, HISTORY, prepared.connection, script)
    assert not script.replies, "not every scripted reply was used"
    return result


@pytest.mark.parametrize(
    ("message", "question"),
    [
        ("What about Texas?", "How many tornado reports in March 2025 were in Texas?"),
        ("And what was damaged in it?", "What was damaged in report SD-0001?"),
        ("Any others that fast?", "Which other reports had winds of at least 70.5 mph?"),
        ("How many others that month?", "How many reports are from April 2025?"),  # from its date
        ("Which of those 3 had injuries?", "Which Kansas reports had at least 1 injury?"),
        ("the 2nd one?", "What happened in SD-0001?"),
        ("five or more deaths", "Which Kansas reports had 5 or more deaths?"),
        ("not Kansas, Texas", "How many tornado reports are from Texas?"),
        ("the month after that?", "How many tornado reports are from May 2025?"),
        ("what about west virginia?", "How many reports are from West Virginia?"),
        ("TX only", "How many tornado reports are from Texas?"),
        ("and Tennesee?", "How many tornado reports are from Tennessee?"),
        ("and nort dakota?", "How many tornado reports are from North Dakota?"),
        ("and tx?", "How many tornado reports are from Texas?"),
        ("What about OH?", "How many tornado reports are from Ohio?"),
        ("And Texas, not Kansas.", "How many tornado reports are from Texas?"),
        ("winds from the NE?", "Which reports had winds from the NE?"),
        ("3/15/2025", "How many tornado reports were there on March 15, 2025?"),
        ("the 15th of that month", "How many tornado reports were there on March 15?"),
        ("And in april?", "How many tornado reports in April 2025 were in Kansas?"),
        ("not March, May 2025", "How many tornado reports were there in May 2025?"),
        ("under 60 mph?", "How many tornado reports had winds below 60 mph?"),
        ("more than 2?", "Which reports had more than 2 injuries?"),
        ("at least one death", "Which Kansas reports had any deaths?"),
        ("How many in the same month as SD-0001?", "How many reports were in March 2025?"),
        ("Washington County, Ohio?", "How many reports are from the county of Washington, Ohio?"),
        ("People may have died?", "Which Kansas reports state deaths?"),  # not the month
    ],
)
def test_accepts_a_question_that_fits_the_conversation(rewrite, message, question):
    assert rewrite(message, question) == question


@pytest.mark.parametrize(
    ("message", "wrong"),
    [
        ("What about Texas?", "How many tornado reports are from Kansas?"),
        ("What about SD-0002?", "What happened in SD-0001?"),
        ("And in June?", "How many tornado reports are from March 2025?"),
        ("Over 60 knots?", "Which reports had winds over 60 mph?"),
        ("Any deaths?", "Were there deaths in Ohio?"),
        ("And Kansas?", "Were there deaths in Arkansas and Kansas?"),
        ("Any deaths?", "Were there deaths in SD-0009?"),
        ("Any deaths?", "Were there deaths in July?"),
        ("Any deaths?", "Were there deaths with winds over 80 mph?"),
        ("what about west virginia?", "How many reports are from Virginia?"),
        ("TX only", HISTORY[0].question),
        ("How many that month?", "How many reports are from the same month as SD-0001?"),
        ("And Texas, not Kansas.", "How many reports are from Kansas?"),
        ("The main one?", "How many reports are from Maine?"),
        ("And in april?", "How many reports were there in March 2025?"),
        ("And on March 15th?", "How many reports were there on March 1, 2025?"),
        ("Under 60 mph?", "How many reports had winds over 60 mph?"),
        ("five or more deaths", "How many Kansas reports were there in March 2025?"),
        ("over 20 percent?", "How many reports had winds over 20 mph?"),
        ("How many deaths?", "How many reports had 70.5 deaths?"),
        ("Any deaths?", " "),
        ("Any deaths?", "x" * 1001),
    ],
)
def test_repairs_a_question_that_loses_or_invents_a_detail(rewrite, message, wrong):
    right = f"Complete: {message}"
    assert rewrite(message, wrong, right) == right
    with pytest.raises(PlanError):
        rewrite(message, wrong, wrong)


def test_the_complete_question_is_planned_and_returned(prepared):  # noqa: F811
    plan = PLAN | {"operation": "count_reports", "filters": [where("state", "eq", "Texas")]}
    script = Script({"question": "How many reports are from Texas?"}, plan)
    earlier = Turn(question="How many reports are from Kansas?", answer="2 " + "x" * 9000)
    answer = workflow.ask("What about Texas?", prepared, script, history=[earlier])
    assert (answer.question, answer.computed.value) == ("How many reports are from Texas?", 2)
    assert "x" * (MAX_ANSWER - 2) + "\n" in script.messages[0][1]["content"]  # cut to its start
    assert script.messages[1][1]["content"] == "Question: How many reports are from Texas?"


def test_knows_where_and_when_the_reports_in_an_answer_were(prepared):  # noqa: F811
    question = "How many reports are from Lake County, Ohio in May 2025?"
    script = Script({"question": question})
    history = [Turn(question="Which report mentions a boat?", answer="The report is T-5.")]
    message = "How many others there in that month?"
    assert standalone(message, history, prepared.connection, script) == question
    assert "(T-5: county Lake, Ohio, May 2, 2025)" in script.messages[0][1]["content"]


def test_can_return_to_an_older_question_but_not_repeat_the_last(prepared):  # noqa: F811
    kansas, texas = "How many reports are from Kansas?", "How many reports are from Texas?"
    history = [Turn(question=q, answer="2 reports match.") for q in (kansas, texas)]

    def ask_again(message, question):
        script = Script({"question": question}, {"question": question})
        return standalone(message, history, prepared.connection, script)

    assert ask_again("Back to Kansas.", kansas) == kansas
    for message, question in (("Texas deaths?", texas), ("And deaths?", kansas)):
        with pytest.raises(PlanError, match="repeats"):
            ask_again(message, question)


def test_long_answers_are_checked_quickly(prepared):  # noqa: F811
    turn = Turn(question="Which values? " + "7 " * 490, answer="9 " * 40_000)
    question = "How many reports had 7 deaths?"
    start = time.perf_counter()
    assert standalone(
        "Which had 7 deaths?", [turn] * 5, prepared.connection, Script({"question": question})
    )
    assert time.perf_counter() - start < 5


def test_a_first_question_needs_no_extra_model_call(prepared):  # noqa: F811
    script = Script(PLAN | {"operation": "count_reports"})
    question = "How many reports are there?"
    assert workflow.ask(question, prepared, script).question == question
    assert len(script.messages) == 1


def test_the_command_line_takes_follow_ups(prepared, monkeypatch, capsys):  # noqa: F811
    count = PLAN | {"operation": "count_reports"}
    script = Script(
        count | {"filters": [where("state", "eq", "Kansas")]},
        {"question": "How many reports are from Ohio?"},
        count | {"filters": [where("state", "eq", "Ohio")]},
    )
    monkeypatch.setattr(store, "open_prepared", lambda *_: prepared)
    monkeypatch.setattr(store.Prepared, "__exit__", lambda *_: None)
    monkeypatch.setattr(workflow, "from_env", lambda: script)
    monkeypatch.setattr("sys.stdout.reconfigure", lambda **_: None, raising=False)
    assert workflow.main(["How many reports are from Kansas?", "And Ohio?"]) == 0
    assert "How many reports are from Ohio?" in capsys.readouterr().out
    assert "User: How many reports are from Kansas?\nAnswer: 2 reports" in (
        script.messages[1][1]["content"]
    )
    script.replies = [count]
    assert workflow.main(["How many reports are there? " + "x" * 1000]) == 0  # too long for a turn
