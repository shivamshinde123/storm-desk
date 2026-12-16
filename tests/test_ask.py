"""Questions answered end to end with a scripted model. All reports are synthetic."""

import datetime as dt
import json
import re
from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend import store
from backend.analytics.engine import resolve
from backend.ingestion.normalize import question_value
from backend.llm.openrouter import ProviderError
from backend.schemas.extraction import ExtractionResult, FieldResult, Identity
from backend.schemas.plan import Claim, Plan
from backend.schemas.storm import SourceReport, StormRecord
from backend.workflow import checks
from backend.workflow.ask import EvidenceError, ask, passage
from backend.workflow.planner import PlanError

PLAN = {
    "route": "analytical",
    "filters": [],
    "operation": None,
    "metric": None,
    "percentage_of": [],
    "group_by": [],
    "sort": None,
    "limit": None,
    "complete": False,
    "retrieval_query": None,
    "clarification": None,
    "unsupported_reason": None,
}
SCALARS = (
    "event_type deaths injuries property_damage_usd hail_size_in wind_speed_mph tornado_rating"
).split()

# id: state, county, date, coordinates, narrative, {field: (value, quote)}, {asset: quote},
# {field: status} for fields that extraction did not settle
REPORTS = {
    "T-1": (
        "Kansas", "Clay", "2025-03-31", (39.0, -97.0),
        "A tornado with winds of 60 knots destroyed two homes and a barn. No deaths occurred.",
        {"event_type": ("Tornado", "A tornado"), "wind_speed_mph": (69.0, "winds of 60 knots"),
         "deaths": (0, "No deaths occurred")},
        {"homes": "destroyed two homes", "farm buildings": "a barn"}, {},
    ),
    "T-2": (
        "Kansas", "Ford", "2025-04-01", None,
        "Thunderstorm winds of 69 mph blew down trees. Damage was $100,000.",
        {"event_type": ("Thunderstorm Wind", "Thunderstorm winds"),
         "wind_speed_mph": (69.0, "winds of 69 mph"),
         "property_damage_usd": (100000.0, "Damage was $100,000")},
        {"trees": "blew down trees"}, {},
    ),
    "T-3": (
        "Texas", "Clay", "2025-03-01", (95.0, -97.0),
        "Golf ball size hail broke windows. One person died. Damage was $250,000.50.",
        {"event_type": ("Hail", "Golf ball size hail"), "hail_size_in": (1.75, "Golf ball size hail"),
         "deaths": (1, "One person died"),
         "property_damage_usd": (250000.5, "Damage was $250,000.50")},
        {}, {"damaged": "failed"},
    ),
    "T-4": (
        "Texas", "Bell", "2025-03-15", (31.0, -97.5),
        "A tornado crossed a field. Several people may have been hurt.",
        {"event_type": ("Tornado", "A tornado")}, {}, {"injuries": "ambiguous"},
    ),
    "T-5": (
        "Ohio", "Lake", "2025-05-02", (41.7, -81.2),
        "Flood water covered a road and a driver was rescued by boat. No damage was reported.",
        {}, {}, {"event_type": "ambiguous", "damaged": "explicit_none"},
    ),
}


@pytest.fixture(scope="module")
def prepared(tmp_path_factory):
    root = tmp_path_factory.mktemp("prepared")
    reports, records, audits = [], {}, {}
    for report_id, row in REPORTS.items():
        state, county, date, place, text, known, assets, unsettled = row
        lat, lon = place or (None, None)
        day = dt.date.fromisoformat(date)
        reports.append(SourceReport(report_id, state, county, day, dt.time(3, 4), lat, lon, text))
        scalars = {
            name: dict(zip(("value", "quote"), known.get(name, (None, None)), strict=True))
            for name in SCALARS
        }
        record = StormRecord(
            id=report_id,
            damaged=[{"value": asset, "quote": quote} for asset, quote in assets.items()],
            summary="A storm was reported.",
            **scalars,
        )
        records[report_id] = record
        fields = {name: FieldResult(status="known" if name in known else "not_stated")
                  for name in SCALARS}
        fields["damaged"] = FieldResult(status="known" if assets else "not_stated")
        fields |= {
            name: FieldResult(
                status=status,
                quote="No damage was reported" if status == "explicit_none" else None,
            )
            for name, status in unsettled.items()
        }
        audits[report_id] = ExtractionResult(
            identity=Identity(report_id=report_id, source_hash="h", model="m",
                              prompt_version="p", schema_version="s"),
            status="validated", record=record, fields=fields, remaining_information=None,
            attempts=1, errors=[],
        )
    source, export = root / "source.csv", root / "records.jsonl"
    source.write_text("source")
    export.write_text("export")
    manifest = store.build(
        root, reports, records, audits, store.file_hash(source), store.file_hash(export)
    )
    (root / store.MANIFEST).write_text(manifest.model_dump_json())
    with store.open_prepared(root, source, export) as opened:
        yield opened


class Script:
    """Return these replies in order. An exception is raised instead."""

    identity = "fake/model@1"
    embedding_model = ""

    def __init__(self, *replies):
        self.replies, self.messages = list(replies), []

    def chat(self, messages, schema):
        self.messages.append(list(messages))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)


def where(field, op, value=None):
    return {"field": field, "op": op, "value": value}


def run(prepared, *claims, question="A question?", **plan):
    """Ask with one scripted plan, and then scripted synthesis replies."""
    script = Script(PLAN | plan, *claims)
    result = ask(question, prepared, script)
    assert not script.replies, "not every scripted reply was used"
    return result


FIRST = "A tornado with winds of 60 knots destroyed two homes and a barn."


def claims(*items, missing=None):
    return {"claims": [dict(zip(("report_id", "quote"), i, strict=True))
                       for i in items], "missing": missing}


# --- Exact analytics ---------------------------------------------------------------------


def test_the_filter_stays_on_one_line(prepared):
    answer = run(
        prepared, operation="count_reports", filters=[where("county", "eq", "St.\nClair")]
    )
    assert answer.answer.splitlines()[-1] == "Filters: county is St. Clair."


def test_count_cites_every_match_and_keeps_reports_without_coordinates(prepared):
    answer = run(prepared, operation="count_reports", filters=[where("state", "eq", "kansas")])
    assert (answer.status, answer.route, answer.match_scope) == (
        "answerable", "analytical", "exact",
    )
    assert answer.computed.value == 2
    assert answer.answer == "2 reports match.\nFilters: state is Kansas."
    assert answer.matching_report_ids == answer.contributing_report_ids == ["T-1", "T-2"]
    assert [point.report_id for point in answer.map_points] == ["T-1"]
    assert [(s.report_id, s.field_or_claim, s.quote, s.evidence_kind) for s in answer.sources] == [
        ("T-1", "state", None, "metadata"),
        ("T-2", "state", None, "metadata"),
    ]
    assert not answer.limitations


def test_invalid_coordinates_are_not_plotted(prepared):
    answer = run(prepared, operation="count_reports", filters=[where("state", "eq", "Texas")])
    assert [point.report_id for point in answer.map_points] == ["T-4"]  # T-3 has latitude 95


