"""The rules that decide what a reference is and when the app is right. No model is asked."""

import contextlib
import datetime as dt
import json
from dataclasses import replace
from decimal import Decimal

import pytest

from backend.llm.openrouter import LimitReached, NoCredit, NotSent, ProviderError
from backend.schemas.storm import SourceReport, StormRecord
from evaluation import benchmark, evaluate, hand_check, models, reference
from evaluation.models import Intent, LabelBatch, Labels, Meaning, Model, Proposal, Reply, _bare
from evaluation.reference import UNSETTLED, Unsettled, agree, calculate, same, values


def labels(id="R1", **changes):
    base = {
        "event_type": None, "deaths": None, "injuries": None, "property_damage_usd": None,
        "hail": [], "wind": [], "tornado_rating": None, "damaged": [],
    }  # fmt: skip
    return Labels.model_validate({"id": id} | base | changes)


def row(id, state="OHIO", month=1, **changes):
    result = values(labels(id), "") | {
        "id": id, "state": state, "county": "A", "date": dt.date(2025, month, 1),
        "time": dt.time(12),
    }  # fmt: skip
    damaged = changes.pop("damaged", ())
    return result | changes | {"damaged": {a: a in damaged for a in reference.ASSETS}}


def intent(operation, field=None, conditions=(), share=(), **changes):
    def parts(items):
        return [dict(zip(("field", "op", "value"), item, strict=True)) for item in items]

    return Intent.model_validate(
        {"operation": operation, "field": field, "conditions": parts(conditions),
         "share": parts(share), "group_by": None, "rank": None, "top": None} | changes
    )  # fmt: skip


ROWS = {
    r["id"]: r
    for r in (
        row("R1", deaths=2, wind_speed_mph=Decimal("69.00"), damaged=["homes", "trees"]),
        row("R2", deaths=0, wind_speed_mph=Decimal("80")),
        row("R3", "TEXAS", 2, wind_speed_mph=Decimal("80"), damaged=["trees"]),
        row("R4", "TEXAS", 2, deaths=3, event_type="Tornado"),
        row("R5", "IOWA", 2),
    )
}


# --- Labels ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sizes", "expected"),
    [
        (["quarter"], "1"),
        (["Golf-ball sized", "quarters"], "1.75"),
        (["baseballs"], "2.75"),
        (["1.5 inches"], "1.5"),
        (["quarter inch"], "0.25"),
        (["ping pong ball"], None),  # the assignment gives no conversion
        ([], None),
    ],
)
def test_hail_uses_only_the_given_conversions(sizes, expected):
    found = values(labels(hail=[{"value": s, "quote": "q"} for s in sizes]), "q")["hail_size_in"]
    assert found == (expected and Decimal(expected))


def test_hail_with_a_size_that_cannot_be_compared_is_unsettled():
    hail = [{"value": s, "quote": "q"} for s in ("quarter", "softball")]
    assert values(labels(hail=hail), "q")["hail_size_in"] is UNSETTLED


def test_wind_is_the_highest_after_the_conversion():
    winds = [{"value": v, "unit": u, "quote": "q"} for v, u in ((60, "knots"), (65, "mph"))]
    assert values(labels(wind=winds), "q")["wind_speed_mph"] == Decimal("69")


def test_only_equal_labels_are_settled():
    one = row("R1", deaths=0, injuries=1, damaged=["trees"])
    two = row("R1", deaths=None, injuries=1, damaged=["homes", "trees"])
    settled = agree(one, two)
    assert reference.disputed(settled) == ["deaths", "damaged: homes"]
    assert (settled["injuries"], settled["damaged"]["trees"]) == (1, True)


def test_a_quote_must_stand_in_the_report():
    item = labels(deaths={"value": 1, "quote": "One man  died"}, wind=[])
    assert reference.misquoted(item, "One man\ndied.") == []
    assert reference.misquoted(item, "One man was killed.") == [("deaths", "One man died")]
    assert values(item, "One man was killed.")["deaths"] is UNSETTLED
    blank = labels(damaged=[{"value": "homes", "quote": " "}])
    assert values(blank, "One man died.")["damaged"]["homes"] is UNSETTLED


def test_a_wind_in_another_unit_is_unsettled():
    winds = [{"value": v, "unit": u, "quote": "q"} for v, u in ((100, "other"), (55, "mph"))]
    assert values(labels(wind=winds), "q")["wind_speed_mph"] is UNSETTLED


