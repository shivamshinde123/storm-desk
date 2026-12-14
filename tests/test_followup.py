"""Follow-up questions, over the synthetic reports and scripted model of the question tests."""

import datetime as dt
import time
from contextlib import nullcontext

import pytest
from test_ask import PLAN, Script, prepared, where  # noqa: F401

from backend import store
from backend.analytics.engine import NeedsClarification, resolve
from backend.schemas.api import Turn
from backend.schemas.plan import Plan
from backend.workflow import ask as workflow
from backend.workflow import followup
from backend.workflow.checks import check_conditions
from backend.workflow.followup import MAX_ANSWER, standalone

HISTORY = [
    Turn(
        question="How many tornado reports in March 2025 had winds over 60 mph in Kansas?",
        answer="The highest is 70.5 mph, in SD-0001.\nFilters: date is on or after 2025-04-01.",
    )
]


def reply(question, clarification=None):
    return {"question": question, "clarification": clarification}


@pytest.fixture
def rewrite(prepared, monkeypatch):  # noqa: F811
    """Check a rewrite alone. Asking about a dropped limit has its own tests."""
    monkeypatch.setattr(followup, "_dropped", lambda *_: None)
    return lambda message, *questions: _rewrite(prepared, message, *questions)


def _rewrite(prepared, message, *questions):  # noqa: F811
    script = Script(*(reply(question) for question in questions))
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
        ("in co?", "How many tornado reports in March 2025 were from Colorado?"),
        (
            "Instead of over 60 mph, use over 70.5 mph.",
            "Which Kansas reports had winds over 70.5 mph?",
        ),
        ("What about the month after March?", "How many tornado reports were in April 2025?"),
        ("before 15 April 2025?", "How many tornado reports were there before April 15, 2025?"),
        ("And those below that?", "How many tornado reports in Kansas had winds under 60 mph?"),
        ("did the top 3 have injuries?", "Did SD-0001 have injuries?"),
        ("Did SD-0002 have the same wind speed?",
         "Did SD-0002 have the same wind speed as SD-0001?"),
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
        ("What about OH?", "How many tornado reports are from Kansas?"),
        ("What about March 2025 except March 15?", "How many reports were there in March 2025?"),
        ("Before April 15?", "How many reports were there after April 15, 2025?"),
        ("And in Texas?", "How many Texas reports had winds under 60 mph?"),
        ("Exactly one death?", "Which Kansas reports had more than one death?"),
        ("the top 3 by wind speed", "What were the top 2 reports by wind speed?"),
        ("Any deaths?", " "),
        ("Any deaths?", "x" * 1001),
    ],
)
def test_repairs_a_question_that_loses_or_invents_a_detail(rewrite, message, wrong):
    right = f"Complete: {message}"
    assert rewrite(message, wrong, right) == right
    with pytest.raises(NeedsClarification, match="complete question"):
        rewrite(message, wrong, wrong)


def test_the_complete_question_is_planned_and_returned(prepared):  # noqa: F811
    plan = PLAN | {"operation": "count_reports", "filters": [where("state", "eq", "Texas")]}
    script = Script(reply("How many reports are from Texas?"), plan)
    earlier = Turn(question="How many reports are from Kansas?", answer="2 " + "x" * 9000)
    answer = workflow.ask("What about Texas?", prepared, script, history=[earlier])
    assert (answer.question, answer.computed.value) == ("How many reports are from Texas?", 2)
    assert "x" * (MAX_ANSWER - 2) + "\n" in script.messages[0][1]["content"]  # cut to its start
    assert script.messages[1][1]["content"] == "Question: How many reports are from Texas?"


def test_knows_where_and_when_the_reports_in_an_answer_were(prepared):  # noqa: F811
    question = "How many reports are from Lake County, Ohio in May 2025?"
    script = Script(reply(question))
    history = [Turn(question="Which report mentions a boat?", answer="The report is T-5.")]
    message = "How many others there in that month?"
    assert standalone(message, history, prepared.connection, script) == question
    assert "(T-5: county Lake, Ohio, May 2, 2025)" in script.messages[0][1]["content"]


TORNADO = Turn(
    question="How many tornado reports are from Ohio in March?",
    answer="3 reports match.\nFilters: state is Ohio and event type is Tornado and date is on or "
    "after 2025-03-01 and date is before 2025-04-01.",
)
FLOOD = Turn(
    question="Describe flooding in Ohio",
    answer="The reports say:\n- T-5: “Water.”\nFilters: state is Ohio and event type is Flash "
    "Flood or Flood and date is on or after 2025-01-01.",
)