def test_month_filter_excludes_the_first_day_of_the_next_month(prepared):
    march = [where("date", "gte", "2025-03-01"), where("date", "lt", "2025-04-01")]
    answer = run(prepared, operation="count_reports", filters=march)
    assert answer.matching_report_ids == ["T-1", "T-3", "T-4"]


def test_zero_matches_is_an_answer_for_a_count_only(prepared):
    hawaii = [where("state", "eq", "Hawaii")]
    count = run(prepared, operation="count_reports", filters=hawaii)
    assert (count.status, count.computed.value, count.sources) == ("answerable", 0, [])
    assert count.limitations == ["No supplied report has the state “Hawaii”."]
    highest = run(prepared, operation="maximum", metric="wind_speed_mph", filters=hawaii)
    assert (highest.status, highest.computed.value) == ("unanswerable", None)


def test_maximum_returns_every_tie_after_unit_conversion(prepared):
    answer = run(prepared, operation="maximum", metric="wind_speed_mph")
    assert answer.computed.value == Decimal("69")
    assert answer.contributing_report_ids == ["T-1", "T-2"]
    assert answer.answer.startswith("The highest reported wind speed is 69 mph, tied in T-1, T-2.")
    assert [s.quote for s in answer.sources] == ["winds of 60 knots", "winds of 69 mph"]
    assert answer.computed.missing_reports == 3


def test_sum_is_exact_and_partial_only_if_the_complete_total_was_asked(prepared):
    plan = {"operation": "sum", "metric": "property_damage_usd"}
    stated = run(prepared, **plan)
    assert (stated.status, stated.computed.value) == ("answerable", Decimal("350000.5"))
    assert stated.answer.startswith(
        "The stated total is $350,000.50 in property damage, from 2 of 5 reports."
    )
    assert stated.contributing_report_ids == ["T-2", "T-3"]
    assert "was found in 3 of 5 reports" in stated.limitations[0]
    assert run(prepared, **plan, complete=True).status == "partially_answerable"


def test_no_known_value_is_unanswerable_and_never_zero(prepared):
    answer = run(
        prepared, operation="sum", metric="injuries", filters=[where("state", "eq", "Texas")]
    )
    assert (answer.status, answer.computed.value) == ("unanswerable", None)
    assert answer.matching_report_ids == ["T-3", "T-4"]
    assert "The text of 1 of them may still mention it" in answer.limitations[0]


def test_average_divides_by_known_values(prepared):
    answer = run(prepared, operation="average", metric="deaths")
    assert (answer.computed.value, answer.computed.known_reports) == (Decimal("0.5"), 2)
    assert answer.answer.startswith("The average number of deaths is 0.5, over the 2 reports that state it.")


def test_percentage_shows_both_denominators(prepared):
    answer = run(prepared, operation="percentage", percentage_of=[where("deaths", "gt", 0)])
    computed = answer.computed
    assert (computed.value, computed.satisfying_reports, computed.known_reports) == (20, 1, 2)
    assert answer.answer.startswith("20%: 1 of 5 reports is known to meet the condition")
    assert "Among the 2 that could be checked, the share is 50%." in answer.limitations[0]
    assert answer.contributing_report_ids == ["T-1", "T-3"]  # an explicit zero counts


def test_percentage_without_any_known_value_is_unanswerable(prepared):
    answer = run(prepared, operation="percentage", percentage_of=[where("injuries", "gt", 0)])
    assert (answer.status, answer.computed.value) == ("unanswerable", None)
    assert (answer.computed.known_reports, answer.computed.satisfying_reports) == (0, 0)


def test_grouped_percentage_shows_its_own_coverage(prepared):
    answer = run(
        prepared, operation="percentage", percentage_of=[where("deaths", "gt", 0)],
        group_by=["state"], sort="desc", limit=1,
    )
    [texas] = answer.computed.groups
    assert (texas.value, texas.satisfying_reports, texas.known_reports) == (50, 1, 1)
    assert "- Texas: 50% (1 of 2 reports, 1 could be checked)" in answer.answer
    assert not any("%" in note for note in answer.limitations)


def test_zero_known_matches_is_partial_while_reports_are_unchecked(prepared):
    answer = run(
        prepared, operation="count_reports",
        filters=[where("state", "eq", "Texas"), where("injuries", "gt", 0)],
    )
    assert (answer.status, answer.computed.value) == ("partially_answerable", 0)
    assert answer.computed.undetermined_reports == 2


def test_stated_absence_of_damage_is_cited_and_is_not_unknown(prepared):
    unknown = run(prepared, operation="count_reports", filters=[where("damaged", "unknown")])
    assert unknown.matching_report_ids == ["T-3", "T-4"]
    others = run(
        prepared, question="Which homes were not damaged in T-5?", operation="list_reports",
        filters=[where("damaged", "ne", "homes"), where("id", "eq", "T-5")],
    )
    assert [(s.field_or_claim, s.quote) for s in others.sources] == [
        ("damaged", "No damage was reported"), ("id", None),
    ]


def test_filter_on_an_extracted_field_discloses_what_it_could_not_check(prepared):
    answer = run(prepared, operation="count_reports", filters=[where("deaths", "gte", 1)])
    assert (answer.matching_report_ids, answer.computed.undetermined_reports) == (["T-3"], 3)
    assert len(answer.undetermined_report_ids) == 3
    assert not {*answer.undetermined_report_ids} & {*answer.matching_report_ids}
    assert answer.limitations[0] == "3 reports left out, because there is no value for deaths."
    assert answer.sources[0].quote == "One person died"


def test_reports_whose_text_may_still_tell_come_first_among_those_left_out(prepared):
    answer = run(prepared, operation="count_reports", filters=[where("injuries", "gt", 0)])
    assert "The text of 1 of them may still mention it" in answer.limitations[0]
    assert answer.undetermined_report_ids == ["T-4", "T-1", "T-2", "T-3", "T-5"]


def test_a_decided_filter_does_not_make_a_report_look_unresolved(prepared):
    # The text of T-4 leaves its injuries open, but the question only misses the deaths.
    answer = run(
        prepared, question="Which reports without known injuries had any deaths?",
        operation="count_reports", filters=[where("injuries", "unknown"), where("deaths", "gt", 0)],
    )
    assert "T-4" in answer.undetermined_report_ids
    assert "may still mention" not in answer.limitations[0]


def test_damaged_asset_filter_separates_no_from_unknown(prepared):
    homes = run(prepared, operation="count_reports", filters=[where("damaged", "eq", "Homes")])
    # T-2 names another asset and T-5 denies damage, so both are a no.
    assert (homes.matching_report_ids, homes.computed.undetermined_reports) == (["T-1"], 2)
    assert [s.quote for s in homes.sources] == ["destroyed two homes"]
    others = run(
        prepared, question="How many reports do not show damaged homes?",
        operation="count_reports", filters=[where("damaged", "ne", "homes")],
    )
    assert (others.matching_report_ids, others.computed.undetermined_reports) == (["T-2", "T-5"], 2)


