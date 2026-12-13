"""The rules that decide what a reference is and when the app is right. No model is asked."""

import datetime as dt
import json
from decimal import Decimal

import pytest

from backend.schemas.storm import SourceReport
from evaluation import benchmark, evaluate, reference
from evaluation.models import Intent, LabelBatch, Labels, Meaning, Proposal, Reply, _bare
from evaluation.reference import UNSETTLED, Unsettled, agree, calculate, same, values


def labels(id="R1", **changes):
    base = {
        "event_type": None, "deaths": None, "injuries": None, "property_damage_usd": None,
        "hail": [], "wind": [], "tornado_rating": None, "damaged": [],
    }  # fmt: skip
    return Labels.model_validate({"id": id} | base | changes)


def row(id, state="OHIO", month=1, **changes):
    result = values(labels(id)) | {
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
        (["ping pong ball"], None),  # the assignment gives no conversion
        ([], None),
    ],
)
def test_hail_uses_only_the_given_conversions(sizes, expected):
    found = values(labels(hail=[{"value": s, "quote": "q"} for s in sizes]))["hail_size_in"]
    assert found == (expected and Decimal(expected))


def test_hail_with_a_size_that_cannot_be_compared_is_unsettled():
    hail = [{"value": s, "quote": "q"} for s in ("quarter", "softball")]
    assert values(labels(hail=hail))["hail_size_in"] is UNSETTLED


def test_wind_is_the_highest_after_the_conversion():
    winds = [{"value": v, "unit": u, "quote": "q"} for v, u in ((60, "knots"), (65, "mph"))]
    assert values(labels(wind=winds))["wind_speed_mph"] == Decimal("69")


def test_only_equal_labels_are_settled():
    one = row("R1", deaths=0, injuries=1, damaged=["trees"])
    two = row("R1", deaths=None, injuries=1, damaged=["homes", "trees"])
    settled = agree(one, two)
    assert reference.disputed(settled) == ["deaths", "damaged: homes"]
    assert (settled["injuries"], settled["damaged"]["trees"]) == (1, True)


def test_a_quote_must_stand_in_the_report():
    item = labels(deaths={"value": 1, "quote": "One man  died"}, wind=[])
    assert reference.misquoted(item, "One man\ndied.") == []
    assert reference.misquoted(item, "One man was killed.") == ["One man  died"]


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
        (intent("percentage", share=[("deaths", "gt", 0)]), 40, {"R1", "R4"}),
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
        return benchmark._check(category, question, two, ROWS, relevant)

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


def test_labels_survive_the_file_and_a_later_change_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark, "WORK", tmp_path)
    settled = row("R1", deaths=2, wind_speed_mph=Decimal("59.80"), injuries=UNSETTLED)
    benchmark._write(benchmark.LABELS, [benchmark.label_json("R1", settled, settled)])
    back = benchmark.load_rows([REPORT])["R1"]
    assert (back["deaths"], back["wind_speed_mph"]) == (2, Decimal("59.8"))
    assert back["injuries"] is UNSETTLED
    files = {benchmark.LABELS: benchmark.file_hash(tmp_path / benchmark.LABELS)}
    frozen = {"files": files, "source_sha256": "x"}
    (tmp_path / benchmark.FROZEN).write_text(json.dumps(frozen), "utf-8")
    (tmp_path / benchmark.LABELS).write_text("{}", "utf-8")
    with pytest.raises(ValueError, match="changed after"):
        benchmark.check_frozen()


def test_the_object_is_found_in_a_wordy_reply():
    assert (
        LabelBatch.model_validate_json(_bare('Here:\n```json\n{"reports": []}\n```')).reports == []
    )


# --- Scores ------------------------------------------------------------------------------


def computed(value=None, groups=(), reports=(), operation="sum", used=()):
    return {
        "computed": {
            "operation": operation,
            "value": value,
            "groups": [{"key": {"state": k}, "value": v} for k, v in groups],
            "reports": [{"report_id": i} for i in reports],
        },
        "contributing_report_ids": list(used),
    }


def wanted(value=None, groups=None, used=(), ranked=False):
    return {"value": value, "groups": groups or {}, "used": list(used), "ranked": ranked}


AB = [("A", 3), ("B", 1)]


@pytest.mark.parametrize(
    ("answer", "operation", "expected", "right"),
    [
        ({"computed": None}, "count", wanted(2), False),
        (computed(59.8), "maximum", wanted(59.800000001), True),
        (computed(None), "sum", wanted(0), False),
        (computed(0), "sum", wanted(None), False),
        (computed(reports=["R1", "R2"]), "list", wanted(2, used=["R2", "R1"]), True),
        (computed(reports=["R1"]), "list", wanted(2, used=["R2", "R1"]), False),
        (computed(reports=["R1"], operation="list_reports"), "count", wanted(1), True),
        (computed(groups=AB), "count", wanted(groups={"A": 3}, ranked=True), True),
        (computed(groups=AB), "count", wanted(groups={"B": 1}, ranked=True), False),
        (computed(groups=[("A", 3)]), "count", wanted(groups={"A": 3, "B": 1}), False),
        (computed(9, used=["R1"]), "maximum", wanted(groups={"A": 9}, used=["R1"]), True),
        (computed(9, used=["R2"]), "maximum", wanted(groups={"A": 9}, used=["R1"]), False),
    ],
)  # fmt: skip
def test_when_a_result_is_right(answer, operation, expected, right):
    assert evaluate.correct(answer, operation, expected) is right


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
        ("partially_answerable", "unanswerable"),
    ]  # fmt: skip
    expected = {"tp": 1, "fn": 2, "fp": 1, "tn": 1, "asked": 1}
    assert evaluate.abstention(pairs) == expected
    assert evaluate.ratio(0, 0).startswith("N/A")


def test_retrieval_ignores_disputed_reports():
    scores = evaluate.retrieval_scores(["X", "B", "A"], {"A", "C"}, {"X"})
    assert scores == {"recall": 0.5, "possible": 1.0, "precision": 0.5, "rank": 0.5}


def test_percentile():
    assert [evaluate.percentile([3, 1, 2], share) for share in (0.5, 0.95)] == [2, 3]