@pytest.mark.parametrize(
    ("last", "message", "question", "limits"),
    [
        (TORNADO, "What about Texas?", "How many reports are from Texas in March?",
         "tornado reports"),
        (TORNADO, "What about Texas?", "How many tornado reports are from Texas?",
         "reports from the same period"),
        (TORNADO, "how many had injuries?", "How many reports had injuries?",
         "tornado reports from Ohio from the same period"),
        (TORNADO, "winds over 60 mph?", "How many Ohio reports in March had winds over 60 mph?",
         "tornado reports"),
        (FLOOD, "was anyone rescued?", "Was anyone rescued in Ohio?",
         "flash flood or flood reports"),
        (TORNADO, "What about Texas?", "How many tornado reports are from Texas in March?", None),
        (TORNADO, "And hail?", "How many hail reports are from Ohio in March?", None),
        (TORNADO, "which state has the most?", "Which state has the most tornado reports in March?",
         None),
        (TORNADO, "and the second highest state?",
         "Which state has the second most tornado reports in March?", None),
        (TORNADO, "any injuries in that state?", "Did tornado reports in March have injuries?",
         "reports from Ohio"),
        (TORNADO, "which of them is the latest?", "Which is the latest tornado report in Ohio?",
         "reports from the same period"),
        (TORNADO, "Did all of those have injuries?", "Did all Ohio reports in March have injuries?",
         "tornado reports"),
        (TORNADO, "How many were in Washington County?",
         "How many tornado reports were in Washington County in March?", "reports from Ohio"),
        (TORNADO, "Were windows broken?", "Did Ohio reports in March describe broken windows?",
         "tornado reports"),
        (TORNADO, "What about ice storms?", "How many ice storm reports are from Ohio in March?",
         None),
        (TORNADO, "Washington County, Texas?",
         "How many tornado reports are from Washington County, Texas in March?", None),
        (TORNADO, "in April?", "How many tornado reports are from Ohio in April?", None),
        (TORNADO, "and in all states?", "How many tornado reports were there in March?", None),
        (TORNADO, "and overall?", "How many reports are there?", None),
        (TORNADO, "what happened in SD-0001?", "What happened in SD-0001?", None),
        (FLOOD, "any boats?", "Do the flooding reports from Ohio mention boats?", None),
    ],
)
def test_asks_before_dropping_a_limit_of_the_last_question(
    prepared, last, message, question, limits  # noqa: F811
):
    def run():
        return standalone(message, [last], prepared.connection, Script(reply(question)))

    if not limits:
        assert run() == question
        return
    with pytest.raises(NeedsClarification, match=f"only {limits}, or also others"):
        run()


def test_a_reply_to_the_question_back_is_not_asked_again(prepared):  # noqa: F811
    ask_back = Turn(
        question="What about Texas?",
        answer="Should the answer cover only tornado reports, or also others?",
    )
    question = "How many reports are from Texas in March?"
    script = Script(reply(question))
    history = [TORNADO, ask_back]
    assert standalone("others too", history, prepared.connection, script) == question
    script = Script(reply("How many tornado reports are from Texas?"))  # and March is lost
    with pytest.raises(NeedsClarification, match="only reports from the same period"):
        standalone("tornadoes only", history, prepared.connection, script)


@pytest.mark.parametrize(
    "message",
    [
        "How many reports are there",
        "How many reports are there in total?",
        "What was the highest  reported\nwind speed?",
        "Which reports contain hail?",
        "Which reports mention damaged mobile homes?",
        "Which state has the most tornado reports?",
        "Were there any reports with more than 2 deaths and hail?",
    ],
)
def test_a_complete_question_is_not_read_as_a_follow_up(prepared, message):  # noqa: F811
    no_model = Script()
    assert standalone(message, [TORNADO], prepared.connection, no_model) == message
    gave_up = Turn(question="hm?", answer=followup.NOT_UNDERSTOOD)
    assert standalone(message, [TORNADO, gave_up], prepared.connection, no_model) == message


@pytest.mark.parametrize(
    "message",
    [
        "and in total?",
        "Which reports?",
        "How many reports in May?",
        "How many were hail reports?",
        "Which of the states had hail reports?",
        "How many reports in your list had deaths?",
        "How many of the 14 reports had deaths?",
        "Do the 14 reports mention hail?",
        "What about reports from Texas?",
        "How many of those reports had injuries?",
        "How many of the reports had injuries?",
        "How many reports were there in that month?",
        "How many other reports mention hail?",
        "Which reports are from Texas only?",
        "How many deaths were reported?",
        "What was the reported damage?",
        "How much total damage was reported there?",
    ],
)
def test_a_possible_follow_up_goes_to_the_model(prepared, message):  # noqa: F811
    script = Script(reply("x", "Which one?"))
    with pytest.raises(NeedsClarification, match="Which one"):
        standalone(message, [TORNADO], prepared.connection, script)


def test_a_report_id_names_no_state(prepared):  # noqa: F811
    last = Turn(question="How much hail in SD-0001 or SD-0002?", answer="No hail is stated.")
    question = "What was the highest wind speed?"
    script = Script(reply(question))
    assert standalone("And the highest wind?", [last], prepared.connection, script) == question