def test_grouped_ranking_keeps_ties_at_the_limit(prepared):
    answer = run(
        prepared, operation="count_reports", group_by=["state"], sort="desc", limit=1
    )
    assert [(g.key["state"], g.value) for g in answer.computed.groups] == [
        ("Kansas", 2), ("Texas", 2),
    ]
    assert answer.contributing_report_ids == ["T-1", "T-2", "T-3", "T-4"]
    assert len(answer.matching_report_ids) == 5
    assert any("tied" in note for note in answer.limitations)
    assert "- Kansas: 2\n- Texas: 2" in answer.answer


def test_grouped_maximum_cites_the_winner_of_each_group(prepared):
    answer = run(
        prepared, operation="maximum", metric="property_damage_usd", group_by=["state"],
        sort="desc",
    )
    assert [(g.key["state"], g.value, g.contributing_report_ids)
            for g in answer.computed.groups] == [
        ("Texas", Decimal("250000.5"), ["T-3"]),
        ("Kansas", Decimal("100000"), ["T-2"]),
        ("Ohio", None, []),
    ]


def test_group_by_asset_counts_a_report_once_per_asset_and_reports_the_rest(prepared):
    answer = run(prepared, operation="count_reports", group_by=["damaged"])
    assert {g.key["damaged"]: g.value for g in answer.computed.groups} == {
        "farm buildings": 1, "homes": 1, "trees": 1,
    }
    assert answer.computed.matching_reports == 5
    assert "3 reports without a known group are not shown." in answer.limitations


def test_county_grouping_keeps_states_apart_and_a_county_filter_names_them(prepared):
    grouped = run(prepared, operation="count_reports", group_by=["county"])
    clay = [g.key for g in grouped.computed.groups if g.key["county"] == "Clay"]
    assert clay == [{"state": "Kansas", "county": "Clay"}, {"state": "Texas", "county": "Clay"}]
    one = run(prepared, operation="count_reports", filters=[where("county", "eq", "Clay County")])
    assert one.computed.value == 2
    assert one.limitations == ["The county name Clay covers reports in Kansas, Texas."]


def test_list_ranks_known_values_and_a_single_missing_value_is_unanswerable(prepared):
    top = run(
        prepared, operation="list_reports", metric="property_damage_usd", sort="desc", limit=1
    )
    assert [(r.report_id, r.value) for r in top.computed.reports] == [
        ("T-3", Decimal("250000.5"))
    ]
    one = run(
        prepared, operation="list_reports", metric="hail_size_in",
        filters=[where("id", "eq", "t-1")], question="How big was the hail in t-1?",
    )
    assert (one.status, one.matching_report_ids) == ("unanswerable", ["T-1"])


def test_unknown_filter_finds_silent_reports_without_inventing_a_quote(prepared):
    answer = run(prepared, operation="count_reports", filters=[where("event_type", "unknown")])
    assert (answer.matching_report_ids, answer.computed.value) == (["T-5"], 1)


def test_response_serializes_decimals_as_numbers(prepared):
    answer = run(prepared, operation="maximum", metric="wind_speed_mph")
    assert json.loads(answer.model_dump_json())["computed"]["value"] == 69.0


def test_filter_values_are_bound_and_never_run_as_sql(prepared):
    attack = "x'; DROP TABLE storm_reports; --"
    answer = run(prepared, operation="count_reports", filters=[where("county", "eq", attack)])
    assert answer.computed.value == 0
    assert run(prepared, operation="count_reports").computed.value == 5


def test_a_stored_quote_outside_its_report_stops_the_answer(prepared, monkeypatch):
    monkeypatch.setitem(
        ask.__globals__, "_fields", lambda query: {"tornado_rating": None}
    )
    with pytest.raises(EvidenceError):
        run(prepared, operation="count_reports")


# --- Question values ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "raw", "expected"),
    [
        ("wind_speed_mph", "60 knots", "69"),
        ("wind_speed_mph", "60", "60"),
        ("hail_size_in", "golf ball size", "1.75"),
        ("hail_size_in", "quarter", "1"),
        ("hail_size_in", "2-inch", "2"),
        ("property_damage_usd", "$1.5 million", "1500000"),
        ("property_damage_usd", "one hundred thousand dollars", "100000"),
        ("property_damage_usd", "two and a half million dollars", "2500000"),
        ("hail_size_in", "two and a half inches", "2.5"),
        ("hail_size_in", "half an inch", "0.5"),
        ("hail_size_in", "three quarter inch", "0.75"),
        ("hail_size_in", "1 3/4 inches", "1.75"),
        ("deaths", "two", "2"),
        ("deaths", "twenty-five", "25"),
    ],
)
def test_question_values_use_the_extraction_rules(field, raw, expected):
    assert question_value(field, raw) == Decimal(expected)


@pytest.mark.parametrize(
    ("field", "raw"),
    [("wind_speed_mph", "fast"), ("deaths", "-1"), ("deaths", "1.5"), ("deaths", "2 or 3")],
)
def test_unreadable_question_values_are_errors(field, raw):
    with pytest.raises(ValueError):
        question_value(field, raw)


@pytest.mark.parametrize(
    ("question", "field", "raw", "accepted"),
    [
        ("Hail of golf ball size or larger?", "hail_size_in", "golf ball", True),
        ("Hail of golf ball size or larger?", "hail_size_in", "1.75", True),
        ("Hail of golf ball size or larger?", "hail_size_in", "baseball", False),
        ("Hail of ping pong ball size?", "hail_size_in", 1.5, False),
        ("Winds over 50 knots?", "wind_speed_mph", "50 knots", True),
        ("Winds over 50kts?", "wind_speed_mph", "50", False),
        ("Winds over 50 knots?", "wind_speed_mph", "57.5 mph", True),
        ("Winds over 50 knots?", "wind_speed_mph", "50 mph", False),
        ("Winds between 50 and 60 knots?", "wind_speed_mph", "50 knots", True),
        ("Damage above $100 thousand?", "property_damage_usd", "$100", False),
        ("Damage above $100 thousand?", "property_damage_usd", 100000, True),
        ("More than one hundred thousand dollars?", "property_damage_usd", 100000, True),
        ("Winds over 50?", "wind_speed_mph", 50, True),
        ("Winds over 50 in these reports?", "wind_speed_mph", 50, True),
        ("Hail over 2 in?", "hail_size_in", "2 in", True),
        ("Damage above $10,000?", "property_damage_usd", 10000, True),
        ("More than two deaths?", "deaths", 2, True),
        ("Winds over 69 mph?", "wind_speed_mph", 0, False),
        ("Winds of at least 1 knot?", "wind_speed_mph", "1 mph", False),
        ("Hail over 1¾ inches?", "hail_size_in", "1", False),
        ("Hail over 1¾ inches?", "hail_size_in", "1¾ inches", True),
        ("Over one million, two hundred thousand dollars?", "property_damage_usd", "$1.2 million",
         True),
        ("More than 2 deaths?", "deaths", 0, False),
    ],
)
def test_a_value_that_the_question_does_not_state_is_refused(
    prepared, question, field, raw, accepted
):
    op = "gt" if re.search("over|more than|above|with deaths", question, re.I) else "gte"
    plan = PLAN | {"operation": "count_reports", "filters": [where(field, op, raw)]}
    if "between" in question:
        plan["filters"].append(where(field, "lte", "60 knots"))
    if accepted:
        assert ask(question, prepared, Script(plan)).route == "analytical"
    else:
        with pytest.raises(PlanError):
            ask(question, prepared, Script(plan, plan))


