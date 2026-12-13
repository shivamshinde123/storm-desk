"""Questions answered end to end with a scripted model. All reports are synthetic."""

import datetime as dt
import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend import store
from backend.ingestion.normalize import question_value
from backend.llm.ollama import ProviderError
from backend.schemas.extraction import ExtractionResult, FieldResult, Identity
from backend.schemas.plan import Claim, Plan
from backend.schemas.storm import SourceReport, StormRecord
from backend.workflow.ask import EvidenceError, ask, check_claim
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
        "Flood water covered a road and a driver was rescued by boat.", {}, {},
        {"event_type": "ambiguous"},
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
        fields |= {name: FieldResult(status=status) for name, status in unsettled.items()}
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


def run(prepared, *claims, **plan):
    """Ask with one scripted plan, and then scripted synthesis replies."""
    script = Script(PLAN | plan, *claims)
    result = ask("A question?", prepared, script)
    assert not script.replies, "not every scripted reply was used"
    return result


def claims(*items):
    return {"claims": [dict(zip(("report_id", "quote", "statement"), i, strict=True))
                       for i in items]}


# --- Exact analytics ---------------------------------------------------------------------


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
    assert "3 of 5 reports have no usable value" in stated.limitations[0]
    assert run(prepared, **plan, complete=True).status == "partially_answerable"


def test_no_known_value_is_unanswerable_and_never_zero(prepared):
    answer = run(
        prepared, operation="sum", metric="injuries", filters=[where("state", "eq", "Texas")]
    )
    assert (answer.status, answer.computed.value) == ("unanswerable", None)
    assert answer.matching_report_ids == ["T-3", "T-4"]
    assert "For 1 of them, extraction was incomplete" in answer.limitations[0]


def test_average_divides_by_known_values(prepared):
    answer = run(prepared, operation="average", metric="deaths")
    assert (answer.computed.value, answer.computed.known_reports) == (Decimal("0.5"), 2)
    assert answer.answer.startswith("The average number of deaths is 0.5, over the 2 reports that state it.")


def test_percentage_shows_both_denominators(prepared):
    answer = run(prepared, operation="percentage", percentage_of=[where("deaths", "gt", 0)])
    computed = answer.computed
    assert (computed.value, computed.satisfying_reports, computed.known_reports) == (50, 1, 2)
    assert answer.answer.startswith("50%: 1 of the 2 reports")
    assert "the known cases are 20%" in answer.limitations[0]
    assert answer.contributing_report_ids == ["T-1", "T-3"]  # an explicit zero counts


def test_filter_on_an_extracted_field_discloses_what_it_could_not_check(prepared):
    answer = run(prepared, operation="count_reports", filters=[where("deaths", "gte", 1)])
    assert (answer.matching_report_ids, answer.computed.undetermined_reports) == (["T-3"], 3)
    assert answer.limitations[0].startswith("3 reports could not be checked")
    assert answer.sources[0].quote == "One person died"


def test_damaged_asset_filter_separates_no_from_unknown(prepared):
    homes = run(prepared, operation="count_reports", filters=[where("damaged", "eq", "Homes")])
    # T-2 names another asset, so it is a no. T-3, T-4 and T-5 name none.
    assert (homes.matching_report_ids, homes.computed.undetermined_reports) == (["T-1"], 3)
    assert [s.quote for s in homes.sources] == ["destroyed two homes"]
    others = run(prepared, operation="count_reports", filters=[where("damaged", "ne", "homes")])
    assert (others.matching_report_ids, others.computed.undetermined_reports) == (["T-2"], 3)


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
        filters=[where("id", "eq", "t-1")],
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
        ("deaths", "two", "2"),
    ],
)
def test_question_values_use_the_extraction_rules(field, raw, expected):
    assert question_value(field, raw) == Decimal(expected)


@pytest.mark.parametrize(
    ("field", "raw"), [("wind_speed_mph", "fast"), ("deaths", "-1"), ("deaths", "1.5")]
)
def test_unreadable_question_values_are_errors(field, raw):
    with pytest.raises(ValueError):
        question_value(field, raw)


@pytest.mark.parametrize(
    ("question", "field", "raw", "accepted"),
    [
        ("Hail of golf ball size or larger?", "hail_size_in", "golf ball", True),
        ("Hail of golf ball size or larger?", "hail_size_in", "1.75", False),
        ("Hail of ping pong ball size?", "hail_size_in", 1.5, False),
        ("Winds over 50 knots?", "wind_speed_mph", "50 knots", True),
        ("Winds over 50kts?", "wind_speed_mph", "50", False),
        ("Winds over 50 knots?", "wind_speed_mph", "57.5 mph", False),
        ("Winds over 50?", "wind_speed_mph", 50, True),
        ("Damage above $10,000?", "property_damage_usd", 10000, True),
        ("More than two deaths?", "deaths", 2, True),
        ("Reports with deaths?", "deaths", 0, True),
    ],
)
def test_a_value_that_the_question_does_not_state_is_refused(
    prepared, question, field, raw, accepted
):
    plan = PLAN | {"operation": "count_reports", "filters": [where(field, "gte", raw)]}
    if accepted:
        assert ask(question, prepared, Script(plan)).status == "answerable"
    else:
        with pytest.raises(PlanError):
            ask(question, prepared, Script(plan, plan))


