"""Deterministic evidence checks and normalization. All narratives are synthetic."""

from decimal import Decimal

import pytest

from backend.ingestion.normalize import (
    normalize_count,
    normalize_damaged,
    normalize_event,
    normalize_maximum,
    normalize_money,
    normalize_rating,
    normalize_summary,
    parse_number,
)
from backend.schemas.extraction import (
    AssetCandidate,
    CountCandidate,
    Measurement,
    MoneyCandidate,
    RatingCandidate,
)


def measure(quote, low, high=None, unit=None, context="observed", qualifier=None):
    return Measurement(
        quote=quote,
        raw_value=low,
        raw_high=high,
        raw_unit=unit,
        qualifier=qualifier,
        context=context,
    )


def wind(text, *items):
    return normalize_maximum(text, [measure(*item) for item in items], "wind")


def hail(text, *items):
    return normalize_maximum(text, [measure(*item) for item in items], "hail")


def count(text, field, *items):
    candidates = [CountCandidate(quote=q, raw_value=r, qualifier=None) for q, r in items]
    return normalize_count(text, candidates, field)


def money(text, *items):
    return normalize_money(
        text,
        [
            MoneyCandidate(quote=q, raw_value=r, raw_unit=u, qualifier=None, context=c)
            for q, r, u, c in items
        ],
    )


def rating(text, *items):
    return normalize_rating(text, [RatingCandidate(quote=q, raw_value=r) for q, r in items])


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("1,234.50", "1234.50"),
        ("1 3/4", "1.75"),
        ("2½", "2.5"),
        ("twenty-five", "25"),
        ("one-half", "0.5"),
        ("two and a half", "2.5"),
        ("12,34", None),
        ("1/0", None),
        ("several", None),
        ("nan", None),
        ("-5", None),
    ],
)
def test_parses_only_unambiguous_numbers(raw, value):
    assert parse_number(raw) == (None if value is None else Decimal(value))


def test_points_a_misquote_at_the_real_sentence():
    text = "A gust hit. No injuries or damage were reported."
    result = count(text, "injuries", ("No injuries were reported", "No"))
    assert result.status == "failed"
    assert "'No injuries or damage were reported.'" in result.repairs[0]


# --- Wind


@pytest.mark.parametrize(
    ("text", "item", "value"),
    [
        ("Gusts hit 60 knots.", ("60 knots", "60", None, "knots"), "69.00"),
        ("A 67kt gust.", ("67kt gust", "67", None, "kt"), "77.05"),
        ("Winds of 39 to 48 KTS.", ("39 to 48 KTS", "39", "48", "KTS"), "55.20"),
        ("Winds of 39 to 48 knots.", ("39 to 48 knots", "39 to 48", None, "knots"), "55.20"),
        ("Winds hit 60 miles per hour.", ("60 miles per hour", "60", None, "miles per hour"), "60"),
        ("Wind 20\ufffd25 mph.", ("20\ufffd25 mph", "20", "25", "mph"), "25"),
    ],
)
def test_converts_wind_exactly(text, item, value):
    result = wind(text, item)
    assert (result.status, result.value, result.quote) == ("known", Decimal(value), item[0])


def test_compares_wind_after_conversion():
    text = "One gust was 65 mph. Another gust was 60 knots."
    result = wind(text, ("65 mph", "65", None, "mph"), ("60 knots", "60", None, "knots"))
    assert (result.value, result.quote) == (Decimal("69.00"), "60 knots")
    assert [c.value for c in result.candidates] == [65, 69]