@pytest.mark.parametrize("size", ["1/3", "2.0000005", "2.0000015"])
def test_fractional_thresholds_use_the_stored_precision(prepared, size):
    raw = f"{size} inches"
    plan = PLAN | {"operation": "count_reports", "filters": [where("hail_size_in", "eq", raw)]}
    with prepared.connection.cursor() as connection:
        [condition] = resolve(connection, Plan.model_validate(plan), f"Hail of {raw}?").filters
        exact = question_value("hail_size_in", raw)
        stored = connection.execute("SELECT ?::DECIMAL(18, 6)", [exact]).fetchone()[0]
    assert condition.value == stored


def test_hail_comparison_filters_convert_and_unsupported_ones_ask(prepared):
    def hail(size):
        plan = {"operation": "count_reports", "filters": [where("hail_size_in", "gte", size)]}
        return ask(f"How many had {size} hail?", prepared, Script(PLAN | plan))

    assert hail("golf ball").matching_report_ids == ["T-3"]
    asked = hail("ping pong ball")
    assert (asked.status, asked.route) == ("needs_clarification", "clarification")
    assert "inches" in asked.answer


# --- Planning ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"operation": None},
        {"operation": "sum", "metric": "wind_speed_mph"},
        {"operation": "average"},
        {"operation": "percentage"},
        {"operation": "count_reports", "limit": 3, "sort": "desc"},
        {"operation": "list_reports", "limit": 3},
        {"operation": "count_reports", "filters": [where("state", "gt", "Ohio")]},
        {"operation": "count_reports", "filters": [where("state; DROP TABLE x", "eq", "Ohio")]},
        {"route": "retrieval"},
        {"route": "retrieval", "retrieval_query": "x", "filters": [where("deaths", "gt", 0)]},
        {"operation": "maximum", "metric": "wind_speed_mph", "sort": "asc", "limit": 3},
        {"operation": "count_reports", "filters": [where("state", "unknown")]},
        {"route": "retrieval", "retrieval_query": "x", "operation": "count_reports"},
        {"route": "dynamic_analytics"},
        {"route": "clarification"},
        {"route": "unsupported"},
    ],
)
def test_invalid_plans_are_rejected(change):
    with pytest.raises(ValidationError):
        Plan.model_validate(PLAN | change)


def test_clear_but_invalid_forms_are_rewritten():
    top = {"operation": "maximum", "metric": "wind_speed_mph", "sort": "desc"}
    three = Plan.model_validate(PLAN | top | {"limit": 3})
    assert (three.operation, three.sort, three.limit) == ("list_reports", "desc", 3)
    one = Plan.model_validate(PLAN | top | {"limit": 1})
    assert (one.operation, one.sort, one.limit) == ("maximum", None, None)
    crane = Plan.model_validate(
        PLAN | {
            "route": "retrieval", "retrieval_query": "collapse",
            "filters": [where("damaged", "in", ["crane"]), where("state", "eq", "Ohio")],
        }
    )
    assert crane.retrieval_query == "collapse crane"
    assert [item.field for item in crane.filters] == ["state"]


@pytest.mark.parametrize(
    ("question", "filters"),
    [
        ("Which reports had winds over 50 knots?", []),
        ("How many reports had golf ball hail?", []),
        ("How many reports are from Texas and Kansas?", [where("state", "eq", "Texas")]),
        ("How many reports were there in March?", []),
        ("What does SD-0001 say?", []),
    ],
)
def test_a_plan_that_drops_a_stated_condition_is_refused(prepared, question, filters):
    plan = PLAN | {"operation": "count_reports", "filters": filters}
    with pytest.raises(PlanError, match="no filter uses it|date filters"):
        ask(question, prepared, Script(plan, plan))


MARCH = [where("date", "gte", "2025-03-01"), where("date", "lt", "2025-04-01")]
APRIL = [where("date", "gte", "2025-04-01"), where("date", "lt", "2025-05-01")]
SPRING = [where("date", "gte", "2025-03-01"), where("date", "lt", "2025-05-01")]