def test_a_second_reading_settles_only_what_was_disputed():
    first = agree(row("R1", deaths=2, injuries=1), row("R1", deaths=2))
    second = row("R1", deaths=None, injuries=3)
    settled = reference.repaired(first, second)
    assert (settled["deaths"], settled["injuries"]) == (2, 3)


# --- Calculation -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("asked", "value", "used"),
    [
        (intent("count", conditions=[("state", "eq", "Texas")]), 2, {"R3", "R4"}),
        (intent("sum", "deaths"), 5, {"R1", "R2", "R4"}),
        (intent("average", "deaths", [("state", "eq", "Ohio")]), 1, {"R1", "R2"}),
        (intent("maximum", "wind_speed_mph"), 80, {"R2", "R3"}),  # both reports of a tie
        (intent("list", "wind_speed_mph", rank="highest", top=1), 80, {"R2", "R3"}),
        (intent("count", conditions=[("damaged", "eq", "trees")]), 2, {"R1", "R3"}),
        (intent("count", conditions=[("wind_speed_mph", "gt", "60 knots")]), 2, {"R2", "R3"}),
        (intent("count", conditions=[("date", "gte", "2025-02-01")]), 3, {"R3", "R4", "R5"}),
        (intent("percentage", share=[("deaths", "gt", 0)]), 40, {"R1", "R2", "R4"}),
        (intent("percentage", share=[("injuries", "gt", 0)]), None, set()),
        (intent("count", conditions=[("damaged", "ne", "homes")]), 1, {"R3"}),
        (intent("sum", "property_damage_usd"), None, set()),
    ],
)
def test_a_calculation(asked, value, used):
    result = calculate(asked, ROWS)
    assert (result.value, result.used) == (value, used)


def test_groups_keep_ties_and_leave_out_unknown_values():
    most = calculate(intent("count", group_by="state", rank="highest", top=1), ROWS)
    assert most.groups == {"OHIO": 2, "TEXAS": 2}
    deaths = calculate(intent("sum", "deaths", group_by="state"), ROWS)
    assert deaths.groups == {"OHIO": 2, "TEXAS": 3}
    assert calculate(intent("count", group_by="month"), ROWS).groups == {"2025-01": 2, "2025-02": 3}


def test_a_limit_cuts_only_if_it_was_asked():
    ranked = calculate(intent("count", group_by="state", rank="highest"), ROWS)
    assert ranked.groups == {"OHIO": 2, "TEXAS": 2, "IOWA": 1}
    two = calculate(intent("list", "deaths", rank="lowest", top=2), ROWS)
    assert two.listed == {"R2": 0, "R1": 2}


def test_silence_about_damage_is_no_denial():
    asked = intent("count", conditions=[("damaged", "ne", "homes")])
    rows = {"R2": ROWS["R2"], "R5": ROWS["R5"] | {"denied": True}}
    assert calculate(asked, rows).matching == {"R5"}
    assert reference.needs_denials(asked)
    assert not reference.needs_denials(intent("count", conditions=[("damaged", "eq", "homes")]))


def test_gaps_are_counted():
    deaths = calculate(intent("sum", "deaths", [("wind_speed_mph", "gt", 70)]), ROWS)
    assert (deaths.missing, deaths.undetermined) == (1, 2)


def test_an_unsettled_label_stops_only_the_calculations_that_need_it():
    rows = ROWS | {"R4": ROWS["R4"] | {"deaths": UNSETTLED}}
    assert calculate(intent("sum", "deaths", [("state", "eq", "Ohio")]), rows).value == 2
    with pytest.raises(Unsettled):
        calculate(intent("sum", "deaths"), rows)
    with pytest.raises(Unsettled):
        calculate(intent("count", conditions=[("deaths", "gt", 0)]), rows)


def test_two_readings_are_the_same_if_their_results_are():
    one = calculate(intent("count", conditions=[("deaths", "gt", 0)]), ROWS)
    two = calculate(intent("count", conditions=[("deaths", "gte", 1)]), ROWS)
    assert same(one, two)
    assert not same(one, calculate(intent("count", "deaths"), ROWS))


# --- Benchmark ---------------------------------------------------------------------------


class Scripted:
    """A model that returns the given labels, first one set, then the other."""

    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []

    def ask(self, system, user, form: type[Reply]):
        self.asked.append(user)
        return form.model_validate({"reports": [self.replies.pop(0).model_dump()]})


REPORT = SourceReport("R1", "OHIO", "A", dt.date(2025, 1, 1), dt.time(12), None, None, "Two died.")