@pytest.mark.parametrize(
    ("text", "item", "problem"),
    [
        ("Gust of 65 mph.", ("gust of 65 mph", "65", None, "mph"), "not an exact excerpt"),
        ("Gust of 65 mph.", ("Gust of 65 mph", "56", None, "mph"), "does not state"),
        ("Gust of 165 mph.", ("Gust of 165 mph", "65", None, "mph"), "does not state"),
        ("Gust of 48 knots.", ("Gust of 48 knots", "48", None, "mph"), "does not state"),
        ("Gusts 65 mph and 50 knots.", ("65 mph and 50 knots", "65", None, "knots"), "does not"),
        ("Winds of 55-60 mph.", ("55-60 mph", "55", None, "mph"), "both ends"),
        ("Gusts 79 mph, 50 mph.", ("79 mph, 50 mph", "79", "50", "mph"), "does not state"),
        ("Gust of 65 mph.", ("Gust of 65", "65", None, None), "raw_unit is missing"),
        ("The car hit a tree at 65 mph.", ("at 65 mph", "65", None, "mph"), "do not describe wind"),
        ("The storm, moving at 45 mph, had wind.", ("at 45 mph", "45", None, "mph"), "movement"),
    ],
)
def test_rejects_wind_that_the_quote_does_not_support(text, item, problem):
    result = wind(text, item)
    assert (result.status, result.value) == ("failed", None)
    assert problem in result.repairs[0]


def test_one_invalid_candidate_leaves_the_maximum_unresolved():
    text = "Gusts of 50 mph and 60 mph."
    result = wind(text, ("50 mph", "50", None, "mph"), ("70 mph", "70", None, "mph"))
    assert (result.status, result.value) == ("failed", None)
    assert result.candidates[0].value == 50


def test_requires_a_larger_unlisted_wind_to_be_addressed():
    text = "A gust of 50 mph. Later a gust of 60 knots."
    result = wind(text, ("50 mph", "50", None, "mph"))
    assert (result.status, result.value) == ("ambiguous", None)
    assert "60 knots" in result.repairs[0]


def test_excludes_forecasts_and_thresholds():
    text = "A gust reached 50 mph. The forecast was for 80 mph."
    observed = ("50 mph", "50", None, "mph")
    result = wind(text, observed, ("80 mph", "80", None, "mph", "forecast"))
    assert (result.status, result.value, result.review) == ("known", 50, True)
    # If the model calls it observed, the wording keeps it from winning silently.
    assert wind(text, observed, ("80 mph", "80", None, "mph")).status == "ambiguous"


def test_keeps_limit_wording_from_the_narrative():
    lower = wind("Winds were greater than 210 mph.", ("210 mph", "210", None, "mph"))
    assert (lower.value, lower.notes) == (210, ["stated as a lower bound"])
    upper = wind("Winds stayed below 10 mph.", ("10 mph", "10", None, "mph"))
    assert (upper.status, upper.value) == ("ambiguous", None)


def test_keeps_only_a_verbatim_qualifier():
    text = "An estimated 60 mph gust."
    quote = "estimated 60 mph gust"
    kept = wind(text, (quote, "60", None, "mph", "observed", "estimated"))
    assert kept.candidates[0].qualifier == "estimated"
    dropped = wind(text, (quote, "60", None, "mph", "observed", "measured"))
    assert dropped.candidates[0].qualifier is None
    assert "dropped a qualifier" in dropped.notes[0]
    wrong_case = wind(text, (quote, "60", None, "mph", "observed", "Estimated"))
    assert wrong_case.candidates[0].qualifier is None


def test_an_unsupported_unit_needs_the_narratives_own_equivalent():
    own = "A wind of 50 m/s (112 mph)."
    items = [("50 m/s", "50", None, "m/s"), ("112 mph", "112", None, "mph")]
    assert wind(own, *items).value == 112
    apart = "A wind of 50 m/s. Another wind of 112 mph."
    assert wind(apart, *items).status == "unsupported_normalization"


# --- Hail


@pytest.mark.parametrize(
    ("text", "item", "value"),
    [
        ("Quarter-sized hail fell.", ("Quarter-sized hail", "Quarter", None, None), "1.00"),
        ("Hail like golfballs fell.", ("golfballs", "golfballs", None, None), "1.75"),
        ("Golf-ball size hail.", ("Golf-ball size", "Golf-ball", None, "size"), "1.75"),
        ("Hail the size of baseballs.", ("size of baseballs", "baseballs", None, None), "2.75"),
        ("Hail was 1 3/4 inches wide.", ("1 3/4 inches", "1 3/4", None, "inches"), "1.75"),
        ("Hail of quarter inch size.", ("quarter inch", "quarter", None, "inch"), "0.25"),
        (
            "Hail ran from two inches in diameter to as large as six inches.",
            ("two inches in diameter to as large as six inches", "two", "six", "inches"),
            "6",
        ),
        (
            "Hail from golf ball size to 3.50 inches.",
            ("golf ball size to 3.50 inches", "golf ball", "3.50", "inches"),
            "3.50",
        ),
        # An unsupported lower end cannot raise the maximum.
        ("Dime to quarter size hail.", ("Dime to quarter size", "Dime", "quarter", None), "1.00"),
    ],
)
def test_normalizes_supported_hail(text, item, value):
    result = hail(text, item)
    assert (result.status, result.value) == ("known", Decimal(value))