def test_hail_comparison_filters_convert_and_unsupported_ones_ask(prepared):
    def hail(size):
        return run(
            prepared, operation="count_reports", filters=[where("hail_size_in", "gte", size)]
        )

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
        {"route": "retrieval", "retrieval_query": "x", "operation": "count_reports"},
        {"route": "dynamic_analytics"},
        {"route": "clarification"},
        {"route": "unsupported"},
    ],
)
def test_invalid_plans_are_rejected(change):
    with pytest.raises(ValidationError):
        Plan.model_validate(PLAN | change)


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
    reply = claims(("T-1", "destroyed two homes", "Two homes were destroyed."))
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
    assert answer.answer.startswith("- T-1: Two homes were destroyed.")
    assert (answer.sources[0].quote, answer.computed) == ("destroyed two homes", None)
    assert "T-3" not in script.messages[1][1]["content"]  # a Texas tornado is never offered


def test_ranked_sample_is_labeled(prepared, monkeypatch):
    monkeypatch.setitem(ask.__globals__, "TOP_K", 1)
    reply = claims(("T-5", "a driver was rescued by boat", "A driver was rescued by boat."))
    answer = run(prepared, reply, route="retrieval", retrieval_query="rescued by boat")
    assert answer.matching_report_ids == ["T-5"]
    assert "1 of 5 reports" in answer.limitations[0]


def test_search_miss_still_reads_reports_before_abstaining(prepared):
    answer = run(prepared, claims(), route="retrieval", retrieval_query="zzz")
    assert (answer.status, answer.matching_report_ids) == ("unanswerable", [])
    assert answer.answer.startswith("The eligible reports do not describe this.")


def test_bad_claims_are_dropped_and_repaired_once(prepared):
    good = ("T-1", "destroyed two homes", "Two homes were destroyed.")
    invented = ("T-1", "destroyed ten homes", "Ten homes were destroyed.")
    plan = {"route": "retrieval", "retrieval_query": "homes destroyed"}
    mixed = run(prepared, claims(good, invented), **plan)
    assert (len(mixed.sources), mixed.status) == (1, "answerable")
    assert any("left out" in note for note in mixed.limitations)
    assert run(prepared, claims(invented), claims(good), **plan).status == "answerable"
    failed = run(prepared, claims(invented), claims(invented), **plan)
    assert (failed.status, failed.sources) == ("partially_answerable", [])
    assert "T-1" in failed.answer


def test_failed_reading_without_search_hits_is_an_error(prepared):
    with pytest.raises(ProviderError):
        run(prepared, ProviderError("stopped"), route="retrieval", retrieval_query="zzz")


@pytest.mark.parametrize(
    ("claim", "problem"),
    [
        (("T-1", "destroyed two homes", "Two homes were destroyed."), None),
        (("T-1", "No deaths occurred", "Nobody died, as no deaths occurred."), None),
        (("T-9", "destroyed two homes", "Two homes were destroyed."), "not one of"),
        (("T-1", "Destroyed two homes", "Two homes were destroyed."), "exact excerpt"),
        (("T-1", "destroyed two homes", "Three homes were destroyed."), "number"),
        (("T-1", "winds of 60 knots", "Winds reached 69 mph."), "number"),
        (("T-1", "No deaths occurred", "Deaths occurred."), "negation"),
        (("T-1", "a barn", "Homes collapsed."), "wording"),
        (("T-1", "a barn", " "), "blank"),
    ],
)
def test_claim_checks(claim, problem):
    report_id, quote, statement = claim
    found = check_claim(
        Claim(report_id=report_id, quote=quote, statement=statement), {"T-1": REPORTS["T-1"][4]}
    )
    assert found is None if problem is None else problem in found


# --- Hybrid ------------------------------------------------------------------------------

HYBRID = {
    "route": "hybrid", "operation": "maximum", "metric": "property_damage_usd",
    "retrieval_query": "windows broke",
}


def test_hybrid_reads_only_the_reports_behind_the_result(prepared):
    script = Script(
        PLAN | HYBRID, claims(("T-3", "hail broke windows", "Hail broke windows."))
    )
    answer = ask("Where was the highest damage, and what broke?", prepared, script)
    assert (answer.status, answer.match_scope) == ("answerable", "exact")
    assert answer.computed.value == Decimal("250000.5")
    assert answer.contributing_report_ids == ["T-3"]
    assert "Hail broke windows." in answer.answer
    assert "T-2" not in script.messages[1][1]["content"]
    assert {s.field_or_claim for s in answer.sources} == {
        "property_damage_usd", "Hail broke windows.",
    }


def test_hybrid_keeps_the_calculated_part_if_reading_fails(prepared):
    answer = run(prepared, ProviderError("stopped"), **HYBRID)
    assert answer.status == "partially_answerable"
    assert answer.computed.value == Decimal("250000.5")
    assert any("only the calculated part" in note for note in answer.limitations)
