"""Profile Beat360 source CSVs and write a data-quality report."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
import re

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
REPORT_PATH = ROOT / "docs" / "data_quality_report.md"
FILES = {
    "Outlets": "outlets.csv",
    "Monthly billing": "billing-monthly.csv",
    "Visit log": "visit-log.csv",
    "BDMs": "bdms.csv",
}
DATE_COLUMNS = {
    "outlets.csv": ["Onboarded"],
    "billing-monthly.csv": ["Month"],
    "visit-log.csv": ["Visit Date"],
    "bdms.csv": ["Joined"],
}
DATE_FORMATS = (
    ("%Y-%m-%d", re.compile(r"^\d{4}-\d{2}-\d{2}$")),
    ("%d/%m/%Y", re.compile(r"^\d{1,2}/\d{1,2}/\d{4}$")),
    ("%Y-%m", re.compile(r"^\d{4}-\d{2}$")),
    ("%d-%m-%Y", re.compile(r"^\d{1,2}-\d{1,2}-\d{4}$")),
    ("%d-%b-%y", re.compile(r"^\d{1,2}-[A-Za-z]{3}-\d{2}$")),
)
TOWN_ALIAS_GROUPS = {
    "Chennai": {"chennai", "madras"},
    "Madurai": {"madurai", "mdu"},
    "Coimbatore": {"coimbatore", "cbe"},
    "Thanjavur": {"thanjavur", "tanjore"},
    "Tirunelveli": {"tirunelveli", "nellai"},
    "Tiruchirappalli": {"tiruchirappalli", "trichy"},
}
KEY_COLUMNS = {
    "outlets.csv": ["Outlet Code"],
    "billing-monthly.csv": ["Outlet Code", "Month"],
    "visit-log.csv": ["Visit ID"],
    "bdms.csv": ["BDM Code"],
}
CATEGORICAL_COLUMNS = {
    "outlets.csv": ["Type", "Town", "Credit Days", "Status"],
    "visit-log.csv": ["Purpose"],
    "bdms.csv": ["Territory"],
}


def load_sources() -> dict[str, pd.DataFrame]:
    missing_files = [name for name in FILES.values() if not (RAW_DIR / name).is_file()]
    if missing_files:
        raise FileNotFoundError(f"Missing source CSV file(s): {', '.join(missing_files)}")
    return {
        filename: pd.read_csv(RAW_DIR / filename, keep_default_na=True)
        for filename in FILES.values()
    }


def markdown_table(headers: list[str], rows: list[list[object]]) -> str:
    lines = [
        "| " + " | ".join(str(item) for item in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    lines.extend("| " + " | ".join(str(item) for item in row) + " |" for row in rows)
    return "\n".join(lines)


def missing_by_column(frame: pd.DataFrame) -> list[tuple[str, int]]:
    return [
        (str(column), int(count))
        for column, count in frame.isna().sum().items()
        if count
    ]


def category_variants(values: pd.Series) -> dict[str, list[str]]:
    grouped: dict[str, set[str]] = defaultdict(set)
    for value in values.dropna().astype(str):
        grouped[value.strip().casefold()].add(value)
    return {
        key: sorted(items, key=str.casefold)
        for key, items in grouped.items()
        if len(items) > 1
    }


def date_format_counts(values: pd.Series) -> tuple[Counter[str], list[str], list[datetime]]:
    counts: Counter[str] = Counter()
    invalid: list[str] = []
    parsed_dates: list[datetime] = []
    for value in values.dropna().astype(str):
        text = value.strip()
        matched = False
        for date_format, pattern in DATE_FORMATS:
            if pattern.fullmatch(text):
                try:
                    datetime.strptime(text, date_format)
                except ValueError:
                    invalid.append(text)
                else:
                    counts[date_format] += 1
                    parsed_dates.append(datetime.strptime(text, date_format))
                matched = True
                break
        if not matched:
            invalid.append(text)
    return counts, invalid, parsed_dates


def clean_code(value: object) -> str:
    return "" if pd.isna(value) else str(value).strip()


def canonical_town(value: object) -> str:
    normalized = clean_code(value).casefold()
    for canonical, aliases in TOWN_ALIAS_GROUPS.items():
        if normalized in aliases:
            return canonical.casefold()
    return normalized


def coordinate_profile(outlets: pd.DataFrame) -> dict[str, object]:
    latitude = pd.to_numeric(outlets["Latitude"], errors="coerce")
    longitude = pd.to_numeric(outlets["Longitude"], errors="coerce")
    missing_latitude = outlets["Latitude"].isna()
    missing_longitude = outlets["Longitude"].isna()
    invalid_latitude = (~missing_latitude) & (
        latitude.isna() | ~latitude.between(-90, 90)
    )
    invalid_longitude = (~missing_longitude) & (
        longitude.isna() | ~longitude.between(-180, 180)
    )
    invalid_rows = invalid_latitude | invalid_longitude
    partial_rows = missing_latitude ^ missing_longitude
    return {
        "missing_pair": int((missing_latitude & missing_longitude).sum()),
        "partial_pair": int(partial_rows.sum()),
        "invalid_latitude": int(invalid_latitude.sum()),
        "invalid_longitude": int(invalid_longitude.sum()),
        "invalid_codes": outlets.loc[invalid_rows, "Outlet Code"].astype(str).tolist(),
    }


def append_table(lines: list[str], headers: list[str], rows: list[list[object]]) -> None:
    lines.append(markdown_table(headers, rows) if rows else "_None observed._")


def build_report(sources: dict[str, pd.DataFrame]) -> str:
    lines = [
        "# Beat360 source data quality report",
        "",
        f"Generated from the original CSVs in `data/raw` on {datetime.now().astimezone().date().isoformat()}.",
        "",
        "> This report describes the files as supplied. It does not modify source data, infer outstanding balances,",
        "> assign missing locations, or establish business rules. Date ranges below are source-data coverage,",
        "> not evidence of current activity.",
        "",
        "## Dataset overview",
        "",
    ]
    overview = [
        [label, filename, len(sources[filename]), len(sources[filename].columns)]
        for label, filename in FILES.items()
    ]
    append_table(lines, ["Dataset", "File", "Rows", "Columns"], overview)

    lines.extend(["", "## Actual columns, inferred types, and missing values", ""])
    for label, filename in FILES.items():
        frame = sources[filename]
        lines.extend([f"### {label} (`{filename}`)", ""])
        schema_rows = [
            [
                f"`{column}`",
                str(frame[column].dtype),
                int(frame[column].isna().sum()),
                int(frame[column].nunique(dropna=True)),
            ]
            for column in frame.columns
        ]
        append_table(lines, ["Column", "Pandas-inferred dtype", "Missing", "Distinct non-missing"], schema_rows)
        lines.append("")

    lines.extend(["## Duplicate records and candidate keys", ""])
    duplicate_rows: list[list[object]] = []
    for filename, frame in sources.items():
        key_columns = KEY_COLUMNS[filename]
        duplicate_rows.append(
            [
                f"`{filename}`",
                int(frame.duplicated(keep=False).sum()),
                ", ".join(f"`{column}`" for column in key_columns),
                int(frame.duplicated(subset=key_columns, keep=False).sum()),
            ]
        )
    append_table(
        lines,
        ["File", "Rows participating in exact duplicate groups", "Candidate key checked", "Rows participating in key duplicates"],
        duplicate_rows,
    )

    lines.extend(["", "## Missing values", ""])
    for filename, frame in sources.items():
        values = missing_by_column(frame)
        lines.extend([f"### `{filename}`", ""])
        append_table(lines, ["Column", "Missing cells"], [[f"`{column}`", count] for column, count in values])
        lines.append("")

    lines.extend(["## Categorical consistency", ""])
    category_rows: list[list[object]] = []
    for filename, columns in CATEGORICAL_COLUMNS.items():
        frame = sources[filename]
        for column in columns:
            variants = category_variants(frame[column])
            if variants:
                details = "; ".join(
                    ", ".join(f"`{value}`" for value in values)
                    for values in variants.values()
                )
                category_rows.append([f"`{filename}` / `{column}`", len(variants), details])
    append_table(lines, ["Field", "Case/whitespace variant groups", "Observed variants"], category_rows)

    lines.extend(["", "## Date formats and date coverage", ""])
    date_rows: list[list[object]] = []
    for filename, columns in DATE_COLUMNS.items():
        for column in columns:
            counts, invalid, parsed_dates = date_format_counts(sources[filename][column])
            formats = ", ".join(f"`{name}`: {count}" for name, count in counts.items()) or "none parsed"
            if parsed_dates:
                date_range = (
                    f"{min(parsed_dates).date().isoformat()} through "
                    f"{max(parsed_dates).date().isoformat()}"
                )
                if column == "Month":
                    date_range = (
                        f"{min(parsed_dates).strftime('%Y-%m')} through "
                        f"{max(parsed_dates).strftime('%Y-%m')}"
                    )
            else:
                date_range = "—"
            date_rows.append(
                [
                    f"`{filename}` / `{column}`",
                    formats,
                    date_range,
                    len(invalid),
                    ", ".join(f"`{value}`" for value in sorted(set(invalid))[:8]) or "—",
                ]
            )
    append_table(
        lines,
        ["Field", "Observed formats and counts", "Observed source date range", "Invalid/unrecognized", "Examples"],
        date_rows,
    )

    outlets = sources["outlets.csv"]
    coords = coordinate_profile(outlets)
    lines.extend(
        [
            "",
            "## Coordinates",
            "",
            f"- Both coordinates missing: **{coords['missing_pair']}** outlet rows.",
            f"- Only one coordinate missing: **{coords['partial_pair']}** outlet rows.",
            f"- Non-numeric or out-of-range latitude: **{coords['invalid_latitude']}** rows.",
            f"- Non-numeric or out-of-range longitude: **{coords['invalid_longitude']}** rows.",
            "- Coordinate range checks use the geographic numeric bounds (latitude −90..90, longitude −180..180);",
            "  these checks do not establish that a coordinate is the outlet's correct location.",
        ]
    )
    if coords["invalid_codes"]:
        lines.append(f"- Outlet codes with at least one invalid coordinate: {', '.join(f'`{code}`' for code in coords['invalid_codes'][:20])}.")

    lines.extend(["", "## Observed town alias candidates", ""])
    town_values = set(outlets["Town"].dropna().astype(str).str.strip())
    bdm_territories = set(sources["bdms.csv"]["Territory"].dropna().astype(str).str.strip())
    observed_towns = town_values | bdm_territories
    alias_rows: list[list[object]] = []
    for canonical, aliases in TOWN_ALIAS_GROUPS.items():
        observed = sorted(
            (value for value in observed_towns if value.casefold() in aliases),
            key=str.casefold,
        )
        if len({value.casefold() for value in observed}) > 1:
            alias_rows.append([f"`{canonical}`", ", ".join(f"`{value}`" for value in observed)])
    append_table(lines, ["Candidate canonical label (not applied)", "Observed matching town/territory values"], alias_rows)
    lines.append(
        "\nCandidate groups are reported only when at least two listed spellings occur in the data. "
        "They are not rewritten or treated as a confirmed business-approved normalization."
    )

    billing = sources["billing-monthly.csv"]
    parsed_months = pd.to_datetime(billing["Month"], format="%Y-%m", errors="coerce")
    valid_months = parsed_months.dropna()
    lines.extend(["", "## Monthly billing coverage", ""])
    if valid_months.empty:
        lines.append("No billing month values parsed using the observed `YYYY-MM` representation.")
    else:
        month_counts = billing.loc[valid_months.index].assign(_month=valid_months.dt.strftime("%Y-%m"))
        coverage = month_counts.groupby("_month", sort=True).size()
        expected = pd.period_range(coverage.index.min(), coverage.index.max(), freq="M").astype(str)
        missing_months = [month for month in expected if month not in set(coverage.index)]
        lines.extend(
            [
                f"- Observed billing month range: **{coverage.index.min()} through {coverage.index.max()}**.",
                f"- Rows with parseable month values: **{len(valid_months)}** of **{len(billing)}**.",
                f"- Distinct months represented: **{len(coverage)}**; months with no rows inside the range: "
                f"{', '.join(f'`{month}`' for month in missing_months) if missing_months else 'none'}.",
                f"- Distinct outlets billed: **{billing['Outlet Code'].nunique(dropna=True)}**.",
                "",
            ]
        )
        append_table(
            lines,
            ["Month", "Rows", "Distinct outlets"],
            [
                [f"`{month}`", int(count), int(billing.loc[month_counts["_month"] == month, "Outlet Code"].nunique())]
                for month, count in coverage.items()
            ],
        )
    invalid_billing_months = billing.loc[parsed_months.isna(), "Month"].dropna().astype(str).unique().tolist()
    if invalid_billing_months:
        lines.append(f"- Unparseable month values: {', '.join(f'`{value}`' for value in invalid_billing_months[:12])}.")

    lines.extend(["", "## Outlet-to-BDM territory comparison", ""])
    territory_names = sources["bdms.csv"]["Territory"].dropna().astype(str).str.strip()
    territory_by_key: dict[str, set[str]] = defaultdict(set)
    bdm_count_by_key: Counter[str] = Counter()
    for _, bdm in sources["bdms.csv"].dropna(subset=["Territory"]).iterrows():
        key = canonical_town(bdm["Territory"])
        territory_by_key[key].add(str(bdm["Territory"]).strip())
        bdm_count_by_key[key] += 1
    town_rows = outlets.dropna(subset=["Town"]).copy()
    town_rows["_town"] = town_rows["Town"].astype(str).str.strip()
    town_rows["_key"] = town_rows["Town"].map(canonical_town)
    mapped_count = int(town_rows["_key"].isin(territory_by_key).sum())
    lines.extend(
        [
            f"- Outlet rows with a town matching at least one BDM territory after applying the **candidate alias groups**: "
            f"**{mapped_count} of {len(outlets)}**.",
            "- This compares town/territory labels only. The CSVs contain no explicit outlet-to-BDM assignment field; "
            "a territory label match is not proof of an assigned representative.",
        ]
    )
    mapping_rows = []
    for town, group in town_rows.groupby("_town", sort=True):
        matches = territory_by_key.get(canonical_town(town), set())
        if matches:
            mapping_rows.append(
                [
                    f"`{town}`",
                    int(len(group)),
                    ", ".join(f"`{territory}`" for territory in sorted(matches)),
                    bdm_count_by_key[canonical_town(town)],
                ]
            )
    lines.append("")
    append_table(lines, ["Observed outlet town", "Outlet rows", "Matching BDM territory label(s)", "BDMs in matched territory group"], mapping_rows)
    unmapped = [
        [f"`{town}`", int(len(group))]
        for town, group in town_rows.groupby("_town", sort=True)
        if canonical_town(town) not in territory_by_key
    ]
    lines.extend(["", "Outlet towns with no matching BDM territory label:"])
    append_table(lines, ["Observed outlet town", "Outlet rows"], unmapped)

    lines.extend(["", "## Referential integrity", ""])
    outlet_codes = set(outlets["Outlet Code"].dropna().map(clean_code))
    bdm_codes = set(sources["bdms.csv"]["BDM Code"].dropna().map(clean_code))
    billing_codes = billing["Outlet Code"].map(clean_code)
    visits = sources["visit-log.csv"]
    visit_outlet_codes = visits["Outlet Code"].map(clean_code)
    visit_bdm_codes = visits["BDM Code"].map(clean_code)
    integrity_rows = [
        [
            "Billing → outlets",
            int((~billing_codes.isin(outlet_codes)).sum()),
            ", ".join(f"`{code}`" for code in sorted(set(billing_codes[~billing_codes.isin(outlet_codes)]))[:10]) or "—",
        ],
        [
            "Visits → outlets",
            int((~visit_outlet_codes.isin(outlet_codes)).sum()),
            ", ".join(f"`{code}`" for code in sorted(set(visit_outlet_codes[~visit_outlet_codes.isin(outlet_codes)]))[:10]) or "—",
        ],
        [
            "Visits → BDMs",
            int((~visit_bdm_codes.isin(bdm_codes)).sum()),
            ", ".join(f"`{code}`" for code in sorted(set(visit_bdm_codes[~visit_bdm_codes.isin(bdm_codes)]))[:10]) or "—",
        ],
    ]
    append_table(lines, ["Relationship", "Rows with missing parent code", "Unmatched code examples"], integrity_rows)

    bdm_name_by_code = {
        clean_code(row["BDM Code"]): str(row["Name"]).strip()
        for _, row in sources["bdms.csv"].dropna(subset=["BDM Code"]).iterrows()
    }
    outlet_name_by_code = {
        clean_code(row["Outlet Code"]): str(row["Outlet Name"]).strip()
        for _, row in outlets.dropna(subset=["Outlet Code"]).iterrows()
    }
    bdm_name_mismatches = 0
    outlet_name_mismatches = 0
    for _, visit in visits.iterrows():
        bdm_code = clean_code(visit["BDM Code"])
        outlet_code = clean_code(visit["Outlet Code"])
        visit_bdm_name = clean_code(visit["BDM Name"])
        visit_outlet_name = clean_code(visit["Outlet Name"])
        if bdm_code in bdm_name_by_code and visit_bdm_name and visit_bdm_name.casefold() != bdm_name_by_code[bdm_code].casefold():
            bdm_name_mismatches += 1
        if outlet_code in outlet_name_by_code and visit_outlet_name and visit_outlet_name.casefold() != outlet_name_by_code[outlet_code].casefold():
            outlet_name_mismatches += 1
    lines.extend(
        [
            "",
            f"- Visit BDM names differing from the BDM master name for the same code (case-insensitive comparison): **{bdm_name_mismatches}** rows.",
            f"- Visit outlet names differing from the outlet master name for the same code (case-insensitive comparison): **{outlet_name_mismatches}** rows.",
            "",
            "## Interpretation limits",
            "",
            "- CSV fields are profiled as supplied; no blank values are filled and no source rows are normalized.",
            "- Candidate alias mapping is a reporting aid only, not a confirmed territory or identity rule.",
            "- Referential checks validate codes against the supplied master files; they do not prove that the linked event or billing record is otherwise valid.",
            "- The report's generation date is metadata only. Operational activity dates come from the source columns and coverage above.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    sources = load_sources()
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(build_report(sources), encoding="utf-8")
    print(f"Profiled {len(sources)} source files; report written to {REPORT_PATH}")
    for filename, frame in sources.items():
        print(f"{filename}: {len(frame)} rows, {len(frame.columns)} columns")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