def test_a_disputed_label_is_read_again_by_both_models():
    two = labels(deaths={"value": 2, "quote": "Two died"})
    b, c = Scripted(two, two), Scripted(labels(), two)
    made = benchmark.make_labels([REPORT], b, c)
    assert reference.disputed(made["first"]["R1"]) == ["deaths"]
    assert made["settled"]["R1"]["deaths"] == 2
    assert "deaths = 2" in c.asked[1] and "deaths = null" in b.asked[1]


def test_a_wrong_quote_is_sent_back():
    wrong = labels(deaths={"value": 2, "quote": "Two men died"})
    right = labels(deaths={"value": 2, "quote": "Two died"})
    model = Scripted(wrong, right)
    assert benchmark._label(model, [REPORT], {}) == [right]
    assert "Two men died" in model.asked[1]


def meaning(kind="calculation", asked=None, complete=False):
    return Meaning(kind=kind, intent=asked, insists_on_complete=complete)


def test_a_question_is_kept_only_if_both_readings_agree():
    asked = intent("sum", "deaths")

    def check(category, one, two, relevant=None):
        question = Proposal(question="How many?", meaning=one)
        return benchmark._check(category, question, two, (ROWS, ROWS), relevant)

    assert check("calculation", meaning(asked=asked), meaning(asked=asked))["result"]["value"] == 5
    whole = meaning(asked=asked, complete=True)
    assert check("complete", whole, whole)["status"] == "partially_answerable"
    other = meaning(asked=intent("count"))
    with pytest.raises(ValueError, match="different results"):
        check("calculation", whole, other)
    none = meaning("unanswerable")
    assert check("unanswerable", none, none, (set(), set()))["status"] == "unanswerable"
    with pytest.raises(ValueError, match="1 reports may answer"):
        check("unanswerable", none, none, ({"R1"}, set()))
    text = meaning("text")
    found = check("text", text, text, ({"R1", "R2"}, {"R2", "R3"}))
    assert (found["relevant"], found["disputed"]) == (["R2"], ["R1", "R3"])


def test_a_dispute_blocks_only_the_questions_that_it_changes():
    def result(asked, complete=False):
        views = tuple(
            {"R1": row("R1", event_type=kind), "R2": row("R2", event_type="Hail", deaths=1)}
            for kind in ("High Wind", "Strong Wind")
        )
        one, two = meaning(asked=asked, complete=complete), meaning(asked=asked)
        return benchmark._agreed_result(one, two, views)[1]

    assert result(intent("count", None, [("event_type", "eq", "Hail")])).value == 1
    with pytest.raises(ValueError, match="models dispute"):
        result(intent("count", None, [("event_type", "eq", "High Wind")]))
    assert result(MOST, complete=True).value == 1  # a maximum is never incomplete
    with pytest.raises(ValueError, match="insists"):
        result(SUM, complete=True)


class Writer:
    """B writes the same two questions and one more each time, and C reads them as B does."""

    def __init__(self):
        self.asked, self.turn = [], 0

    def ask(self, system, user, form: type[Reply]):
        self.asked.append(user)
        read = meaning(asked=intent("sum", "deaths")).model_dump()
        if form is models.Proposals:
            self.turn += 1
            texts = ["Old one?", "How many died?", f"How many died, {self.turn}?"]
            return form.model_validate(
                {"questions": [{"question": text, "meaning": read} for text in texts]}
            )
        return form.model_validate({"meanings": [read] * user.count("?")})


def test_b_writes_until_enough_new_questions_pass(monkeypatch):
    monkeypatch.setattr(benchmark, "ASK", {"calculation": (3, 3, "Calculate.")})
    b = Writer()
    used = [{"category": "calculation", "question": "Old one?"}]
    kept, rejected = benchmark.make_questions([REPORT], (ROWS, ROWS), b, Writer(), used)
    assert [case["question"] for case in kept] == [
        "How many died?", "How many died, 1?", "How many died, 2?",
    ]  # fmt: skip
    assert len({case["id"] for case in kept}) == 3
    assert [case["reason"] for case in rejected] == ["repeated question"] * 3
    assert "- Old one?" in b.asked[0] and "- How many died, 1?" in b.asked[1]