@pytest.mark.parametrize(
    ("text", "item"),
    [
        ("Hail from golf ball to DVD-size.", ("golf ball to DVD-size", "golf ball", "DVD", None)),
        ("Ping pong ball size hail.", ("Ping pong ball size", "Ping pong ball", None, None)),
        ("Hail was 30 mm wide.", ("30 mm", "30", None, "mm")),
    ],
)
def test_invents_no_hail_conversion(text, item):
    result = hail(text, item)
    assert (result.status, result.value, result.quote) == ("unsupported_normalization", None, None)
    assert item[0] in result.notes[0]


@pytest.mark.parametrize(
    ("text", "known", "unsupported", "value"),
    [
        # Nothing in the text orders the two sizes.
        (
            "Hail measured 3.25 inches. Later, hail up to the size of ping pongs fell.",
            ("3.25 inches", "3.25", None, "inches"),
            ("size of ping pongs", "ping pongs", None, None),
            "3.25",
        ),
        # The range shows only that the unknown top exceeds 1.00, not that it exceeds 1.75.
        (
            "Golf ball size hail fell. Quarter to half dollar size hail fell later.",
            ("Golf ball size hail", "Golf ball", None, None),
            ("Quarter to half dollar size", "Quarter", "half dollar", None),
            "1.75",
        ),
        # The text itself shows larger hail than the known size.
        (
            "Quarter to half dollar size hail fell. Hail of at least quarter size fell later.",
            ("at least quarter size", "quarter", None, None),
            ("Quarter to half dollar size", "Quarter", "half dollar", None),
            None,
        ),
        (
            "Quarter size hail fell. The largest stones were softball size.",
            ("Quarter size hail", "Quarter", None, None),
            ("softball size", "softball", None, None),
            None,
        ),
        (
            "The largest stones were softball size and most were quarter size.",
            ("quarter size", "quarter", None, None),
            ("softball size", "softball", None, None),
            None,
        ),
        (
            "Quarter size hail fell. Softball size stones were the largest.",
            ("Quarter size", "Quarter", None, None),
            ("Softball size", "Softball", None, None),
            None,
        ),
        (
            "Quarter size hail fell. Larger softball size hail fell later.",
            ("Quarter size", "Quarter", None, None),
            ("softball size", "softball", None, None),
            None,
        ),
    ],
)
def test_unsupported_hail_blocks_a_known_size_only_when_the_text_shows_it_is_larger(
    text, known, unsupported, value
):
    result = hail(text, known, unsupported)
    if value is None:
        assert (result.status, result.value) == ("unsupported_normalization", None)
    else:
        assert (result.status, result.value, result.review) == ("known", Decimal(value), True)
        assert result.quote == known[0]
    assert unsupported[0] in result.notes[-1]


def test_an_unresolved_upper_limit_still_blocks_a_smaller_hail_size():
    text = "Hail was 1 inch wide. Other hail was under 2 inches."
    items = [("1 inch", "1", None, "inch"), ("under 2 inches", "2", None, "inches")]
    assert hail(text, *items).status == "ambiguous"


@pytest.mark.parametrize(
    ("raw_value", "raw_high"), [("tennis ball or baseball", None), ("tennis ball", "baseball")]
)
def test_treats_hail_comparisons_joined_with_or_as_alternatives(raw_value, raw_high):
    quote = "Tennis ball or baseball sized hailstones fell"
    result = hail(quote + ".", (quote, raw_value, raw_high, None))
    assert (result.status, result.value, result.quote, result.review) == (
        "known", Decimal("2.75"), quote, True
    )


