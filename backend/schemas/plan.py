"""The validated plan that the LLM planner returns, and the claims that synthesis returns."""

from typing import Any, Literal, Self, get_args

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
# Other extracted fields miss values too often to decide which narratives are searched.
SEARCHABLE = frozenset(get_args(Metadata)) | {"event_type"}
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
            if self.field not in EXTRACTED:
                raise ValueError(f"every report has a known {self.field}; remove this filter")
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

    @model_validator(mode="before")
    @classmethod
    def _rewrite(cls, data: Any) -> Any:
        """Rewrite invalid forms that have one clear meaning.

        A small model often repeats them after a correction request.
        """
        if not isinstance(data, dict):
            return data
        data = dict(data)
        operation, limit = data.get("operation"), data.get("limit")
        ranked = {"maximum": "desc", "minimum": "asc"}.get(str(operation))
        plain = type(limit) in (int, type(None)) and not data.get("group_by")
        if ranked and plain and data.get("sort") in (None, ranked):
            # "Maximum, limit 3" is a list of the top three. A limit of 1 is the maximum itself.
            if limit in (None, 1):
                data |= {"sort": None, "limit": None}
            else:
                data |= {"operation": "list_reports", "sort": ranked}
        filters, query = data.get("filters"), data.get("retrieval_query")
        share = data.get("percentage_of")
        if type(filters) is list and type(share) is list and share:
            if operation in ("count_reports", "count_known", "list_reports"):
                # Nothing is divided, so the condition is one more filter.
                data |= {"filters": [*filters, *(f for f in share if f not in filters)]}
                data["percentage_of"] = []
            elif operation == "percentage" and (rest := [f for f in share if f not in filters]):
                data["percentage_of"] = rest  # a repeated condition describes the group
            elif operation == "percentage":
                # A share of reports that all meet the condition is never asked.
                data["filters"] = [f for f in filters if f not in share]
        if data.get("route") == "retrieval" and type(filters) is list and type(query) is str:
            # An asset in a text search is a search word, not a decision of the extraction. An
            # exclusion cannot become one, so it stays and fails the check below.
            shapes = {"eq": str, "in": list}
            wanted = [
                f
                for f in filters
                if isinstance(f, dict)
                and f.get("field") == "damaged"
                and isinstance(f.get("value"), shapes.get(str(f.get("op")), ()))
            ]
            words = [w for f in wanted for w in (f["value"] if f["op"] == "in" else [f["value"]])]
            data["filters"] = [item for item in filters if item not in wanted]
            data["retrieval_query"] = " ".join([query, *map(str, words)])
        return data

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
        elif self.route == "retrieval":
            if self.operation:
                raise ValueError("retrieval takes no operation; use hybrid to calculate first")
            if fields := {item.field for item in self.filters} - SEARCHABLE:
                raise ValueError(
                    f"retrieval cannot filter by {', '.join(sorted(fields))}. Put a description in "
                    "retrieval_query instead. For a number or an exclusion, use analytical with "
                    "list_reports, or hybrid to describe those reports"
                )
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
        if self.operation == "percentage" and not self.percentage_of:
            raise ValueError(
                "percentage needs percentage_of: put the condition whose share is asked there, and "
                "only the group of reports in filters"
            )
        if self.operation != "percentage" and self.percentage_of:
            raise ValueError("percentage_of is only for percentage; use filters")
        if self.operation == "list_reports":
            if self.group_by:
                raise ValueError("list_reports cannot be grouped")
            if self.sort and self.metric not in ORDERED:
                raise ValueError("sorting a list needs a metric with an order")
        elif not self.group_by and (self.sort or self.limit):
            raise ValueError(
                "sort and limit need list_reports to rank reports, or group_by to rank groups"
            )
        if len(set(self.group_by)) != len(self.group_by):
            raise ValueError("group_by repeats a key")
        if self.limit is not None and (self.limit < 1 or not self.sort):
            raise ValueError("limit must be at least 1 and needs a sort")


class Claim(Contract):
    report_id: str
    quote: str


class Claims(Contract):
    claims: list[Claim]
    missing: str | None  # the part of the question that no quote answers