def test_a_frozen_set_is_kept_apart_when_another_one_is_written(tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark, "WORK", tmp_path)
    monkeypatch.setattr(benchmark, "check_frozen", lambda: {"files": {"questions.jsonl": "abc"}})
    case = {"category": "text", "question": "Why?"}
    for name in (benchmark.QUESTIONS, benchmark.QUARANTINE):
        benchmark._write(name, [case])
    (tmp_path / benchmark.FROZEN).write_text("{}", "utf-8")
    assert benchmark.set_aside() == [case]
    assert benchmark.set_aside() == [case]  # a stopped run goes on
    assert not (tmp_path / benchmark.QUESTIONS).exists()
    assert (tmp_path / "set-abc" / benchmark.FROZEN).exists()


def test_labels_survive_the_file_and_a_later_change_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark, "WORK", tmp_path)
    settled = row("R1", deaths=2, wind_speed_mph=Decimal("59.80"), injuries=UNSETTLED)
    read = [row("R1", injuries=3, deaths=9), row("R1")]
    benchmark._write(benchmark.LABELS, [benchmark.label_json("R1", settled, settled, read)])
    assert [benchmark.load_rows([REPORT], n)["R1"]["injuries"] for n in (0, 1)] == [3, None]
    back = benchmark.load_rows([REPORT])["R1"]
    assert (back["deaths"], back["wind_speed_mph"]) == (2, Decimal("59.8"))
    assert back["injuries"] is UNSETTLED
    files = {benchmark.LABELS: benchmark.file_hash(tmp_path / benchmark.LABELS)}
    frozen = {"files": files, "source_sha256": "x"}
    (tmp_path / benchmark.FROZEN).write_text(json.dumps(frozen), "utf-8")
    (tmp_path / benchmark.LABELS).write_text("{}", "utf-8")
    with pytest.raises(ValueError, match="changed after"):
        benchmark.check_frozen()


def test_a_missing_test_set_says_how_to_build_one(tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark, "WORK", tmp_path)
    with pytest.raises(ValueError, match="no test set .* evaluation.benchmark"):
        benchmark.check_frozen()
    frozen = {"files": {benchmark.LABELS: "x"}, "source_sha256": "x"}
    (tmp_path / benchmark.FROZEN).write_text(json.dumps(frozen), "utf-8")
    with pytest.raises(ValueError, match="labels.jsonl of the test set is missing. Restore it"):
        benchmark.check_frozen()


def test_the_models_that_made_a_test_set_cannot_answer_or_judge_it():
    frozen = {"benchmark_model": "openrouter/b {}", "evaluator_model": "openrouter/c {}"}
    evaluate.check_roles(frozen, "openrouter/a {}", "openrouter/c {}")
    with pytest.raises(ValueError, match="cannot be the app"):
        evaluate.check_roles(frozen, "openrouter/c {}", "openrouter/d {}")
    with pytest.raises(ValueError, match="cannot judge it"):
        evaluate.check_roles(frozen, "openrouter/a {}", "openrouter/b {\"x\": 1}")


def test_new_questions_need_labels_first(tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark, "WORK", tmp_path)
    with pytest.raises(SystemExit):
        benchmark.main(["--credits", "1", "--new-questions"])


def test_the_object_is_found_in_a_wordy_reply():
    assert (
        LabelBatch.model_validate_json(_bare('Here:\n```json\n{"reports": []}\n```')).reports == []
    )


# --- Scores ------------------------------------------------------------------------------


def computed(operation="sum", value=None, groups=(), reports=(), used=(), metric="deaths"):
    return {
        "route": "analytical",
        "computed": {
            "operation": operation,
            "metric": metric,
            "value": value,
            "groups": [{"key": {"state": k}, "value": v} for k, v in groups],
            "reports": [{"report_id": i, "value": v} for i, v in reports],
        },
        "contributing_report_ids": list(used),
    }


def wanted(value=None, groups=None, used=(), listed=None):
    return {"value": value, "groups": groups or {}, "used": list(used), "listed": listed or {}}


AB = [("A", 3), ("B", 1)]
COUNT, SUM, MOST = intent("count"), intent("sum", "deaths"), intent("maximum", "deaths")
LIST, TOP = intent("list"), intent("list", "deaths", rank="highest", top=2)
BEST = intent("count", group_by="state", rank="highest", top=1)
BY_STATE = intent("sum", "deaths", group_by="state")
HIGHEST = intent("maximum", "deaths", group_by="state", rank="highest", top=1)