@pytest.mark.parametrize(
    ("question", "filters", "accepted"),
    [
        ("How many reports were there in March?", MARCH, True),
        ("How many reports were there in march 2025?", MARCH, True),
        ("How many reports were there in March?", APRIL, False),
        ("How many reports were there in 2025?", [], True),  # all supplied reports
        ("How many reports were there in 2024?", [], False),
        ("How many reports were there after March?", [where("date", "gt", "2025-03-31")], True),
        ("How many reports were there after March?", [where("date", "lt", "2025-03-01")], False),
        ("How many reports were there since March 15?", [where("date", "gte", "2025-03-15")], True),
        ("How many reports were there before April?", [where("date", "lt", "2025-04-01")], True),
        ("How many reports were there between March and April?", SPRING, True),
        ("How many reports were there in March or April?", SPRING, True),
        ("How many reports were there in March or May?", SPRING, False),
        ("How many reports were there on March 15th?", [where("date", "eq", "2025-03-15")], True),
        ("How many reports were there on 2025-03-15?", [where("date", "eq", "2025-03-01")], False),
        ("How many reports were there in December?",
         [where("date", "gte", "2025-12-01"), where("date", "lt", "2026-01-01")], True),
        ("How many reports were there on or after March 15, 2025?",
         [where("date", "gte", "2025-03-15")], True),
        ("How many reports were there on or before March 15?",
         [where("date", "lte", "2025-03-15")], True),
        ("How many reports were there on March 1 or March 15, 2025?",
         [where("date", "in", ["2025-03-01", "2025-03-15"])], True),
        ("How many reports were there on March 1 or March 15?",
         [where("date", "in", ["2025-03-01", "2025-03-31"])], False),
        ("How many reports were there on March 1 or 15?",
         [where("date", "in", ["2025-03-01", "2025-03-15"])], True),
        ("How many reports were there from March 10 to 15?",
         [where("date", "gte", "2025-03-10"), where("date", "lte", "2025-03-15")], True),
        ("How many reports were there on any date except March 15, 2025?",
         [where("date", "ne", "2025-03-15")], True),
        ("How many reports were there on any date except March 15, 2025?",
         [where("date", "eq", "2025-03-15")], False),
        ("How many reports were there in March 2025 except March 15, 2025?",
         [where("date", "ne", "2025-03-15")], False),
        ("How many reports were there in March 2025 except March 15, 2025?",
         [*MARCH, where("date", "ne", "2025-03-15")], True),
        ("How many reports were there from March 15 through the rest of 2025?",
         [where("date", "gte", "2025-03-15"), where("date", "lt", "2026-01-01")], True),
        ("How many reports were there in Q1 2025?",
         [where("date", "gte", "2025-01-01"), where("date", "lt", "2025-04-01")], True),
        ("How many reports were there in the first quarter of 2025?", [], False),
        ("How many reports were there on Christmas 2025?", [where("date", "eq", "2025-12-25")],
         True),
        ("In 2025, how many reports were there in March?", MARCH, True),
        ("How many reports had hail over 1.7500005 inches?",
         [where("hail_size_in", "gt", "1.7500005 inches")], True),
        ("How many reports had winds below 1 m/s?", [where("wind_speed_mph", "lte", "0 mph")],
         False),
        ("How many reports had winds over 100 km/h?", [], False),
        ("How many reports were there in late March?", [where("date", "gte", "2025-03-20")], True),
        ("May I see how many reports there are?", [], True),
        ("How many reports are from Decatur?", [], True),
        ("What does SD-2025 say?", [where("id", "eq", "SD-2025")], True),
        ("How many reports are from Hawaii?", [], False),
        ("How many EF2 tornado reports are there?", [where("event_type", "eq", "Tornado")], False),
        ("How many reports are from Texas?", [where("state", "ne", "Texas")], False),
        ("How many reports are not from Texas?", [where("state", "ne", "Texas")], True),
        ("How many reports are not from Texas?", [where("state", "eq", "Texas")], False),
        ("How many reports are from Texas County?", [where("county", "eq", "Texas")], True),
        ("How many reports are from Texas or Ohio?", [where("state", "in", ["Texas", "Ohio"])],
         True),
        ("How many reports are from Texas or Ohio?",
         [where("state", "eq", "Texas"), where("state", "eq", "Ohio")], False),
        ("Winds over 60 mph and any deaths?",
         [where("wind_speed_mph", "gt", "60 mph"), where("deaths", "gt", 0)], True),
        ("Winds over 60 mph and more than 2 deaths?", [where("wind_speed_mph", "gt", "60 mph")],
         False),
        ("Which of the top 3 reports had deaths?", [where("deaths", "gte", 1)], True),
        ("Which 2025 reports had deaths?", [where("deaths", "gt", 0)], True),
        # Without its event, a count covers every report.
        ("How many reports mention lightning?", [], False),
        ("How many tornado reports are there?", [where("event_type", "eq", "Tornado")], True),
        ("How many tornadoes were there?", [where("damaged", "eq", "homes")], False),
        ("How many reports had hail over 1 inch?", [where("hail_size_in", "gt", "1 inch")], True),
        ("How many reports mention flooded roads?", [], True),
        ("How many tornado reports are there?", [where("event_type", "eq", "Hail")], False),
        ("How many thunderstorm-wind reports are there?", [], False),
        ("How many flash flood reports are there?", [where("event_type", "eq", "Flash Flood")],
         True),
        ("How many reports were not tornadoes?", [where("event_type", "ne", "Tornado")], True),
        ("How many reports had hail in tornado reports?", [where("hail_size_in", "known", None)],
         False),
        ("How many deaths were recorded in tornado report SD-0001?",
         [where("id", "eq", "SD-0001")], True),
        # Only a hybrid plan can describe the second part, so here "flood" limits the count.
        ("How many reports record damaged roads, and what role did flood water play?",
         [where("damaged", "eq", "roads")], False),
        ("Was SD-0001 worse than the other reports?", [where("id", "eq", "SD-0001")], False),
        ("Was SD-0001 worse than all the others?", [where("id", "eq", "SD-0001")], False),
        ("Was report 1 deadlier than all of the other reports?", [where("id", "eq", "SD-0001")],
         False),
        ("How many tornado reports had no deaths?",
         [where("event_type", "ne", "Tornado"), where("deaths", "eq", 0)], False),
        ("How many tornado reports are there?", [where("event_type", "in", ["Tornado", "Hail"])],
         False),
        ("How many tornado and hail reports are there?",
         [where("event_type", "in", ["Tornado", "Hail"])], True),
        ("How many tornado reports were there excluding SD-0001?", [where("id", "ne", "SD-0001")],
         False),
        ("How many reports were not tornadoes?", [where("event_type", "eq", "Tornado")], False),
        ("How many thunderstorm\u2011wind reports are there?", [], False),
        ("List each report ID and its event, for tornadoes only. What a list!", [], False),
        ("Were roads in SD-0001 hit harder than other infrastructure?",
         [where("id", "eq", "SD-0001")], True),
        ("How many flash flood reports are there?",
         [where("event_type", "in", ["Flash Flood", "Flood"])], False),
        ("How many reports were there excluding tornadoes and hail?",
         [where("event_type", "ne", "Tornado"), where("event_type", "ne", "Hail")], True),
        ("How many reports were there excluding tornadoes and hail?",
         [where("event_type", "ne", "Tornado"), where("event_type", "eq", "Hail")], False),
        ("How many tornado reports are there among SD-0001 and SD-0002?",
         [where("id", "in", ["SD-0001", "SD-0002"])], False),
        ("Was SD-0001 a tornado?", [where("id", "eq", "SD-0001")], True),
        ("How many reports had more than 2 injuries?",
         [where("injuries", "gt", 2), where("id", "eq", "SD-0002")], False),
        ("Was report 1 deadlier than any other report?", [where("id", "eq", "SD-0001")], False),
        ("How many deaths were there in report number 12?", [where("id", "eq", "SD-0012")], True),
        ("How many deaths were there in reports 12 & 14?",
         [where("id", "in", ["SD-0012", "SD-0014"])], True),
        ("How many deaths were there in reports 12 and 14?", [where("id", "eq", "SD-0012")], False),
        ("Was SD-0012 a Hail event?", [where("id", "eq", "SD-0012")], True),
        ("How many reports were there excluding tornadoes?",
         [where("event_type", "ne", "Tornado"), where("event_type", "ne", "Hail")], False),
        ("How many reports weren't tornadoes?", [where("event_type", "ne", "Tornado")], True),
        ("How many tornado and hail reports were there?",
         [where("event_type", "in", ["Tornado"]), where("event_type", "in", ["Hail"])], False),
        ("How many reports mention damage along I-57?", [], True),
        ("How many hail reports 03/15/2025?",
         [where("event_type", "eq", "Hail"), where("date", "gte", "2025-03-15"),
          where("date", "lt", "2025-03-16")], True),
        ("How many deaths were there in reports 12, 14, and 57?",
         [where("id", "in", ["SD-0012", "SD-0014"])], False),
        ("How many deaths were there in SD-0012?", [where("id", "eq", "SD-12")], False),
        ("Of reports 12 and 14, which was a Hail event?",
         [where("id", "in", ["SD-0012", "SD-0014"])], False),
        ("How many hail reports were there excluding tornadoes?",
         [where("event_type", "eq", "Hail"), where("event_type", "ne", "Tornado"),
          where("event_type", "ne", "Hail")], False),
    ],
)
def test_filters_must_fit_the_conditions_in_the_question(prepared, question, filters, accepted):
    plan = PLAN | {"operation": "count_reports", "filters": filters}
    if accepted:
        assert ask(question, prepared, Script(plan)).route == "analytical"
    else:
        with pytest.raises(PlanError):
            ask(question, prepared, Script(plan, plan))