def test_an_explicit_largest_size_settles_unsupported_hail():
    text = "Marble size hail fell. The largest stone was about the size of a quarter."
    result = hail(
        text,
        ("Marble size hail", "Marble", None, None),
        ("The largest stone was about the size of a quarter", "quarter", None, None),
    )
    assert (result.status, result.value) == ("known", 1)


def test_the_largest_hail_wording_applies_to_its_own_clause():
    text = "Marble size hail fell, but the largest stone was quarter size."
    result = hail(
        text, ("Marble size hail", "Marble", None, None), ("quarter size", "quarter", None, None)
    )
    assert (result.status, result.value, result.review) == ("known", 1, False)


def test_a_smaller_reported_maximum_does_not_override_larger_convertible_hail():
    text = "The largest stone was quarter size. Later, 2 inch hail and marble size hail fell."
    result = hail(
        text,
        ("quarter size", "quarter", None, None),
        ("2 inch hail", "2", None, "inch"),
        ("marble size hail", "marble", None, None),
    )
    assert (result.status, result.value, result.review) == ("known", 2, True)


@pytest.mark.parametrize(
    ("text", "item", "problem"),
    [
        ("Visibility was a quarter mile.", ("a quarter mile", "quarter", None, None), "hail"),
        ("Hail piled an inch thick.", ("an inch thick", "an", None, "inch"), "depth"),
        ("Golf ball to DVD-size hail.", ("Golf ball", "Golf ball", None, None), "range continues"),
        ("Hail was 0 inches.", ("0 inches", "0", None, "inches"), "positive"),
        ("Hail was 2 wide.", ("2 wide", "2", None, None), "raw_unit is missing"),
    ],
)
def test_rejects_measurements_that_are_not_hail_sizes(text, item, problem):
    result = hail(text, item)
    assert result.status == "failed"
    assert problem in result.repairs[0]


def test_vague_hail_wording_is_not_a_size():
    text = "Giant hail fell. One stone measured 5.5 inches."
    result = hail(text, ("Giant hail", "Giant", None, None), ("5.5 inches", "5.5", None, "inches"))
    assert (result.status, result.value) == ("known", Decimal("5.5"))


def test_unlisted_hail_wording_is_not_reported_as_absent():
    assert hail("Half dollar size hail fell.").status == "ambiguous"
    assert hail("Hail up to the size of ping pongs fell.").status == "ambiguous"
    assert hail("Snow was 3 inches deep.").status == "not_stated"


# --- Casualties


@pytest.mark.parametrize(
    ("text", "deaths", "injuries"),
    [
        ("No injuries were reported.", None, 0),
        ("No fatalities were reported.", 0, None),
        ("No damages, injuries, or fatalities were received.", 0, 0),
        ("No one was injured.", None, 0),
    ],
)
def test_zero_needs_a_denial_of_that_field(text, deaths, injuries):
    for field, expected in (("deaths", deaths), ("injuries", injuries)):
        result = count(text, field, (text, "No"))
        assert result.status == ("failed" if expected is None else "known")
        assert (result.value, type(result.value)) == (expected, type(expected))


@pytest.mark.parametrize("field", ["deaths", "injuries"])
def test_silence_is_not_zero(field):
    result = count("A barn was damaged.", field)
    assert (result.status, result.value) == ("not_stated", None)


def test_a_mentioned_casualty_is_not_reported_as_absent():
    result = count("Two people were injured.", "injuries")
    assert result.status == "ambiguous"
    assert "injured" in result.repairs[0]


def test_ties_each_count_to_its_own_field():
    text = "It caused 2 fatalities and one injury."
    assert count(text, "deaths", (text, "2")).value == 2
    assert count(text, "injuries", (text, "one")).value == 1
    assert count(text, "deaths", (text, "one")).status == "failed"
    assert count(text, "injuries", (text, "2")).status == "failed"
    mixed = "There were no fatalities, but seven people were injured."
    assert count(mixed, "injuries", (mixed, "no")).status == "failed"
    assert count(mixed, "injuries", (mixed, "seven people")).value == 7


@pytest.mark.parametrize(
    ("text", "field", "raw"),
    [
        ("Two damaged homes.", "injuries", "Two"),
        ("Two homes fell on and injured residents.", "injuries", "Two"),
        ("No one was injured.", "injuries", "one"),
        ("Three were injured.", "injuries", "four"),
    ],
)
def test_rejects_counts_of_something_else(text, field, raw):
    assert count(text, field, (text, raw)).status == "failed"