@pytest.mark.parametrize(
    ("answer", "asked", "expected", "right"),
    [
        ({"computed": None}, COUNT, wanted(2), False),
        (computed("sum", 59.8), SUM, wanted(59.800000001), True),
        (computed("sum", 2, metric="injuries"), SUM, wanted(2), False),
        (computed("sum", 2), COUNT, wanted(2), False),  # another calculation with the same number
        (computed("sum", None), SUM, wanted(0), False),
        (computed("sum", 0), SUM, wanted(None), False),
        (computed("maximum", 3, used=["R1", "R2"]), MOST, wanted(3, used=["R1", "R2"]), True),
        (computed("maximum", 3, used=["R1"]), MOST, wanted(3, used=["R1", "R2"]), False),
        (computed("list_reports", reports=AB), LIST, wanted(2, used=["B", "A"]), True),
        (computed("list_reports", reports=AB[:1]), LIST, wanted(2, used=["B", "A"]), False),
        (computed("list_reports", reports=AB), TOP, wanted(2, listed={"B": 1, "A": 3}), True),
        (computed("list_reports", reports=AB[::-1]), TOP, wanted(2, listed=dict(AB)), False),
        (computed("list_reports", reports=AB), TOP, wanted(2, listed={"A": 3, "B": 2}), False),
        (computed("list_reports", reports=AB), COUNT, wanted(2), True),
        (computed("count_reports", groups=AB), BEST, wanted(groups={"A": 3}), True),
        (computed("count_reports", groups=AB[::-1]), BEST, wanted(groups={"A": 3}), False),
        (computed("count_reports", groups=AB), BEST, wanted(groups={"B": 1}), False),
        (computed("sum", groups=AB[:1]), BY_STATE, wanted(groups=dict(AB)), False),
        (computed("sum", groups=[*AB, ("C", None)]), BY_STATE, wanted(groups=dict(AB)), True),
        (computed("maximum", 9, used="R"), HIGHEST, wanted(groups={"A": 9}, used="R"), True),
        (computed("maximum", 9, used="S"), HIGHEST, wanted(groups={"A": 9}, used="R"), False),
    ],
)
def test_when_a_result_is_right(answer, asked, expected, right):
    assert evaluate.correct(answer, asked, expected) is right


def test_scalar_scores_count_nulls_apart():
    scores = evaluate.scalar_scores([(1, 1), (2, 3), (None, None), (None, 4), (5, None)])
    assert scores == {
        "all": (2, 5), "known": (1, 3), "null_recall": (1, 2), "null_precision": (1, 2),
    }  # fmt: skip
    assert evaluate.macro_f1([("A", "A"), ("A", "B"), ("B", "B")]) == pytest.approx(2 / 3)


def test_abstention_counts():
    pairs = [
        ("unanswerable", "unanswerable"), ("unanswerable", "answerable"),
        ("unanswerable", "needs_clarification"), ("answerable", "unanswerable"),
        ("answerable", "answerable"), ("answerable", "needs_clarification"),
        ("partially_answerable", "unanswerable"), ("unanswerable", "failed"),
        ("answerable", "failed"),
    ]  # fmt: skip
    expected = {"tp": 1, "fn": 3, "fp": 1, "tn": 1, "asked": 1, "failed": 1}
    assert evaluate.abstention(pairs) == expected
    assert evaluate.ratio(0, 0).startswith("N/A")


def test_filters_are_compared_by_their_meaning():
    dates = [dt.date(2025, 1, 1), dt.date(2025, 12, 31)]
    asked = [("injuries", "gt", 0), ("date", "gte", "2025-03-01"), ("date", "lt", "2025-04-01")]
    case = {"intent": intent("count", None, [*asked, ("state", "eq", "Ohio")]).model_dump()}
    plan = {
        "filters": [
            ["injuries", "gte", "1"], ["date", "gte", "2025-03-01"], ["date", "lte", "2025-03-31"],
            ["state", "in", ["OHIO"]], ["wind_speed_mph", "known", None],
            ["date", "gte", "2025-01-01"],
        ],
        "share": [],
    }  # fmt: skip
    # Only reports with a wind speed count, which the question did not ask.
    assert evaluate.filter_score(case, plan, dates) == (4, 5, 4)
    assert evaluate.filter_score(case, None, dates) == (0, 0, 4)
    del plan["filters"][4]
    assert evaluate.filter_score(case, plan, dates) == (4, 4, 4)
    plan["filters"][3] = ["state", "in", ["OHIO", "IOWA"]]
    assert evaluate.filter_score(case, plan, dates) == (3, 4, 4)
    case["intent_c"] = intent("count", None, asked).model_dump()  # the closer reading counts
    assert evaluate.filter_score(case, plan, dates) == (3, 4, 3)
    # The app adds "has a value" for the value that it measures.
    highest = {"intent": intent("maximum", "wind_speed_mph", asked).model_dump()}
    measured = {"filters": [*plan["filters"][:3], ["wind_speed_mph", "known", None]], "share": []}
    assert evaluate.filter_score(highest, measured, dates) == (3, 3, 3)
    # A share is of all matching reports, so "has a wind speed" changes it.
    asked = intent("percentage", "wind_speed_mph", [], [("wind_speed_mph", "gt", 50)])
    share = {"intent": asked.model_dump()}
    known, over = ["wind_speed_mph", "known", None], ["wind_speed_mph", "gt", 50]
    windy = {"filters": [known], "share": [over]}
    assert evaluate.filter_score(share, windy, dates) == (1, 2, 1)


