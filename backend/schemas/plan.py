"""The validated plan that the LLM planner returns, and the claims that synthesis returns."""

from typing import Literal, Self, get_args

from pydantic import model_validator

from backend.schemas.storm import Contract

Metadata = Literal["id", "state", "county", "date", "time"]
Extraction = Literal[
    "event_type",
    "deaths",
    "injuries",
    "property_damage_usd",
    "hail_size_in",
    "wind_speed_mph",
    "tornado_rating",
    "damaged",
]
Field = Metadata | Extraction
GroupKey = Literal["state", "county", "month", "event_type", "tornado_rating", "damaged"]
Operator = Literal["eq", "ne", "gt", "gte", "lt", "lte", "in", "known", "unknown"]
Operation = Literal[
    "count_reports",
    "count_known",
    "sum",
    "average",
    "minimum",
    "maximum",
    "percentage",
    "list_reports",
]

EXTRACTED: frozenset[str] = frozenset(get_args(Extraction))
COUNTS = frozenset({"deaths", "injuries"})
NUMERIC = COUNTS | {"property_damage_usd", "hail_size_in", "wind_speed_mph"}
ORDERED = NUMERIC | {"tornado_rating", "date", "time"}  # EF0 to EF5 sort as text

# The metric registry. An operation outside it has no defined meaning, such as a wind total.
METRICS: dict[str, frozenset[str]] = {
    "count_reports": frozenset(),
    "percentage": frozenset(),
    "count_known": EXTRACTED,
    "sum": COUNTS | {"property_damage_usd"},
    "average": NUMERIC,
    "minimum": ORDERED,
    "maximum": ORDERED,
    "list_reports": EXTRACTED | {"state", "county", "date", "time"},
}


class Filter(Contract):
    field: Field
    op: Operator
    value: str | int | float | list[str] | None

    @model_validator(mode="after")
    def _typed(self) -> Self:
        if self.op in ("known", "unknown"):
            if self.value is not None:
                raise ValueError(f"{self.op} takes a null value")
        elif self.op == "in":
            if not isinstance(self.value, list) or not self.value:
                raise ValueError("in needs a list of values")
        elif self.value is None or isinstance(self.value, list):
            raise ValueError(f"{self.op} needs one value")
        if self.op in ("gt", "gte", "lt", "lte") and self.field not in ORDERED:
            raise ValueError(f"{self.field} supports only eq, ne, in, known and unknown")
        return self


class Plan(Contract):
    """One interpreted question. All filters apply together."""

    route: Literal["analytical", "retrieval", "hybrid", "unsupported", "clarification"]
    filters: list[Filter]
    operation: Operation | None
    metric: Field | None
    percentage_of: list[Filter]  # the condition whose share of the filtered reports is asked
    group_by: list[GroupKey]
    sort: Literal["asc", "desc"] | None
    limit: int | None
    complete: bool  # the question needs every report's value, not only the stated ones
    retrieval_query: str | None
    clarification: str | None
    unsupported_reason: (
        Literal["not_in_reports", "prediction", "distinct_storms", "unmodeled_calculation"] | None
    )

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.route == "clarification" and not (self.clarification or "").strip():
            raise ValueError("clarification needs the question to ask in `clarification`")
        if self.route == "unsupported" and not self.unsupported_reason:
            raise ValueError("unsupported needs `unsupported_reason`")
        if self.route in ("retrieval", "hybrid") and not (self.retrieval_query or "").strip():
            raise ValueError(f"{self.route} needs `retrieval_query`")
        if self.route in ("analytical", "hybrid"):
            self._check_operation()
        elif self.route == "retrieval" and self.operation:
            raise ValueError("retrieval takes no operation; use hybrid to calculate first")
        return self

    def _check_operation(self) -> None:
        if not self.operation:
            raise ValueError(f"{self.route} needs an operation")
        allowed = METRICS[self.operation]
        if self.metric is None:
            if allowed and self.operation != "list_reports":
                raise ValueError(f"{self.operation} needs a metric")
        elif self.metric not in allowed:
            names = ", ".join(sorted(allowed)) or "null"
            raise ValueError(
                f"the metric of {self.operation} must be {names}. If the question asks about "
                "something else, use route unsupported with unmodeled_calculation"
            )
        if (self.operation == "percentage") != bool(self.percentage_of):
            raise ValueError("percentage_of is for percentage, which needs it")
        if self.operation == "list_reports":
            if self.group_by:
                raise ValueError("list_reports cannot be grouped")
            if self.sort and self.metric not in ORDERED:
                raise ValueError("sorting a list needs a metric with an order")
        elif not self.group_by and (self.sort or self.limit):
            raise ValueError("sort and limit need group_by or list_reports")
        if len(set(self.group_by)) != len(self.group_by):
            raise ValueError("group_by repeats a key")
        if self.limit is not None and (self.limit < 1 or not self.sort):
            raise ValueError("limit must be at least 1 and needs a sort")


class Claim(Contract):
    report_id: str
    quote: str
    statement: str


class Claims(Contract):
    claims: list[Claim]