@pytest.mark.parametrize(
    ("text", "field", "raw"),
    [
        ("Several people were injured.", "injuries", "Several"),
        ("Some were found dead.", "deaths", "Some"),
        ("The victims died.", "deaths", "The victims"),
        ("The teenagers died.", "deaths", "The teenagers"),
        ("No young driver was killed.", "deaths", "driver"),
        ("The driver and passenger died.", "deaths", "The driver"),
        ("The driver was not injured.", "injuries", "The driver"),
        ("The driver was uninjured.", "injuries", "The driver"),
        ("He nearly drowned.", "deaths", "He"),
        ("The storm nearly killed the driver.", "deaths", "the driver"),
        ("None of the injuries were life-threatening.", "injuries", "None"),
        ("The driver said his passengers were injured.", "injuries", "The driver"),
        ("A driver told police that her passenger was injured.", "injuries", "A"),
        ("The driver said the passenger was injured.", "injuries", "The driver"),
        ("Two people were uninjured.", "injuries", "Two"),
        ("Two people were not injured.", "injuries", "Two"),
        ("No serious injuries were reported.", "injuries", "No"),
    ],
)
def test_inexact_casualties_stay_ambiguous(text, field, raw):
    result = count(text, field, (text, raw))
    assert (result.status, result.value) == ("ambiguous", None)
    assert result.candidates[0].quote == text


def test_described_person_count_checks_a_denial_outside_the_quote():
    result = count("No driver was killed.", "deaths", ("driver was killed", "driver"))
    assert (result.status, result.value) == ("ambiguous", None)


@pytest.mark.parametrize(
    ("text", "raw", "review"),
    [
        ("A young man drowned.", "A", False),
        ("The other, an 18 year old male, was pronounced dead.", "an", False),
        ("The victim was pronounced dead at the hospital.", "The victim", True),
        ("The guide had traumatic injuries and died.", "The guide", True),
        ("He was taken to a clinic where he was pronounced dead.", "he", True),
        ("The driver hit a tree and died.", "driver", True),
        ("The storm killed the driver.", "The", True),
        ("The other, an 18 year old male, was pronounced dead.", "The other", True),
        ("A kayaker drowned.", "A", True),
        ("The teenager died.", "The teenager", True),
    ],
)
def test_counts_one_described_person(text, raw, review):
    result = count(text, "deaths", (text, raw))
    assert (result.status, result.value, result.review) == ("known", 1, review)


def test_retains_existing_single_injury_with_an_indefinite_article():
    text = "A driver was injured."
    result = count(text, "injuries", (text, "A"))
    assert (result.status, result.value, result.review) == ("known", 1, False)


@pytest.mark.parametrize(
    "text",
    [
        "The victim was pronounced dead at the hospital.",
        "He was taken to a clinic where he was pronounced dead.",
        "The storm killed the guide.",
    ],
)
def test_checks_described_death_even_when_model_writes_an_implied_count(text):
    result = count(text, "deaths", (text, "One"))
    assert (result.status, result.value, result.review) == ("known", 1, True)


@pytest.mark.parametrize(
    "text",
    [
        "The victim was not pronounced dead.",
        "No young driver was killed.",
        "The guide nearly drowned.",
        "The driver and passenger died.",
        "Several people died.",
    ],
)
def test_never_uses_an_implied_count_without_clear_singular_evidence(text):
    result = count(text, "deaths", (text, "1"))
    assert result.value is None


def test_an_unstated_number_does_not_reinterpret_other_model_counts():
    text = "The victim was pronounced dead."
    result = count(text, "deaths", (text, "two"))
    assert result.value is None


def test_restores_exact_quote_when_one_source_passage_differs_only_in_case():
    text = "He was taken to a clinic where he was pronounced dead."
    result = count(text, "deaths", ("He was pronounced dead", "One"))
    assert (result.value, result.quote, result.review) == (1, "he was pronounced dead", True)
    assert "restored source capitalization" in result.notes[0]