TEXAS, DEATHS = where("state", "eq", "Texas"), where("deaths", "gt", 0)
YEAR = [where("date", "gte", "2025-01-01"), where("date", "lt", "2026-01-01")]


@pytest.mark.parametrize(
    ("question", "filters", "share", "accepted"),
    [
        ("What percentage of Texas reports recorded deaths?", [TEXAS], [DEATHS], True),
        ("What percentage of Texas reports recorded deaths?", [], [TEXAS, DEATHS], False),
        ("What percentage of Texas reports recorded deaths?", [TEXAS], [TEXAS, DEATHS], True),
        ("What percentage of Texas reports recorded deaths?", [DEATHS], [TEXAS], False),
        ("What percentage of Texas reports recorded deaths?", [TEXAS, DEATHS], [DEATHS], True),
        ("What percentage of reports with deaths were from Texas?", [DEATHS], [TEXAS], True),
        ("What percentage of reports were from Texas?", [], [TEXAS], True),
        ("What percentage of reports came from Texas and had deaths?", [], [TEXAS, DEATHS], True),
        ("What percentage of the reports in 2025 came in March?", YEAR, MARCH, True),
        ("What percentage of the reports in 2025 came in March?", YEAR, APRIL, False),
        ("What percentage of reports with at least one death recorded exactly one death?",
         [where("deaths", "gte", 1)], [where("deaths", "eq", 1)], True),
        ("What percentage of reports came from Texas?", [where("state", "eq", "texas")], [TEXAS],
         False),
        ("What percentage of reports with injuries had deaths?", [],
         [where("injuries", "gt", 0), DEATHS], False),
        ("What percentage of reports with winds over 60 mph had deaths?", [],
         [where("wind_speed_mph", "gt", "60 mph"), DEATHS], False),
        ("What percentage of March reports had deaths?", MARCH, [DEATHS], True),
        ("What percentage of March reports had deaths?", [DEATHS], MARCH, False),
    ],
)
def test_a_percentage_keeps_its_group_apart_from_its_condition(
    prepared, question, filters, share, accepted
):
    plan = PLAN | {"operation": "percentage", "filters": filters, "percentage_of": share}
    if accepted:
        answer = ask(question, prepared, Script(plan))
        expected = {
            "at least": 100, "and had": 20, "came in": 60, "recorded": 50, "with": 100, "were": 40,
            "March": Decimal(100) / 3,
        }
        assert answer.computed.value == next(v for k, v in expected.items() if k in question)
    else:
        with pytest.raises(PlanError):
            ask(question, prepared, Script(plan, plan))


def test_a_count_uses_its_condition_as_a_filter_wherever_the_plan_puts_it(prepared):
    answer = run(
        prepared, question="How many Texas reports had deaths?", operation="count_reports",
        filters=[TEXAS], percentage_of=[DEATHS],
    )
    assert answer.matching_report_ids == ["T-3"]


def test_malformed_plans_get_the_normal_repair(prepared):
    good = PLAN | {"operation": "count_reports"}
    for bad in (
        {"operation": []},
        {"operation": "maximum", "metric": "wind_speed_mph", "limit": True},
        {"route": "retrieval", "retrieval_query": ["x"]},
        {"route": "retrieval", "retrieval_query": "x", "filters": [where("damaged", "in", 3)]},
        {"route": "retrieval", "retrieval_query": "x", "filters": [{"field": "damaged", "op": "eq"}]},
        {"operation": "count_reports", "filters": [where("deaths", "gt", "9" * 60)]},
    ):
        question = f"More than {'9' * 60} deaths?" if bad.get("operation") == "count_reports" else "A question?"
        script = Script(PLAN | bad, good)
        try:
            assert ask(question, prepared, script).computed.value == 5
        except PlanError:
            assert question != "A question?"  # the good plan drops the figure, so it is refused too
        assert len(script.messages) == 2


def test_an_asset_exclusion_is_not_turned_into_a_search_word(prepared):
    plan = PLAN | {
        "route": "retrieval", "retrieval_query": "damage",
        "filters": [where("damaged", "ne", "homes")],
    }
    with pytest.raises(PlanError, match="cannot filter by damaged"):
        ask("Describe the damage where homes were not damaged.", prepared, Script(plan, plan))


def test_a_text_search_can_describe_a_total_loss(prepared):
    answer = run(
        prepared, claims(("T-1", "a barn")), question="What caused the total loss of the barn?",
        route="retrieval", retrieval_query="barn",
    )
    assert answer.status == "answerable"


@pytest.mark.parametrize(
    ("question", "refused"),
    [
        ("What was the total loss from storms in dollars?", True),
        ("What were the total losses?", True),
        ("Describe the total loss from tornadoes in Kansas.", False),
        ("Describe the largest tree that fell.", False),
        ("What was the highest reported wind gust?", True),
    ],
)
def test_only_calculations_are_refused_as_a_text_search(question, refused):
    assert bool(checks._COMPARISON.search(question)) == refused


def test_a_text_search_cannot_answer_a_comparison(prepared):
    search = PLAN | {"route": "retrieval", "retrieval_query": "largest hail"}
    exact = PLAN | {"operation": "maximum", "metric": "hail_size_in"}
    answer = ask("What was the biggest hail?", prepared, Script(search, exact))
    assert answer.computed.value == Decimal("1.75")


@pytest.mark.parametrize(
    ("question", "op", "expected"),
    [
        ("Winds over 69 mph?", "gte", []),
        ("Winds of at least 69 mph?", "gt", ["T-1", "T-2"]),
        ("Winds of 69 mph or more?", "gte", ["T-1", "T-2"]),
        ("Winds of 69+ mph?", "gt", ["T-1", "T-2"]),
        ("Which reports from Ford County had winds <= 69 mph?", "lt", ["T-1", "T-2"]),
        ("Which reports from Ford County had winds < 69 mph?", "lt", []),
        ("Winds of no more than 69 mph?", "lte", ["T-1", "T-2"]),
        ("Winds over 69 mph?", "lt", None),
        ("Winds under 69 mph?", "gte", None),
    ],
)
def test_boundary_wording_decides_whether_the_limit_is_included(prepared, question, op, expected):
    plan = {"operation": "count_reports", "filters": [where("wind_speed_mph", op, "69 mph")]}
    if expected is None:
        with pytest.raises(PlanError, match="the question asks for"):
            ask(question, prepared, Script(PLAN | plan, PLAN | plan))
    else:
        assert ask(question, prepared, Script(PLAN | plan)).matching_report_ids == expected