def test_a_filter_that_changes_the_reports_is_kept():
    dates = [dt.date(2025, 1, 1), dt.date(2025, 12, 31)]
    case = {"intent": intent("count", None, [("state", "eq", "Ohio")]).model_dump()}
    plan = {"filters": [["state", "eq", "Ohio"], ["deaths", "unknown", None]], "share": []}
    assert evaluate.filter_score(case, plan, dates) == (1, 2, 1)
    # The first day, asked as a day, as a list of one or as a bound, is the same filter.
    first = {"intent": intent("count", None, [("date", "eq", "2025-01-01")]).model_dump()}
    for one in (["date", "in", ["2025-01-01"]], ["date", "lte", "2025-01-01"]):
        assert evaluate.filter_score(first, {"filters": [one], "share": []}, dates) == (1, 1, 1)


def test_few_cases_leave_a_wide_range():
    assert evaluate.likely(24, 27) == "72% to 96%"
    assert evaluate.likely(17, 17) == "82% to 100%"
    assert evaluate.likely(0, 0) == "N/A"


def test_retrieval_ignores_disputed_reports():
    scores = evaluate.retrieval_scores(["X", "B", "A"], {"A", "C"}, {"X"})
    assert scores == {"recall": 0.5, "possible": 1.0, "precision": 0.5, "rank": 0.5}


def test_percentile():
    assert [evaluate.percentile([3, 1, 2], share) for share in (0.5, 0.95)] == [2, 3]


def test_a_run_is_not_continued_with_another_setup(tmp_path):
    evaluate.same_setup(tmp_path / "setup.json", {"app": "one"})
    evaluate.same_setup(tmp_path / "setup.json", {"app": "one"})
    with pytest.raises(ValueError, match="changed since this run began: app"):
        evaluate.same_setup(tmp_path / "setup.json", {"app": "two"})
    # A key that runs before 2026-12-16 wrote is passed over.
    (tmp_path / "setup.json").write_text('{"app": "one", "paid": "none"}', "utf-8")
    evaluate.same_setup(tmp_path / "setup.json", {"app": "one"})


@pytest.mark.parametrize(
    "argv", [[], ["--credits", "0"], ["--credits", "nan"], ["--credits", "1e999"]]
)
def test_a_run_needs_credits(argv):
    for command in (evaluate.main, benchmark.main):
        with pytest.raises(SystemExit):
            command(argv)


def test_a_role_cannot_take_the_default_app_model(monkeypatch):
    monkeypatch.delenv("APP_MODEL", raising=False)
    monkeypatch.setenv("BENCHMARK_MODEL", models.MODEL)
    with pytest.raises(ProviderError, match="no other role"):
        Model.named("BENCHMARK_MODEL")


class Canned(Model):
    """The real checks and cache, over replies that are given here."""

    identity = _model = "maker/canned"

    def __init__(self, *replies):
        self.replies, self.spent, self.settled = list(replies), 0.0, True

    def chat(self, messages, schema):
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            self.settled = not getattr(reply, "unknown", False)  # it may have run and cost
            raise reply
        return reply


def test_invalid_replies_are_not_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "WORK", tmp_path)
    model = Canned("a", "b", "c", '{"reports": []}')
    with pytest.raises(ProviderError):
        model.ask("s", "u", LabelBatch)
    assert model.ask("s", "u", LabelBatch).reports == []
    assert model.ask("s", "u", LabelBatch).reports == []  # kept, so nothing is asked


def test_models_share_one_spending_limit():
    one, two = Canned(), Canned()
    one.spent, two.spent = 0.2, 0.2
    models.allow(0.5, one, two)
    assert one.may_pay() and two.may_pay()
    two.spent = 0.3
    assert not one.may_pay()


