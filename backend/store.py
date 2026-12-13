"""The prepared DuckDB table and search index, and the checks that keep them together.

A build writes new files under a new name. Only `manifest.json` makes them current, and it
holds the hash of every input and output, so an interrupted or mixed set cannot be opened.
"""

import hashlib
import json
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Self

import duckdb
from pydantic import Field, PositiveInt, ValidationError

from backend.retrieval import lexical
from backend.retrieval.lexical import LexicalIndex
from backend.schemas.extraction import ExtractionResult
from backend.schemas.storm import Contract, Extracted, SourceReport, StormRecord

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "storm_reports.csv"
EXPORT = ROOT / "data" / "records.jsonl"
PREPARED = ROOT / "data" / "generated" / "prepared"
MANIFEST = "manifest.json"
REBUILD = "run: uv run python -m backend.ingestion.prepare --from-export"

# Only these names are opened or deleted, so a manifest cannot point outside its directory
# and cleanup cannot touch a file that `build` did not write.
BUILD_NAME = "[0-9a-f]{32}"  # uuid4().hex
BUILD_FILE = re.compile(
    rf"{BUILD_NAME}(\.duckdb(\.wal(\.checkpoint|\.recovery)?)?|\.bm25\.json)"
)

# The export holds floats. Six decimals keep every conversion of a stated decimal amount
# exact and make sums exact. A fraction such as 1/3 inch is rounded here, not in the export.
TABLE = """
CREATE TABLE storm_reports (
    id VARCHAR PRIMARY KEY,
    state VARCHAR NOT NULL,
    county VARCHAR NOT NULL,
    date DATE NOT NULL,
    time TIME NOT NULL,
    lat DOUBLE,
    lon DOUBLE,
    original_text VARCHAR NOT NULL,
    event_type VARCHAR,
    deaths BIGINT CHECK (deaths >= 0),
    injuries BIGINT CHECK (injuries >= 0),
    property_damage_usd DECIMAL(18, 6) CHECK (property_damage_usd >= 0),
    hail_size_in DECIMAL(18, 6) CHECK (hail_size_in > 0),
    wind_speed_mph DECIMAL(18, 6) CHECK (wind_speed_mph >= 0),
    tornado_rating VARCHAR,
    damaged VARCHAR[] NOT NULL,
    field_evidence JSON NOT NULL,
    summary VARCHAR NOT NULL,
    remaining_information VARCHAR,
    extraction_status VARCHAR,
    field_status JSON,
    extraction_model VARCHAR,
    prompt_version VARCHAR,
    schema_version VARCHAR,
    source_hash VARCHAR NOT NULL
)
"""

EMBEDDINGS = """
CREATE TABLE report_embeddings (id VARCHAR PRIMARY KEY, embedding FLOAT[] NOT NULL)
"""

# Content hash of the code that shapes the files, so that an edit cannot keep an old build by
# mistake. Rebuilding takes seconds and no inference.
BUILD_VERSION = hashlib.sha256(
    "".join(Path(f).read_text(encoding="utf-8") for f in (__file__, lexical.__file__)).encode()
).hexdigest()[:16]


class ArtifactError(RuntimeError):
    """The prepared files are missing, stale or inconsistent, and must not be served."""


class Manifest(Contract):
    build: Annotated[str, Field(pattern=f"^{BUILD_NAME}$")]
    build_version: str
    report_count: PositiveInt
    source_sha256: str
    export_sha256: str
    database_sha256: str
    index_sha256: str
    embedding_model: str | None  # null when text search uses words alone