@pytest.mark.parametrize(
    "text",
    [
        "At the clinic he was declared dead.",
        "Here he was pronounced dead. Later it was repeated that he was pronounced dead.",
    ],
)
def test_case_recovery_needs_one_match_with_the_same_words(text):
    result = count(text, "deaths", ("He was pronounced dead", "One"))
    assert result.value is None


def test_a_described_person_is_not_added_to_a_stated_count():
    text = "One person drowned. The victim was pronounced dead."
    result = count(
        text,
        "deaths",
        ("One person drowned", "One"),
        ("The victim was pronounced dead", "The victim"),
    )
    assert (result.value, result.review) == (1, True)
    two = "Two people drowned. The driver died."
    assert (
        count(
            two, "deaths", ("Two people drowned", "Two"), ("The driver died", "The driver")
        ).status
        == "ambiguous"
    )


def test_uses_a_stated_total_and_never_adds_components():
    parts = "One person died at a farm. Two people died in town."
    items = [("One person died", "One"), ("Two people died", "Two")]
    result = count(parts, "deaths", *items)
    assert (result.status, result.value) == ("ambiguous", None)
    total = parts + " There were a total of 3 fatalities."
    assert count(total, "deaths", *items, ("a total of 3 fatalities", "3")).value == 3


def test_equal_counts_in_one_sentence_may_be_separate_people():
    text = "Heat caused the death of one person in East and one person in West."
    items = [("death of one person in East", "one"), (text, "one")]
    assert count(text, "deaths", *items).status == "ambiguous"
    repeated = "Two people died. Officials confirmed the two deaths."
    result = count(repeated, "deaths", ("Two people died", "Two"), ("the two deaths", "two"))
    assert (result.value, result.review) == (2, True)


# --- Property damage


@pytest.mark.parametrize(
    ("text", "item", "value"),
    [
        ("Damage was $29,813.00.", ("$29,813.00", "$29,813.00", None), "29813.00"),
        ("Damage was $2.65 million.", ("$2.65 million", "2.65", "million"), "2650000.00"),
        ("Damage was $ 5.1M.", ("$ 5.1M", "5.1M", None), "5100000.0"),
        ("Damage was $500 thousand.", ("$500 thousand", "$500 thousand", "thousand"), "500000"),
        ("Damage was two million dollars.", ("two million dollars", "two", "million"), "2000000"),
        ("Damage was USD 250.", ("USD 250", "250", "USD"), "250"),
        ("Damage was 250 USD.", ("250 USD", "250", "USD"), "250"),
        ("There was $0 in damage.", ("$0 in damage", "$0", None), "0"),
    ],
)
def test_parses_stated_damage(text, item, value):
    result = money(text, (*item, "property_damage"))
    assert (result.status, result.value) == ("known", Decimal(value))


@pytest.mark.parametrize(
    ("text", "item", "problem"),
    [
        ("Damage was $2 million.", ("$2 million", "2", None), "magnitude"),
        ("Damage was $2 million.", ("$2 million", "2", "billion"), "does not state"),
        ("Fighting the fire cost $2 million.", ("$2 million", "2", "million"), "describe damage"),
        ("It damaged 12 homes.", ("damaged 12 homes", "homes", None), "does not state"),
    ],
)
def test_rejects_unsupported_damage(text, item, problem):
    result = money(text, (*item, "property_damage"))
    assert result.status == "failed"
    assert problem in result.repairs[0]


def test_flags_damage_without_currency_or_a_single_total():
    text = "Damage may exceed 5 million."
    assert money(text, ("5 million", "5", "million", "property_damage")).status == "ambiguous"
    parts = "Road damage was $1 million. Bridge damage was $2 million."
    items = [(f"${n} million", str(n), "million", "property_damage") for n in (1, 2)]
    assert money(parts, *items).status == "ambiguous"


def test_requests_an_unlisted_smaller_damage_amount():
    text = "Road damage was $2 million. Bridge damage was $1 million."
    result = money(text, ("$2 million", "2", "million", "property_damage"))
    assert result.status == "ambiguous"
    assert "$1 million" in result.repairs[0]


def test_excludes_costs_that_are_not_damage():
    text = "Debris removal cost $3 million. Replacing the bridge cost $2 million."
    result = money(
        text,
        ("$3 million", "3", "million", "other"),
        ("$2 million", "2", "million", "property_damage"),
    )
    assert (result.value, result.review) == (2_000_000, True)