def test_one_repair_then_a_processing_error(prepared):
    bad = PLAN | {"operation": "count_reports", "filters": [where("event_type", "eq", "Storm")]}
    good = PLAN | {"operation": "count_reports"}
    script = Script(bad, good)
    assert ask("How many?", prepared, script).computed.value == 5
    assert "'Storm' is not a value of event_type" in script.messages[1][-1]["content"]
    with pytest.raises(PlanError):
        ask("How many?", prepared, Script("not json", bad))
    with pytest.raises(ProviderError):
        ask("How many?", prepared, Script(ProviderError("stopped")))
    with pytest.raises(ValueError):
        ask("  ", prepared, Script())


def test_clarification_and_unsupported_stop_before_any_result(prepared):
    asked = run(prepared, route="clarification", clarification="Do you mean damage or deaths?")
    assert (asked.status, asked.answer) == (
        "needs_clarification", "Do you mean damage or deaths?",
    )
    refused = run(prepared, route="unsupported", unsupported_reason="prediction")
    assert (refused.status, refused.computed, refused.match_scope) == ("unanswerable", None, None)
    assert refused.matching_report_ids == refused.sources == []


# --- Reading narratives ------------------------------------------------------------------


def test_retrieval_filters_first_and_cites_exact_words(prepared):
    reply = claims(("T-1", "destroyed two homes"))
    script = Script(
        PLAN | {
            "route": "retrieval", "retrieval_query": "tornado damage",
            "filters": [where("state", "eq", "Kansas")],
        },
        reply,
    )
    answer = ask("Describe the damage in Kansas.", prepared, script)
    assert (answer.status, answer.match_scope) == ("answerable", "ranked")
    assert answer.eligible_report_ids == ["T-1", "T-2"]
    assert answer.contributing_report_ids == ["T-1"]
    assert answer.answer.startswith(f"The reports say:\n- T-1: “{FIRST}”")
    assert (answer.sources[0].quote, answer.computed) == (FIRST, None)
    assert "T-3" not in script.messages[1][1]["content"]  # a Texas tornado is never offered


def test_ranked_sample_is_labeled(prepared, monkeypatch):
    monkeypatch.setitem(ask.__globals__, "TOP_K", 1)
    reply = claims(("T-5", "a driver was rescued by boat"))
    answer = run(prepared, reply, route="retrieval", retrieval_query="rescued by boat")
    assert answer.matching_report_ids == ["T-5"]
    assert "1 of 5 reports" in answer.limitations[0]


@pytest.mark.parametrize(
    ("question", "plan", "accepted"),
    [
        ("Which event type had the most reports other than tornadoes?",
         {"operation": "count_reports", "group_by": ["event_type"], "sort": "desc", "limit": 1},
         False),
        ("Which event type had the most reports?",
         {"operation": "count_reports", "group_by": ["event_type"], "sort": "desc", "limit": 1},
         True),
        ("What was the largest hail in hail reports?",
         {"operation": "maximum", "metric": "hail_size_in"}, False),
        ("What was the largest hail in Texas?",
         {"operation": "maximum", "metric": "hail_size_in", "filters": [where("state", "eq", "Texas")]},
         True),
        ("What was the highest wind speed in the Thunderstorm Wind category?",
         {"operation": "maximum", "metric": "wind_speed_mph"}, False),
        ("Which state had the most hail reports?",
         {"operation": "count_reports", "group_by": ["state", "event_type"], "sort": "desc"}, False),
        ("What was the highest wind speed for reports of thunderstorm winds?",
         {"operation": "maximum", "metric": "wind_speed_mph"}, False),
    ],
)
def test_a_measure_or_group_covers_an_event_only_where_the_question_allows(
    prepared, question, plan, accepted
):
    plan = PLAN | plan
    if accepted:
        assert ask(question, prepared, Script(plan)).route == "analytical"
    else:
        with pytest.raises(PlanError, match="Tornado|Hail|Thunderstorm Wind"):
            ask(question, prepared, Script(plan, plan))


@pytest.mark.parametrize(
    ("question", "ids"),
    [
        ("Was report 12 deadlier than any other report?", ["SD-0012"]),
        ("How many injuries did reports 12 and 14 record?", ["SD-0012", "SD-0014"]),
    ],
)
def test_a_text_search_of_named_reports_cannot_compare_or_count(prepared, question, ids):
    plan = PLAN | {"route": "retrieval", "retrieval_query": "injuries",
                   "filters": [where("id", "in", ids)]}
    with pytest.raises(PlanError):
        ask(question, prepared, Script(plan, plan))
    excluded = plan | {"filters": [where("id", "ne", "SD-0012")]}
    with pytest.raises(PlanError):
        ask("How many people died excluding report SD-0012?", prepared, Script(excluded, excluded))


def test_a_text_search_may_compare_parts_of_one_report(prepared):
    plan = PLAN | {"route": "retrieval", "retrieval_query": "roads closed",
                   "filters": [where("id", "eq", "SD-0001")]}
    question = "Why were some roads in report 1 closed longer than the others?"
    assert ask(question, prepared, Script(plan, claims())).route == "retrieval"


@pytest.mark.parametrize(
    ("filters", "percentage_of", "accepted"),
    [
        ([where("state", "in", ["Kansas", "Texas"])], [where("state", "eq", "Texas")], True),
        ([], [where("event_type", "in", ["Tornado"]), where("event_type", "in", ["Hail"])], False),
    ],
)
def test_filters_on_one_field_must_hold_together_within_each_group(
    prepared, filters, percentage_of, accepted
):
    plan = PLAN | {"operation": "percentage", "filters": filters, "percentage_of": percentage_of}
    question = (
        "What percentage of reports in Kansas or Texas were in Texas?" if accepted
        else "What percentage of reports were tornadoes or hail?"
    )
    if accepted:
        assert ask(question, prepared, Script(plan)).route == "analytical"
    else:
        with pytest.raises(PlanError):
            ask(question, prepared, Script(plan, plan))


def test_the_description_of_a_hybrid_question_names_no_event_to_filter(prepared):
    plan = PLAN | HYBRID | {"operation": "count_reports", "metric": None,
                            "filters": [where("damaged", "eq", "homes")]}
    for question in ("How many reports recorded damaged homes? What role did flood water play?",
                     "How many reports recorded damaged homes, and how did floods matter?",
                     "How many reports recorded damaged homes? Please describe what the flood did.",
                     "How many reports recorded damaged homes? Can you explain what floods did?"):
        answer = ask(question, prepared, Script(plan, claims(("T-1", "destroyed two homes"))))
        assert answer.route == "hybrid"


def test_a_group_by_a_field_of_the_event_selects_the_event(prepared):
    plan = PLAN | {"operation": "sum", "metric": "deaths", "group_by": ["tornado_rating"]}
    assert ask("Total deaths for each tornado rating?", prepared, Script(plan)).route == "analytical"