def test_one_model_cannot_play_two_roles():
    one, two = Canned(), Canned()
    with pytest.raises(ValueError, match="different models"):
        models.different(one, two)


def test_an_empty_reply_is_asked_for_again(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "WORK", tmp_path)
    monkeypatch.setattr(models, "PAUSE", 0)
    model = Canned(ProviderError("empty"), '{"reports": []}')
    assert model.ask("s", "u", LabelBatch).reports == []
    with pytest.raises(LimitReached):  # waiting or paying is the user's choice
        Canned(LimitReached("limit", None), "{}").ask("s", "other", LabelBatch)


def test_waits_for_reserved_credit_but_not_for_an_empty_account(tmp_path, monkeypatch):
    waits = []
    monkeypatch.setattr(models, "WORK", tmp_path)
    monkeypatch.setattr(models.time, "sleep", waits.append)
    Canned(NoCredit("openrouter_in_flight_budget"), '{"reports": []}').ask("s", "u", LabelBatch)
    assert waits == [130]
    with pytest.raises(NoCredit):
        Canned(NoCredit("empty"), "{}").ask("s", "other", LabelBatch)


def test_remembers_a_limit_that_a_partial_answer_hides():
    noted = evaluate.Noted(Canned(LimitReached("limit", None)))
    with pytest.raises(LimitReached):
        noted.chat([], {})
    assert isinstance(noted.limit, LimitReached) and noted.identity
    model = Canned(NotSent("the question was stopped before a request that pays"))
    noted = evaluate.Noted(model)
    with pytest.raises(ProviderError):
        noted.chat([], {})
    assert isinstance(noted.limit, LimitReached)  # so the run stops instead of saving an error


def test_a_list_needs_the_same_values_from_both_models():
    sizes = [{"R1": row("R1", hail_size_in=Decimal(size))} for size in ("1.75", "2")]
    asked = meaning(asked=intent("list", "hail_size_in"))
    with pytest.raises(ValueError, match="models dispute"):
        benchmark._agreed_result(asked, asked, tuple(sizes))


def test_a_request_with_an_unknown_cost_counts_in_full(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "WORK", tmp_path)
    monkeypatch.setattr(models, "PAUSE", 0)
    timeout = ProviderError("timeout")
    timeout.unknown = True
    model = Canned(timeout, '{"reports": []}')
    with pytest.raises(ProviderError):  # not asked again, since that could pay twice
        model.ask("s", "u", LabelBatch)
    assert (round(model.spent, 3), model.settled, len(model.replies)) == (0.207, True, 1)


def test_an_earlier_reply_without_a_cost_does_not_stop_a_retry(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "WORK", tmp_path)
    monkeypatch.setattr(models, "PAUSE", 0)
    model = Canned(ProviderError("HTTP 503 with its cost"), '{"reports": []}')
    model.settled = False  # left by an earlier reply that reported no cost
    assert model.ask("s", "u", LabelBatch).reports == [] and model.spent == 0


def test_a_question_that_paid_before_its_limit_is_kept(monkeypatch):
    def search_then_explain(question, prepared, provider, history):
        provider.embed(["q"])
        provider.chat([], {})

    monkeypatch.setattr(evaluate, "ask", search_then_explain)
    model = Canned(NotSent("the question was stopped before a request that pays"))
    model.embed = lambda texts: setattr(model, "spent", 0.01)  # an outage that cost something
    with pytest.raises(evaluate.Kept) as kept:  # kept, and the run stops
        evaluate._ask({"id": "Q1", "question": "q"}, {}, None, model)
    assert kept.value.result["error"].startswith("NotSent") and kept.value.result["paid"] == 0.01
    assert isinstance(kept.value.limit, LimitReached)


def test_a_run_keeps_a_paid_failure_then_stops(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate.store, "open_prepared", contextlib.nullcontext)

    def paid_then_limited(case, *_):
        raise evaluate.Kept({"id": case["id"], "error": "x"}, LimitReached("embedding", None))

    monkeypatch.setattr(evaluate, "_ask", paid_then_limited)
    with pytest.raises(LimitReached, match="embedding"):
        evaluate.run_app([{"id": "Q1"}, {"id": "Q2"}], tmp_path / "a.jsonl", Canned())
    assert (tmp_path / "a.jsonl").read_text("utf-8").count("\n") == 1  # Q1 only