def test_no_damage_is_not_zero_dollars():
    assert money("No damage was reported.").status == "not_stated"


# --- Rating


@pytest.mark.parametrize("raw", ["EF-2", "EF 2", "EF2", "ef2"])
def test_canonicalizes_a_rating(raw):
    for value in (raw, "2"):
        result = rating(f"An {raw} tornado.", (f"An {raw} tornado", value))
        assert (result.status, result.value) == ("known", "EF2")


def test_only_wording_about_the_tornado_settles_several_ratings():
    text = "An EF-3 tornado formed. It produced EF-1 damage in town."
    items = [("EF-1 damage", "EF-1"), ("An EF-3 tornado", "EF-3")]
    assert rating(text, *items).value == "EF3"
    damage = [("EF-1 damage", "EF-1"), ("EF-3 damage", "EF-3")]
    assert rating("EF-1 damage, then EF-3 damage.", *damage).status == "ambiguous"
    two = "An EF-1 tornado formed. An EF-2 tornado followed."
    assert rating(two, ("EF-1", "EF-1"), ("EF-2", "EF-2")).status == "ambiguous"


def test_never_infers_a_rating():
    assert rating("A tornado with 120 mph winds.").status == "not_stated"
    assert rating("A tornado rated EF-U.", ("rated EF-U", "EF-U")).status == "ambiguous"
    assert rating("An F2 tornado.", ("An F2 tornado", "F2")).status == "failed"
    assert rating("An EF-2 tornado.").status == "ambiguous"


# --- Classifications and summary


def test_flags_an_event_without_direct_wording():
    text = "A tornado hit. Trees fell."
    assert not normalize_event(text, "Tornado", "A tornado hit").review
    assert normalize_event(text, "Thunderstorm Wind", "Trees fell").review
    assert normalize_event(text, "Tornado", None).status == "failed"
    assert normalize_event(text, None, None).status == "ambiguous"


def test_deduplicates_damage_and_keeps_valid_evidence():
    text = "Two barns fell. A barn burned. Oaks fell."
    result, assets = normalize_damaged(
        text,
        [
            AssetCandidate(quote="Two barns fell", category="farm buildings"),
            AssetCandidate(quote="A barn burned", category="farm buildings"),
            AssetCandidate(quote="Oaks fell", category="trees"),
            AssetCandidate(quote="A house fell", category="homes"),
        ],
        None,
    )
    assert [(a.category, a.quote) for a in assets] == [
        ("farm buildings", "Two barns fell"),
        ("trees", "Oaks fell"),
    ]
    assert (result.status, result.review) == ("partial", True)


def test_separates_no_damage_from_unknown_damage():
    text = "No damage to homes was reported."
    for denial, status in {
        "No damage was reported at the time.": "explicit_none",
        "However, no damages, injuries, or deaths were reported.": "explicit_none",
        "There was no damage to evaluate.": "explicit_none",
        text: "not_stated",  # it says nothing about trees
        "No tree damage was reported.": "not_stated",
        "The gazebo had no damage.": "not_stated",
        "There was no additional damage.": "not_stated",
        "The swimming pool was left with no damage.": "not_stated",
        "The barn was hit, but no damage occurred.": "not_stated",
        "Hail fell on a barn and caused no damage.": "not_stated",
        "The thunderstorm caused no damage.": "explicit_none",
        "No damage was reported to the swimming pool.": "not_stated",
    }.items():
        assert normalize_damaged(denial, [], denial)[0].status == status, denial
    assert normalize_damaged("The barn had no damage.", [], "no damage")[0].status == "not_stated"
    assert normalize_damaged(text, [], None)[0].status == "not_stated"
    denied = AssetCandidate(quote="No damage to homes", category="homes")
    assert normalize_damaged(text, [denied], None)[0].status == "failed"


@pytest.mark.parametrize("text", ["The barn was undamaged.", "The barn was not damaged."])
def test_rejects_asset_evidence_that_explicitly_denies_damage(text):
    denied = AssetCandidate(quote=text, category="farm buildings")
    result, assets = normalize_damaged(text, [denied], None)
    assert (result.status, assets) == ("failed", [])


