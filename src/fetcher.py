"""Load CFTC Legacy Futures-Only positions for the tracked contracts.

Order of preference:
1. a fresh local cache (skipped with ``refresh=True``),
2. the CFTC Socrata API (dataset 6dca-aqww),
3. the ``deacot{year}.zip`` files on cftc.gov, used when Socrata fails.

Every source returns the same normalized raw weekly positions. No metrics are
computed here: nets, flows and indices belong to ``engine.py``.
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol, Sequence

import pandas as pd
import requests

from src.contracts import BY_CODE, all_codes

logger = logging.getLogger(__name__)

SOCRATA_URL = "https://publicreporting.cftc.gov/resource/6dca-aqww.json"
DATE_FIELD = "report_date_as_yyyy_mm_dd"
CODE_FIELD = "cftc_contract_market_code"

# Socrata column -> normalized column. If the API renames a field, fix it here.
FIELD_MAP: dict[str, str] = {
    "noncomm_positions_long_all": "noncomm_long",
    "noncomm_positions_short_all": "noncomm_short",
    "comm_positions_long_all": "comm_long",
    "comm_positions_short_all": "comm_short",
    "open_interest_all": "open_interest",
}
COLUMNS: list[str] = ["report_date", "code", "symbol", *FIELD_MAP.values()]

# The yearly zip files hold one comma-delimited text file with CFTC's own headers.
ZIP_URL = "https://www.cftc.gov/files/dea/history/deacot{year}.zip"
ZIP_DATE_FIELD = "As of Date in Form YYYY-MM-DD"
ZIP_CODE_FIELD = "CFTC Contract Market Code"
ZIP_FIELD_MAP: dict[str, str] = {
    "Noncommercial Positions-Long (All)": "noncomm_long",
    "Noncommercial Positions-Short (All)": "noncomm_short",
    "Commercial Positions-Long (All)": "comm_long",
    "Commercial Positions-Short (All)": "comm_short",
    "Open Interest (All)": "open_interest",
}
USER_AGENT = "cot-decision-engine (portfolio project)"

DEFAULT_LOOKBACK_WEEKS = 40
PAGE_SIZE = 1000
MAX_PAGES = 100
TIMEOUT_SECONDS = 30
ZIP_TIMEOUT_SECONDS = 60

DEFAULT_CACHE_DIR = Path("data/cache")
CACHE_MAX_AGE = timedelta(hours=12)
CACHE_NAME = "legacy_futures_only"

_CODE_PATTERN = re.compile(r"[0-9A-Z]{6}")


class FetchError(RuntimeError):
    """The CFTC data could not be fetched or had an unusable shape."""


class HttpSession(Protocol):
    """The slice of ``requests.Session`` the fetcher needs (easy to fake in tests)."""

    def get(
        self,
        url: str,
        *,
        params: dict[str, Any],
        headers: dict[str, str],
        timeout: float,
    ) -> Any: ...


@dataclass(frozen=True, eq=False)
class PositionsResult:
    """What ``load_positions`` returns.

    ``source`` is where the data originally came from ("socrata" or "zip"), even
    when it is served from the cache. ``warnings`` lists anything the report
    should mention, such as a fallback to the zip files.
    """

    frame: pd.DataFrame
    source: str
    fetched_at: datetime
    from_cache: bool
    warnings: tuple[str, ...] = ()


def default_start_date(
    today: date | None = None, weeks: int = DEFAULT_LOOKBACK_WEEKS
) -> date:
    """Return the first report date to request: ``weeks`` weeks before ``today``."""
    return (today or date.today()) - timedelta(weeks=weeks)


def _check_codes(codes: Sequence[str]) -> None:
    for code in codes:
        if not _CODE_PATTERN.fullmatch(code):
            raise ValueError(f"Invalid CFTC contract code: {code!r}")


def build_where(codes: Sequence[str], start: date) -> str:
    """Build the SoQL ``$where`` clause for the given contract codes and start date."""
    _check_codes(codes)
    code_list = ", ".join(f"'{code}'" for code in codes)
    return (
        f"{CODE_FIELD} in({code_list}) "
        f"AND {DATE_FIELD} >= '{start.isoformat()}T00:00:00.000'"
    )


# ------------------------------------------------------------------ LOADER
def load_positions(
    start: date | None = None,
    codes: Sequence[str] | None = None,
    *,
    refresh: bool = False,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    max_age: timedelta = CACHE_MAX_AGE,
    session: HttpSession | None = None,
    app_token: str | None = None,
    now: datetime | None = None,
) -> PositionsResult:
    """Return weekly positions from the cache, Socrata, or the zip fallback.

    A fetch that fails or returns no rows is never cached. If Socrata fails, the
    zip files are tried; if both fail, ``FetchError`` explains why for each.

    Raises:
        FetchError: every source failed.
        ValueError: a code is not a 6-character CFTC code.
    """
    moment = now or datetime.now(timezone.utc)
    start_date = start or default_start_date(moment.date())
    code_list = list(codes) if codes is not None else all_codes()
    _check_codes(code_list)

    if not refresh:
        cached = _read_cache(cache_dir, start_date, code_list, moment, max_age)
        if cached is not None:
            return cached

    own_session = requests.Session() if session is None else None
    http: HttpSession = session if session is not None else own_session  # type: ignore[assignment]
    warnings: list[str] = []
    try:
        try:
            frame = fetch_socrata(
                start_date, code_list, session=http, app_token=app_token
            )
            if frame.empty:
                raise FetchError(
                    "CFTC Socrata API returned no rows for the tracked contracts."
                )
            source = "socrata"
        except FetchError as socrata_error:
            message = (
                f"Socrata fetch failed ({socrata_error}); "
                "used the CFTC zip fallback."
            )
            logger.warning(message)
            warnings.append(message)
            try:
                frame = fetch_zip(
                    start_date, code_list, session=http, today=moment.date()
                )
                if frame.empty:
                    raise FetchError(
                        "The CFTC zip files had no rows for the tracked contracts."
                    )
            except FetchError as zip_error:
                raise FetchError(
                    f"All sources failed. Socrata: {socrata_error} | Zip: {zip_error}"
                ) from zip_error
            source = "zip"
    finally:
        if own_session is not None:
            own_session.close()

    try:
        _write_cache(cache_dir, frame, source, moment, start_date, code_list, warnings)
    except OSError as exc:
        message = f"Could not write the cache in {cache_dir}: {exc}"
        logger.warning(message)
        warnings.append(message)

    return PositionsResult(
        frame=frame,
        source=source,
        fetched_at=moment,
        from_cache=False,
        warnings=tuple(warnings),
    )


# ----------------------------------------------------------------- SOCRATA
def fetch_socrata(
    start: date | None = None,
    codes: Sequence[str] | None = None,
    *,
    session: HttpSession | None = None,
    app_token: str | None = None,
    page_size: int = PAGE_SIZE,
) -> pd.DataFrame:
    """Fetch weekly positions for the tracked contracts since ``start``.

    Returns a DataFrame with the columns in ``COLUMNS``, sorted by contract code
    and report date. Position columns use pandas' nullable ``Int64`` so a missing
    or non-numeric value becomes ``<NA>`` for the validator to report; it is never
    silently filled.

    Raises:
        FetchError: the API is unreachable, returns an error, or returns data
            that does not have the expected shape.
        ValueError: a code in ``codes`` is not a 6-character CFTC code.
    """
    start_date = start or default_start_date()
    code_list = list(codes) if codes is not None else all_codes()
    token = app_token or os.environ.get("SOCRATA_APP_TOKEN")
    headers = {"X-App-Token": token} if token else {}
    where = build_where(code_list, start_date)

    own_session = requests.Session() if session is None else None
    http: HttpSession = session if session is not None else own_session  # type: ignore[assignment]
    try:
        rows = _fetch_all_pages(http, where, headers, page_size)
    finally:
        if own_session is not None:
            own_session.close()
    return _to_frame(rows)


def _fetch_all_pages(
    http: HttpSession, where: str, headers: dict[str, str], page_size: int
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for page_number in range(MAX_PAGES):
        params = {
            "$where": where,
            "$order": f"{DATE_FIELD} ASC, {CODE_FIELD} ASC",
            "$limit": page_size,
            "$offset": page_number * page_size,
        }
        page = _get_json(http, params, headers)
        rows.extend(page)
        if len(page) < page_size:
            return rows
    raise FetchError(
        f"Stopped after {MAX_PAGES} pages; the query returned more rows than expected."
    )


def _get_json(
    http: HttpSession, params: dict[str, Any], headers: dict[str, str]
) -> list[dict[str, Any]]:
    try:
        response = http.get(
            SOCRATA_URL, params=params, headers=headers, timeout=TIMEOUT_SECONDS
        )
    except requests.RequestException as exc:
        raise FetchError(f"Could not reach the CFTC Socrata API: {exc}") from exc
    if response.status_code != 200:
        raise FetchError(
            f"CFTC Socrata API returned HTTP {response.status_code}: "
            f"{str(response.text)[:200]}"
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise FetchError("CFTC Socrata API returned invalid JSON.") from exc
    if not isinstance(payload, list):
        raise FetchError("CFTC Socrata API returned an unexpected response shape.")
    return payload


def _to_frame(rows: list[dict[str, Any]]) -> pd.DataFrame:
    if not rows:
        return _empty_frame()
    return _normalize(pd.DataFrame(rows), DATE_FIELD, CODE_FIELD, FIELD_MAP)


# --------------------------------------------------------------------- ZIP
def fetch_zip(
    start: date | None = None,
    codes: Sequence[str] | None = None,
    *,
    session: HttpSession | None = None,
    today: date | None = None,
) -> pd.DataFrame:
    """Fetch the same data from the yearly ``deacot{year}.zip`` files on cftc.gov.

    One zip is read per calendar year in the window. A missing zip for a year
    after the first (for example early January, before the first report of the
    year) is skipped; a missing zip for the first year is an error.

    Raises:
        FetchError: a download fails, or a file is not the expected shape.
        ValueError: a code is not a 6-character CFTC code.
    """
    end_date = today or date.today()
    start_date = start or default_start_date(end_date)
    code_list = list(codes) if codes is not None else all_codes()
    _check_codes(code_list)

    own_session = requests.Session() if session is None else None
    http: HttpSession = session if session is not None else own_session  # type: ignore[assignment]
    frames: list[pd.DataFrame] = []
    try:
        for index, year in enumerate(range(start_date.year, end_date.year + 1)):
            content = _download_zip(http, year)
            if content is None:
                if index == 0:
                    raise FetchError(f"CFTC has no zip file for {year}.")
                continue
            frames.append(_read_zip(content, year))
    finally:
        if own_session is not None:
            own_session.close()

    raw = pd.concat(frames, ignore_index=True)
    _require_columns(raw, {ZIP_DATE_FIELD, ZIP_CODE_FIELD, *ZIP_FIELD_MAP})
    raw = raw[raw[ZIP_CODE_FIELD].isin(code_list)]
    if raw.empty:
        return _empty_frame()
    frame = _normalize(raw, ZIP_DATE_FIELD, ZIP_CODE_FIELD, ZIP_FIELD_MAP)
    return frame[frame["report_date"] >= pd.Timestamp(start_date)].reset_index(drop=True)


def _download_zip(http: HttpSession, year: int) -> bytes | None:
    url = ZIP_URL.format(year=year)
    try:
        response = http.get(
            url,
            params={},
            headers={"User-Agent": USER_AGENT},
            timeout=ZIP_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise FetchError(f"Could not download {url}: {exc}") from exc
    if response.status_code == 404:
        return None
    if response.status_code != 200:
        raise FetchError(
            f"CFTC zip download returned HTTP {response.status_code} for {url}"
        )
    return response.content


def _read_zip(content: bytes, year: int) -> pd.DataFrame:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = [
                name
                for name in archive.namelist()
                if name.lower().endswith((".txt", ".csv"))
            ]
            if not names:
                raise FetchError(f"The {year} zip file has no data file.")
            with archive.open(names[0]) as handle:
                raw = pd.read_csv(
                    handle,
                    dtype=str,
                    skipinitialspace=True,
                    encoding="utf-8",
                    encoding_errors="replace",
                )
    except zipfile.BadZipFile as exc:
        raise FetchError(
            f"The {year} file from CFTC is not a valid zip archive."
        ) from exc
    except (pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
        raise FetchError(f"The {year} data file could not be parsed: {exc}") from exc

    raw.columns = [str(column).strip() for column in raw.columns]
    for column in raw.columns:
        raw[column] = raw[column].str.strip()
    return raw


# ------------------------------------------------------------ NORMALIZING
def _require_columns(raw: pd.DataFrame, required: set[str]) -> None:
    missing = sorted(required - set(raw.columns))
    if missing:
        raise FetchError(
            f"Response is missing expected columns {missing}. "
            f"Columns received: {sorted(raw.columns)}"
        )


def _normalize(
    raw: pd.DataFrame,
    date_field: str,
    code_field: str,
    field_map: dict[str, str],
) -> pd.DataFrame:
    _require_columns(raw, {date_field, code_field, *field_map})
    unknown = sorted(str(c) for c in set(raw[code_field]) - set(BY_CODE))
    if unknown:
        raise FetchError(f"Response contains untracked contract codes: {unknown}")

    frame = pd.DataFrame(
        {
            "report_date": pd.to_datetime(raw[date_field], errors="coerce")
            .dt.normalize()
            .astype("datetime64[ns]"),
            "code": raw[code_field].astype(str),
            "symbol": raw[code_field].map(lambda code: BY_CODE[code].symbol),
        }
    )
    for source, target in field_map.items():
        frame[target] = pd.to_numeric(raw[source], errors="coerce").astype("Int64")
    return frame.sort_values(["code", "report_date"]).reset_index(drop=True)


def _empty_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "report_date": pd.Series(dtype="datetime64[ns]"),
            "code": pd.Series(dtype="object"),
            "symbol": pd.Series(dtype="object"),
            **{column: pd.Series(dtype="Int64") for column in FIELD_MAP.values()},
        }
    )


# ------------------------------------------------------------------- CACHE
def _cache_paths(cache_dir: Path) -> tuple[Path, Path]:
    return cache_dir / f"{CACHE_NAME}.csv", cache_dir / f"{CACHE_NAME}.meta.json"


def _write_cache(
    cache_dir: Path,
    frame: pd.DataFrame,
    source: str,
    fetched_at: datetime,
    start: date,
    codes: Sequence[str],
    warnings: Sequence[str],
) -> None:
    data_path, meta_path = _cache_paths(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)

    data_tmp = data_path.with_name(data_path.name + ".tmp")
    frame.to_csv(data_tmp, index=False, date_format="%Y-%m-%d")
    data_tmp.replace(data_path)

    meta = {
        "source": source,
        "fetched_at": fetched_at.isoformat(),
        "start": start.isoformat(),
        "codes": sorted(codes),
        "rows": len(frame),
        "warnings": list(warnings),
    }
    meta_tmp = meta_path.with_name(meta_path.name + ".tmp")
    meta_tmp.write_text(json.dumps(meta, indent=2))
    meta_tmp.replace(meta_path)


def _read_cache(
    cache_dir: Path,
    start: date,
    codes: Sequence[str],
    now: datetime,
    max_age: timedelta,
) -> PositionsResult | None:
    """Return the cached data if it is fresh and covers the request, else None.

    A missing, damaged or mismatched cache is just a miss, never an error.
    """
    data_path, meta_path = _cache_paths(cache_dir)
    if not (data_path.exists() and meta_path.exists()):
        return None
    try:
        meta = json.loads(meta_path.read_text())
        fetched_at = datetime.fromisoformat(meta["fetched_at"])
        if fetched_at.tzinfo is None:
            fetched_at = fetched_at.replace(tzinfo=timezone.utc)
        cached_start = date.fromisoformat(meta["start"])
        cached_codes = set(meta["codes"])
        expected_rows = int(meta["rows"])
        source = str(meta["source"])
        warnings = tuple(str(w) for w in meta.get("warnings", []))
        frame = pd.read_csv(
            data_path,
            dtype={
                "code": str,
                "symbol": str,
                **{column: "Int64" for column in FIELD_MAP.values()},
            },
            parse_dates=["report_date"],
        )
    except (OSError, ValueError, KeyError, TypeError, pd.errors.ParserError):
        return None

    if list(frame.columns) != COLUMNS or len(frame) != expected_rows:
        return None
    age = now - fetched_at
    if age < timedelta(0) or age >= max_age:
        return None
    if cached_start > start or not set(codes) <= cached_codes:
        return None

    frame["report_date"] = frame["report_date"].astype("datetime64[ns]")
    frame = frame[
        frame["code"].isin(codes) & (frame["report_date"] >= pd.Timestamp(start))
    ].reset_index(drop=True)
    if frame.empty:
        return None
    return PositionsResult(
        frame=frame,
        source=source,
        fetched_at=fetched_at,
        from_cache=True,
        warnings=warnings,
    )