@pytest.mark.parametrize(
    "answer", ["Do you mean tornado reports, or all?", "Please choose damage or deaths."]
)
def test_a_reply_to_the_app_is_not_a_new_question(prepared, answer):  # noqa: F811
    asked = Turn(question="What about Texas?", answer=answer)
    script = Script(reply("x", "Which one?"))
    with pytest.raises(NeedsClarification, match="Which one"):
        standalone("Are all reports possible?", [TORNADO, asked], prepared.connection, script)


def test_passes_on_the_question_of_the_model(prepared):  # noqa: F811
    script = Script(
        reply("what happened in it?", "x" * 301),  # too long, so it is repaired
        reply("what happened in it?", "Which report do you mean: T-1 or T-2?"),
    )
    answer = workflow.ask("what happened in it?", prepared, script, history=[TORNADO])
    assert (answer.status, answer.question) == ("needs_clarification", "what happened in it?")
    assert answer.answer == "Which report do you mean: T-1 or T-2?"
    assert len(script.messages) == 2  # and no plan


@pytest.mark.parametrize("message", ["thanks!", "OK, thank you so much.", "Hello"])
def test_small_talk_gets_a_hint_without_a_model(prepared, message):  # noqa: F811
    answer = workflow.ask(message, prepared, Script(), history=[TORNADO])
    assert (answer.status, answer.answer) == ("needs_clarification", workflow.HINT)


@pytest.mark.parametrize("day", ["13/45/2025", "0/0/2025", "2025-02-30"])
def test_an_impossible_date_is_a_normal_failure(rewrite, day):
    wrong = "How many Kansas reports were there on March 15, 2025?"
    with pytest.raises(NeedsClarification, match="complete question"):
        rewrite(f"{day}?", wrong, wrong)


@pytest.mark.parametrize(
    ("earlier", "question"),
    [
        ("from March 15 to 17", "from March 15 to March 17"),
        ("from 15 to 17 March", "from March 15 to March 17"),
        ("on 15 March 2025", "on March 15, 2025"),
    ],
)
def test_reads_dates_in_the_history(prepared, earlier, question):  # noqa: F811
    turn = Turn(question=f"How many reports are from Kansas {earlier}?", answer="None match.")
    question = f"How many reports are from Texas {question}?"
    script = Script(reply(question))
    assert standalone("And Texas?", [turn], prepared.connection, script) == question


@pytest.mark.parametrize(
    ("question", "problem"),
    [
        ("How many reports came from any county of Washington?", "Washington"),
        ("How many reports came from the county of Washington?", None),
        ("How many reports were in the same month as SD-0001?", "another report"),
        ("Did SD-0002 have the same wind speed as SD-0001?", None),
        ("What happened in report 1?", None),
        ("What about the other report?", "does not name SD-0001"),
    ],
)
def test_first_questions_about_counties_and_other_reports(prepared, question, problem):  # noqa: F811
    ids = [i for i in ("SD-0001", "SD-0002") if i in question]
    ids = ids or (["SD-0001"] if question.startswith("What") else [])
    filters = [where("id", "in", ids)] if ids else []
    plan = Plan.model_validate(PLAN | {"operation": "count_reports", "filters": filters})
    query = resolve(prepared.connection, plan, question)
    day = dt.date(2025, 1, 1)
    with pytest.raises(ValueError, match=problem) if problem else nullcontext():
        check_conditions(query, question, day, day)


def test_can_return_to_an_older_question_but_not_repeat_the_last(prepared):  # noqa: F811
    kansas, texas = "How many reports are from Kansas?", "How many reports are from Texas?"
    history = [Turn(question=q, answer="2 reports match.") for q in (kansas, texas)]

    def ask_again(message, question):
        script = Script(reply(question), reply(question))
        return standalone(message, history, prepared.connection, script)

    assert ask_again("Back to Kansas.", kansas) == kansas
    for message, question in (("Texas deaths?", texas), ("And deaths?", kansas)):
        with pytest.raises(NeedsClarification, match="complete question"):
            ask_again(message, question)


def test_long_answers_are_checked_quickly(prepared):  # noqa: F811
    turn = Turn(question="Which values? " + "7 " * 490, answer="9 " * 40_000)
    question = "How many reports had 7 deaths?"
    start = time.perf_counter()
    assert standalone(
        "Which had 7 deaths?", [turn] * 5, prepared.connection, Script(reply(question))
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
        reply("How many reports are from Ohio?"),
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
    def pays(messages, schema):
        script.spent += 0.0005
        return Script.chat(script, messages, schema)

    script.replies = [count]
    script.chat = pays
    assert workflow.main(["How many reports are there? " + "x" * 1000]) == 0  # too long for a turn
    assert capsys.readouterr().err == "question 1: paid $0.00050\n"