def test_nothing_more_is_paid_for_a_question_after_its_limit():
    model = Canned(LimitReached("limit", None), "{}")
    noted = evaluate.Noted(model)
    for error in (LimitReached, NotSent):
        with pytest.raises(error):
            noted.chat([], {})
    assert model.replies == ["{}"]


def test_a_run_stops_when_the_credits_are_spent(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate.store, "open_prepared", contextlib.nullcontext)
    monkeypatch.setattr(evaluate, "_ask", lambda case, *_: {"id": case["id"], "error": "x"})
    model = Canned()
    model.may_pay = lambda: False
    with pytest.raises(LimitReached, match="spent"):
        evaluate.run_app([{"id": "Q1"}, {"id": "Q2"}], tmp_path / "a.jsonl", model)


def test_nothing_is_sent_after_an_unknown_cost():
    model = Canned("{}")
    model.settled = False
    noted = evaluate.Noted(model)
    with pytest.raises(NotSent):
        noted.chat([], {})
    assert isinstance(noted.limit, LimitReached) and model.replies == ["{}"]


def test_a_question_denied_for_credit_is_not_saved(monkeypatch):
    def plan_and_pass_on(question, prepared, provider, history):
        provider.chat([], {})

    monkeypatch.setattr(evaluate, "ask", plan_and_pass_on)
    model = Canned(NotSent("the question was stopped before a request that pays"))
    with pytest.raises(LimitReached):
        evaluate._ask({"id": "Q1", "question": "q"}, {}, None, model)


def test_a_failure_after_paying_is_no_denial():
    model = Canned(ProviderError("HTTP 503"))
    model.may_pay = lambda: False  # its cost crossed --credits
    noted = evaluate.Noted(model)
    with pytest.raises(ProviderError):
        noted.chat([], {})
    assert noted.limit is None


def test_a_run_stops_after_a_request_with_an_unknown_cost(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate.store, "open_prepared", contextlib.nullcontext)
    monkeypatch.setattr(evaluate, "_ask", lambda case, *_: {"id": case["id"], "error": "x"})
    model = Canned()
    model.settled = False
    with pytest.raises(LimitReached, match="cost is unknown"):
        evaluate.run_app([{"id": "Q1"}, {"id": "Q2"}], tmp_path / "a.jsonl", model)
    assert (tmp_path / "a.jsonl").read_text("utf-8").count("\n") == 1  # Q1 is kept


def test_rankings_continue_after_the_last_one(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate.store, "open_prepared", contextlib.nullcontext)
    asked = []

    def rank(question, prepared, provider):
        if question == "stop":
            raise LimitReached("spent", None)
        asked.append(question)
        return {"words": []}

    monkeypatch.setattr(evaluate, "rankings", rank)
    cases = [{"id": "T1", "category": "text", "question": "a"}, {"id": "T2", "category": "text"}]
    cases[1]["question"] = "stop"
    with pytest.raises(LimitReached):
        evaluate.run_rankings(cases, tmp_path / "r.json", None)
    cases[1]["question"] = "b"
    assert set(evaluate.run_rankings(cases, tmp_path / "r.json", None)) == {"T1", "T2"}
    assert asked == ["a", "b"]


def test_only_paid_answers_count_as_the_paid_model():
    model = Canned("{}")

    def embed(texts):
        model.spent += 0.01
        return [[1.0]]

    model.embed = embed
    noted = evaluate.Noted(model)
    noted.embed(["a"])
    noted.chat([], {})
    assert (model.spent, noted.paid_chat) == (0.01, 0)


def test_the_hand_check_page_escapes_and_marks_the_quotes():
    text = "Hail <b>hit</b> a barn & a barn."
    marked = hand_check._marked(text, ["hit</b> a", "a barn &", "not there"])
    assert marked == (
        "Hail &lt;b&gt;<mark>hit&lt;/b&gt; a</mark><mark> barn &amp;</mark> a barn."
    )


def test_the_hand_check_page_holds_every_report():
    reports = [replace(REPORT, id=report_id) for report_id in ("SD-0001", "SD-0002")]
    none = {"value": None, "quote": None}
    fields = dict.fromkeys(hand_check.NAMES, none) | {"damaged": [], "summary": "Two died."}
    fields["event_type"] = {"value": "Hail", "quote": "Two died."}
    records = {r.id: StormRecord.model_validate({"id": r.id} | fields) for r in reports}
    page = hand_check.page(reports, records)
    assert all(f'<section id="{report.id}">' in page for report in reports)
    assert 'name="SD-0002|Deaths|Not stated" value="right"' in page