def test_an_answer_says_which_words_of_the_question_the_passages_leave_open(prepared):
    question = "What was destroyed, and what did officials do about the homes?"
    plan = {"route": "retrieval", "retrieval_query": "homes"}
    reply = claims(("T-1", "destroyed two homes"), missing="What did   officials do about the homes")
    found = run(prepared, reply, question=question, **plan)
    assert found.answer.split("\n")[2] == (
        "The passages above do not answer: “what did officials do about the homes”."
    )
    assert found.status == "partially_answerable"
    hybrid = run(prepared, claims(("T-3", "hail broke windows"), missing="what broke"),
                 question="Where was the highest damage, and what broke?", **HYBRID)
    assert "do not answer" not in hybrid.answer  # it may name the calculated part
    for bad in ("what officials did next. The governor ordered an evacuation", question,
                "x" * 151):
        shown = run(prepared, claims(("T-1", "destroyed two homes"), missing=bad),
                    question=question, **plan)
        assert "do not answer" not in shown.answer and shown.status == "answerable"
    for reply in ({"claims": [{"report_id": "T-1", "quote": "destroyed two homes"}]},
                  claims(("T-1", "destroyed two homes"), missing=[])):
        assert run(prepared, reply, question=question, **plan).status == "answerable"


@pytest.mark.parametrize(
    ("missing", "typed", "shown"),
    [
        ("who paid", "İdaho: who paid?", "who paid"),
        ("aid", "Who paid?", None),  # only whole words
        ("what about the evacuation", "And what else?", None),  # words of a rewritten follow-up
        ("WHO PAID", "What broke, and who paid?", "who paid"),
        ("t the bridge reopen", "What broke, and why didn’t the bridge reopen?", None),
        ("flooding causes", "Was the damage from flooding or non-flooding causes?", None),
        ("flooding causes", "Was the damage from non\u2011flooding causes?", None),
    ],
)
def test_only_whole_words_that_the_user_typed_are_shown_as_left_open(missing, typed, shown):
    assert ask.__globals__["_gap"](missing, typed) == shown


def test_search_miss_still_reads_reports_before_abstaining(prepared):
    answer = run(prepared, claims(), route="retrieval", retrieval_query="zzz")
    assert (answer.status, answer.matching_report_ids) == ("unanswerable", [])
    assert answer.answer.startswith("The eligible reports do not describe this.")


def test_bad_claims_are_dropped_and_repaired_once(prepared):
    good = ("T-1", "destroyed two homes")
    invented = ("T-1", "destroyed ten homes")
    plan = {"route": "retrieval", "retrieval_query": "homes destroyed"}
    mixed = run(prepared, claims(good, invented), **plan)
    assert (len(mixed.sources), mixed.status) == (1, "answerable")
    assert any("left out" in note for note in mixed.limitations)
    assert run(prepared, claims(invented), claims(good), **plan).status == "answerable"
    with pytest.raises(EvidenceError):
        run(prepared, claims(invented), claims(invented), **plan)


@pytest.mark.parametrize("query", ["tornado", "zzz"])
def test_a_failed_explanation_is_an_error_and_not_an_answer(prepared, query):
    with pytest.raises(ProviderError):
        run(prepared, ProviderError("stopped"), route="retrieval", retrieval_query=query)


def test_text_search_keeps_reports_with_an_unknown_event_type(prepared):
    reply = claims(("T-5", "Flood water covered a road"))
    answer = run(
        prepared, reply, route="retrieval", retrieval_query="flood road",
        filters=[where("event_type", "eq", "Flood")],
    )
    assert (answer.status, answer.eligible_report_ids) == ("answerable", ["T-5"])
    assert "searched too" in answer.limitations[0]


@pytest.mark.parametrize(
    ("quote", "shown"),
    [
        ("Homes were damaged", "Homes were damaged near St. Paul, but none were destroyed."),
        ("were destroyed", "Homes were damaged near St. Paul, but none were destroyed."),
        ("Paul, but none", "Homes were damaged near St. Paul, but none were destroyed."),
        ("destroyed. A barn fell", None),
        ("A barn fell.", "A barn fell."),
        ("a barn fell", "exact excerpt"),
        (" ", "blank"),
    ],
)
def test_an_answer_shows_full_sentences_of_the_report(quote, shown):
    text = "Homes were damaged near St. Paul, but none were destroyed. A barn fell."
    claim = Claim(report_id="T-1", quote=quote)
    if shown is None:
        assert passage(claim, {"T-1": text}) == text
    elif shown.endswith("."):
        assert passage(claim, {"T-1": text}) == shown
    else:
        with pytest.raises(ValueError, match=shown):
            passage(claim, {"T-1": text})


def test_a_quote_from_another_report_is_refused():
    with pytest.raises(ValueError, match="not one of"):
        passage(Claim(report_id="T-9", quote="x"), {"T-1": "x"})


# --- Hybrid ------------------------------------------------------------------------------

HYBRID = {
    "route": "hybrid", "operation": "maximum", "metric": "property_damage_usd",
    "retrieval_query": "windows broke",
}


def test_hybrid_reads_only_the_reports_behind_the_result(prepared):
    script = Script(
        PLAN | HYBRID, claims(("T-3", "hail broke windows"))
    )
    answer = ask("Where was the highest damage, and what broke?", prepared, script)
    assert (answer.status, answer.match_scope) == ("answerable", "exact")
    assert answer.computed.value == Decimal("250000.5")
    assert answer.contributing_report_ids == ["T-3"]
    assert "“Golf ball size hail broke windows.”" in answer.answer
    assert "T-2" not in script.messages[1][1]["content"]
    assert {s.field_or_claim for s in answer.sources} == {
        "property_damage_usd", "description",
    }


def test_hybrid_describes_the_whole_winning_group(prepared):
    script = Script(
        PLAN | HYBRID | {"operation": "sum", "group_by": ["state"], "sort": "desc", "limit": 1},
        claims(("T-4", "A tornado crossed a field")),
    )
    answer = ask("Which state had the most damage, and what happened?", prepared, script)
    assert [g.key for g in answer.computed.groups] == [{"state": "Texas"}]
    assert answer.computed.groups[0].contributing_report_ids == ["T-3"]
    assert answer.contributing_report_ids == ["T-3", "T-4"]
    read = script.messages[1][1]["content"]
    assert "T-3" in read and "T-4" in read and "T-2" not in read


def test_hybrid_maximum_by_state_describes_the_winning_state(prepared):
    script = Script(
        PLAN | HYBRID | {"group_by": ["state"], "sort": "desc", "limit": 1},
        claims(("T-4", "A tornado crossed a field")),
    )
    question = "Which state had the highest single damage amount, and what else happened there?"
    answer = ask(question, prepared, script)
    assert answer.computed.groups[0].contributing_report_ids == ["T-3"]
    assert answer.status == "answerable"
    read = script.messages[1][1]["content"]
    assert read.index("T-3") < read.index("T-4") and "T-2" not in read


def test_hybrid_keeps_the_calculated_part_if_reading_fails(prepared):
    answer = run(prepared, ProviderError("stopped"), **HYBRID)
    assert answer.status == "partially_answerable"
    assert answer.computed.value == Decimal("250000.5")
    assert any("only the calculated part" in note for note in answer.limitations)