def test_keeps_positive_asset_evidence_next_to_an_unrelated_denial():
    text = "No injuries were reported, but hail damaged the barn."
    asset = AssetCandidate(quote=text, category="farm buildings")
    result, assets = normalize_damaged(text, [asset], None)
    assert (result.status, assets) == ("known", [asset])


def test_checks_summary_figures_and_falls_back_to_the_source():
    text = "Gusts reached 48 knots in town. Trees fell."
    assert normalize_summary(text, "Gusts of 48 knots felled trees.").status == "known"
    converted = normalize_summary(text, "Gusts of 55.2 mph felled trees.")
    assert (converted.status, converted.value) == ("failed", "Gusts reached 48 knots in town.")
    assert "55.2" in converted.repairs[0]


@pytest.mark.parametrize(
    ("quote", "damaged"),
    [
        ("The road was flooded", False),
        ("Highway 2 was closed by a mudslide", False),
        ("Trees blocked the road", False),
        ("flooding washed out the road", True),
        ("a section of road surface was removed by flood water", True),
        ("damage to roads", True),
        ("Stormwater flooded the road and destroyed a barn", False),
        ("The road was closed after an uprooted tree fell across it", False),
        ("Flooding covered the road, and a barn was destroyed", False),
        ("Flooding destroyed a barn and the road was closed", False),
        ("A damaged house blocked the road", False),
        ("The road was flooded and washed out near a farm", True),
        ("The road near Miller's farm was flooded and damaged", True),
        ("Flooding damaged homes and roads", True),
        ("The road was closed after it washed out", True),
        ("Floodwater gouged deep ruts in the road", True),
        ("Water covered Road 5 and washed out a section of it", True),
    ],
)
@pytest.mark.parametrize("category", ["roads", "bridges"])
def test_a_flooded_or_closed_road_is_not_damaged(quote, damaged, category):
    items = [AssetCandidate(quote=quote, category=category)]
    result, kept = normalize_damaged(f"{quote}.", items, None)
    assert (len(kept), bool(result.repairs)) == (damaged, not damaged)


@pytest.mark.parametrize(
    ("quote", "category", "damaged"),
    [
        ("Schools were closed", "schools", False),
        ("People were stuck in vehicles", "vehicles", False),
        ("Flooded cars were stranded", "vehicles", True),
        ("The school closed after its roof was torn off", "schools", True),
    ],
)
def test_closed_or_stranded_alone_is_not_damaged(quote, category, damaged):
    _, kept = normalize_damaged(f"{quote}.", [AssetCandidate(quote=quote, category=category)], None)
    assert len(kept) == damaged


def test_a_denial_of_serious_injuries_does_not_hide_a_count():
    text = "Two people were injured. None of the injuries were life-threatening."
    result = count(
        text,
        "injuries",
        ("Two people were injured", "Two"),
        ("None of the injuries were life-threatening", "None"),
    )
    assert (result.status, result.value) == ("known", 2)


@pytest.mark.parametrize(
    ("text", "field", "raw", "value"),
    [
        ("They found the bodies of two men.", "deaths", "two", 2),
        ("Crews treated 20 people who were struck by lightning.", "injuries", "20", 20),
        ("The driver was injured.", "injuries", "The driver", 1),
    ],
)
def test_counts_casualties_in_other_words(text, field, raw, value):
    result = count(text, field, (text, raw))
    assert (result.status, result.value) == ("known", value)


@pytest.mark.parametrize(
    "text",
    [
        "Two people were struck by lightning and walked away unharmed.",
        "Two people were struck by lightning and died.",
        "Two people were struck by lightning but walked away unharmed.",
        "Two people were struck by lightning and were uninjured.",
    ],
)
def test_a_strike_without_injuries_is_not_counted(text):
    assert count(text, "injuries", (text, "Two")).value is None


@pytest.mark.parametrize(
    ("text", "raw", "value"),
    [
        ("A driver carrying passengers was injured.", "A driver", 1),
        ("Two people were struck by lightning.", "Two", 2),
        ("Two people were struck by lightning and injured, but nobody was killed.", "Two", 2),
    ],
)
def test_people_who_were_hurt_are_counted(text, raw, value):
    assert count(text, "injuries", (text, raw)).value == value