def file_hash(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def bytes_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _files(directory: Path, build: str) -> tuple[Path, Path]:
    return directory / f"{build}.duckdb", directory / f"{build}.bm25.json"


def _row(report: SourceReport, record: StormRecord, audit: ExtractionResult | None) -> list:
    scalars = {name: field for name, field in record if isinstance(field, Extracted)}
    values = {
        name: Decimal(str(field.value)) if isinstance(field.value, float) else field.value
        for name, field in scalars.items()
    }
    evidence = {name: field.quote for name, field in scalars.items()}
    evidence["damaged"] = [item.model_dump() for item in record.damaged]
    denial = audit and audit.fields.get("damaged")
    if denial and denial.status == "explicit_none":
        evidence["no_damage"] = denial.quote  # not in the export, which has only categories
    identity = audit and audit.identity
    return [
        report.id,
        report.state,
        report.county,
        report.date,
        report.time,
        report.lat,
        report.lon,
        report.text,
        values["event_type"],
        values["deaths"],
        values["injuries"],
        values["property_damage_usd"],
        values["hail_size_in"],
        values["wind_speed_mph"],
        values["tornado_rating"],
        list(dict.fromkeys(item.value for item in record.damaged)),
        json.dumps(evidence, ensure_ascii=False),
        record.summary,
        audit and audit.remaining_information,
        audit and audit.status,
        audit and json.dumps({name: field.status for name, field in audit.fields.items()}),
        identity and identity.model,
        identity and identity.prompt_version,
        identity and identity.schema_version,
        bytes_hash(report.text.encode()),
    ]


def build(
    directory: Path,
    reports: Sequence[SourceReport],
    records: Mapping[str, StormRecord],
    audits: Mapping[str, ExtractionResult],
    source_sha256: str,
    export_sha256: str,
    embedding_model: str | None = None,
    vectors: Sequence[list[float]] = (),
) -> Manifest:
    """Write new files for already validated records. They stay unused until published.

    A report without an entry in `audits` gets null status and provenance, meaning unknown.
    `vectors` holds one embedding per report, in order, if `embedding_model` is set.
    """
    directory.mkdir(parents=True, exist_ok=True)
    name = uuid.uuid4().hex
    database, index = _files(directory, name)
    rows = [_row(report, records[report.id], audits.get(report.id)) for report in reports]
    with duckdb.connect(str(database)) as connection:
        connection.begin()  # otherwise every row is its own flushed transaction
        connection.execute(TABLE)
        connection.executemany(
            f"INSERT INTO storm_reports VALUES ({', '.join('?' * len(rows[0]))})", rows
        )
        if embedding_model:
            connection.execute(EMBEDDINGS)
            connection.executemany(
                "INSERT INTO report_embeddings VALUES (?, ?::FLOAT[])",
                [[report.id, vector] for report, vector in zip(reports, vectors, strict=True)],
            )
        connection.commit()
    index.write_bytes(LexicalIndex.build({r.id: r.text for r in reports}).to_json())
    return Manifest(
        build=name,
        build_version=BUILD_VERSION,
        report_count=len(reports),
        source_sha256=source_sha256,
        export_sha256=export_sha256,
        database_sha256=file_hash(database),
        index_sha256=file_hash(index),
        embedding_model=embedding_model,
    )


def remove_other_builds(directory: Path, current: Manifest) -> None:
    """Delete older build files. The caller holds the preparation lock."""
    keep = set(_files(directory, current.build))
    for path in list(directory.iterdir()):
        if BUILD_FILE.fullmatch(path.name) and path not in keep:
            try:
                path.unlink()
            except OSError:  # a running reader holds it open on Windows
                pass


@dataclass(frozen=True)
class Prepared:
    """One coherent set. `connection` is read-only, and both parts hold the same reports."""

    manifest: Manifest
    connection: duckdb.DuckDBPyConnection
    index: LexicalIndex

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.connection.close()


def open_prepared(
    directory: Path = PREPARED, source: Path = SOURCE, export: Path = EXPORT
) -> Prepared:
    """Open the current set, or raise ArtifactError unless every part still matches."""
    try:
        manifest = Manifest.model_validate_json((directory / MANIFEST).read_bytes())
    except (OSError, ValidationError) as error:
        raise ArtifactError(f"no usable prepared data in {directory}; {REBUILD}") from error
    if manifest.build_version != BUILD_VERSION:
        raise ArtifactError(f"the prepared data was built by other code; {REBUILD}")
    database, index_path = _files(directory, manifest.build)
    for path, expected in (
        (source, manifest.source_sha256),
        (export, manifest.export_sha256),
        (database, manifest.database_sha256),
        (index_path, manifest.index_sha256),
    ):
        try:
            actual = file_hash(path)
        except OSError as error:
            raise ArtifactError(f"cannot read {path}; {REBUILD}") from error
        if actual != expected:
            raise ArtifactError(f"{path} does not match the prepared data; {REBUILD}")

    try:
        index = LexicalIndex.from_json(index_path.read_bytes())
    except (OSError, ValueError) as error:
        raise ArtifactError(f"cannot read {index_path}; {REBUILD}") from error
    try:
        connection = duckdb.connect(str(database), read_only=True)
    except duckdb.Error as error:
        raise ArtifactError(f"cannot open {database}; {REBUILD}") from error
    try:
        ids = [row[0] for row in connection.execute("SELECT id FROM storm_reports").fetchall()]
        if set(ids) != index.report_ids or len(ids) != manifest.report_count:
            raise ArtifactError(
                f"the table and the search index hold different reports; {REBUILD}"
            )
    except BaseException as error:
        connection.close()
        if isinstance(error, duckdb.Error):
            raise ArtifactError(f"cannot read {database}; {REBUILD}") from error
        raise
    return Prepared(manifest, connection, index)
