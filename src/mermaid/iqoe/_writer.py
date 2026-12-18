"""Prepare trace metadata and write the IQOE v6 workbook and quarantine report."""

from bisect import bisect_left, bisect_right
import csv
from importlib.resources import files
from pathlib import Path
from statistics import fmean
from tempfile import TemporaryDirectory
import tomllib
from typing import NamedTuple

from mermaid import geocsv
from obspy import Trace, UTCDateTime, read
from openpyxl import Workbook, load_workbook


def _config_token(text: str) -> str:
    """Strip asterisks and surrounding space, then casefold."""
    return text.replace("*", "").strip().casefold()


_TEMPLATE = "iqoe-hydrophone-metadata-submission_format-v6.xlsx"
_SUBMITTER_KEY = "Name(s) (First, optional middle, last):"
_SHARED_COLUMNS = {
    "metadata_visibility": ("A", "Public or Private*"),
    "data_contact": ("B", "Data Contact"),
    "deployment_mode": ("C", "Cabled or Autonomous"),
    "frequency_range": ("J", "Freq. Range (Hz)"),
    "duty_cycle_min_per_hour": ("L", "Duty Cycle (min/hr)"),
    "hydrophone_type": ("M", "Hydrophone Type"),
    "purpose": ("P", "Purpose"),
    "acknowledgement": ("Q", "Acknowledgement/Paper Citation"),
    "public_data_link": ("R", "***Public data link or DOI (optional)"),
}
_CONFIG_KEYS = {
    _config_token(_SUBMITTER_KEY): _SUBMITTER_KEY,
    "submitter_name": _SUBMITTER_KEY,
}
for _key, (_, _label) in _SHARED_COLUMNS.items():
    _CONFIG_KEYS[_key] = _key
    _CONFIG_KEYS[_config_token(_label)] = _key
_REQUIRED_CONFIG = {_SUBMITTER_KEY, *_SHARED_COLUMNS} - {
    "frequency_range", "duty_cycle_min_per_hour", "public_data_link",
}
_CONFIG_CHOICES = {
    "metadata_visibility": ("Public", "Private"),
    "deployment_mode": ("Cabled", "Autonomous"),
}
_REPORT_COLUMNS = (
    "mseed_path", "trace_id", "start_time_utc", "end_time_utc",
    "first_gps_time_utc", "last_gps_time_utc", "reason",
)


class _TraceRow(NamedTuple):
    """Waveform metadata and estimates for one eligible workbook row."""

    trace: Trace
    start_position: tuple[float, float]
    end_position: tuple[float, float]
    deployment_depth: float
    source_path: Path


def _read_config(path: Path) -> dict[str, str | float]:
    """Read TOML and return validated, normalized submission fields."""
    with path.open("rb") as stream:
        try:
            entries = tomllib.load(stream)
        except tomllib.TOMLDecodeError as error:
            raise ValueError(f"{path}: {error}") from error
    tokens = {key: _config_token(key) for key in entries}
    unknown = sorted(key for key, token in tokens.items() if token not in _CONFIG_KEYS)
    if unknown:
        raise ValueError(f"{path}: unknown TOML keys: {', '.join(unknown)}")
    config: dict[str, str | float] = {}
    for input_key, value in entries.items():
        key = _CONFIG_KEYS[tokens[input_key]]
        if key in config:
            raise ValueError(f"{path}: more than one TOML key supplies {key}")
        if key == "duty_cycle_min_per_hour" and value != "":
            try:
                if isinstance(value, bool):
                    raise ValueError
                value = float(value)
            except (ValueError, TypeError, OverflowError) as error:
                raise ValueError(f"{path}: {input_key} must be a number from 0 to 60") from error
            if not 0 <= value <= 60:
                raise ValueError(f"{path}: {input_key} must be a number from 0 to 60")
        elif not isinstance(value, str):
            raise ValueError(f"{path}: {input_key} must be a string")
        elif key in _CONFIG_CHOICES and value.strip():
            choices = _CONFIG_CHOICES[key]
            normalized = _config_token(value)
            match = next((choice for choice in choices if _config_token(choice) == normalized), None)
            if match is None:
                raise ValueError(f"{path}: {input_key} must be {' or '.join(choices)}")
            value = match
        config[key] = value
    missing = sorted(key for key in _REQUIRED_CONFIG if not str(config.get(key, "")).strip())
    if missing:
        raise ValueError(f"{path}: missing shared metadata: {', '.join(missing)}")
    return config


def _utc_text(nanoseconds: int) -> str:
    """Format epoch nanoseconds as UTC text to nine decimals."""
    return str(UTCDateTime(ns=nanoseconds, precision=9))


def _quarantine_entry(
    path: Path, trace: Trace, gps_times: list[int], reason: str
) -> tuple[str, ...]:
    """Record the trace identity, GPS coverage, and review reason."""
    return (
        str(path), trace.id,
        _utc_text(trace.stats.starttime.ns), _utc_text(trace.stats.endtime.ns),
        _utc_text(gps_times[0]), _utc_text(gps_times[-1]), reason,
    )


def _position_at(
    time: int, times: list[int], fixes: dict[int, set[tuple[float, float]]]
) -> tuple[float, float]:
    """Return GPS-derived latitude and longitude in degrees.

    Raise ValueError for timestamps outside GPS coverage or conflicting
    anchor positions.
    """
    index = bisect_left(times, time)
    if index < len(times) and times[index] == time:
        anchors = (time,)
    elif 0 < index < len(times):
        anchors = (times[index - 1], times[index])
    else:
        raise ValueError("outside measured GPS coverage")

    for anchor in anchors:
        if len(fixes[anchor]) > 1:
            raise ValueError(f"conflicting measured GPS positions at {_utc_text(anchor)}")
    if len(anchors) == 1:
        return next(iter(fixes[time]))

    before, after = anchors
    start_latitude, start_longitude = next(iter(fixes[before]))
    end_latitude, end_longitude = next(iter(fixes[after]))
    fraction = (time - before) / (after - before)
    latitude = start_latitude + fraction * (end_latitude - start_latitude)
    longitude_step = (end_longitude - start_longitude + 180) % 360 - 180
    longitude = (start_longitude + fraction * longitude_step + 180) % 360 - 180
    return latitude, longitude


def _deployment_depth(
    start: int, end: int, pressure_times: list[int], pressures_mbar: list[float]
) -> float | None:
    """Estimate depth from mean in-trace and bracketing pressures.

    Include the nearest reading on each side when available. Return None
    when no pressure readings exist. Depth is in metres positive down.
    """
    first = max(0, bisect_left(pressure_times, start) - 1)
    stop = bisect_right(pressure_times, end) + 1
    readings = pressures_mbar[first:stop]
    if not readings:
        return None
    # 100 mbar is 1 dbar, approximately 1 m of depth.
    return fmean(readings) / 100


def _prepare_workbook(config: dict[str, str | float], rows: list[_TraceRow]) -> Workbook:
    """Populate the IQOE template with shared fields and trace rows."""
    with files(__package__).joinpath(_TEMPLATE).open("rb") as stream:
        workbook = load_workbook(stream)
    sheet = workbook.active
    sheet["A1"] = f"{sheet['A1'].value}{config[_SUBMITTER_KEY]}"
    # Allow the full UTC timestamp to fit alongside populated cells.
    for column in "HI":
        sheet.column_dimensions[column].width = 32

    # The template has five blank data rows before the submission notes.
    if len(rows) > 5:
        sheet.insert_rows(9, amount=len(rows) - 5)
    for row, (trace, start, end, deployment_depth, _) in enumerate(rows, start=4):
        for key, (column, _) in _SHARED_COLUMNS.items():
            value = config.get(key)
            if value not in (None, ""):
                cell = sheet[f"{column}{row}"]
                cell.value = value
                if isinstance(value, str):
                    cell.data_type = "s"
        for column, coordinate in zip("DEFG", (*start, *end)):
            cell = sheet[f"{column}{row}"]
            cell.value = coordinate
            cell.number_format = "0.000000"
        for column, timestamp in (("H", trace.stats.starttime), ("I", trace.stats.endtime)):
            sheet[f"{column}{row}"] = f"{timestamp.datetime.isoformat(timespec='microseconds')}Z"
        sampling_rate = sheet[f"K{row}"]
        sampling_rate.value = trace.stats.sampling_rate
        sampling_rate.number_format = "0.000000"
        # The available MERMAID data provide no independent seafloor depth.
        sheet[f"N{row}"] = None
        sheet[f"O{row}"] = round(deployment_depth)
    return workbook


def write_workbook(
    mseed_paths: list[Path],
    geocsv_path: Path,
    config_path: Path,
    output: Path,
    *,
    min_duration: float | None = None,
    start_after_ns: int | None = None,
    end_before_ns: int | None = None,
) -> tuple[int, list[Path]]:
    """Write one float's workbook and any quarantine report.

    Apply the optional minimum duration and exclusive UTC time bounds.
    Return the workbook row count and the paths with quarantine entries.
    """
    if output.suffix.lower() != ".xlsx":
        raise ValueError("--output must be an .xlsx path")
    sidecar = output.with_suffix(".quarantine.csv")
    for path in (output, sidecar):
        if path.exists():
            raise FileExistsError(f"output already exists: {path}")

    config = _read_config(config_path)
    records, = geocsv.read(geocsv_path)
    gps = records.loc[records["type"].eq("gps")]
    fixes: dict[int, set[tuple[float, float]]] = {}
    for fix in gps.itertuples(index=False):
        time = UTCDateTime(fix.measured_time.to_pydatetime()).ns
        fixes.setdefault(time, set()).add((fix.measured_latitude, fix.measured_longitude))
    times = sorted(fixes)
    if not times:
        raise ValueError(f"{geocsv_path}: no measured GPS fixes")
    network, station = records.iloc[0][["network", "station"]]

    pressure = records.loc[
        records["type"].isin(["pressure", "waveform"]) & records["measured_pressure"].notna()
    ]
    # Waveform pressure is associated with the corrected waveform start.
    pressure = pressure.assign(
        pressure_time=pressure["measured_time"].fillna(pressure["derived_time"])
    ).sort_values("pressure_time", kind="stable")
    pressure_times = []
    pressures_mbar = []
    for observation in pressure.itertuples(index=False):
        pressure_times.append(UTCDateTime(observation.pressure_time.to_pydatetime()).ns)
        pressures_mbar.append(observation.measured_pressure)

    rows: list[_TraceRow] = []
    exclusions: list[tuple[str, ...]] = []
    quarantined_files = []
    for path in mseed_paths:
        if not path.is_file():
            raise ValueError(f"MiniSEED input is not a file: {path}")
        try:
            traces = read(str(path), format="MSEED", headonly=True)
        except Exception as error:
            raise ValueError(f"could not read MiniSEED {path}: {error}") from error
        if not traces:
            raise ValueError(f"{path}: no MiniSEED traces")
        file_rows = []
        file_exclusions = []
        file_has_gps_failure = False
        for trace in traces:
            stats = trace.stats
            start, end = stats.starttime.ns, stats.endtime.ns
            if (
                (start_after_ns is not None and start <= start_after_ns)
                or (end_before_ns is not None and end >= end_before_ns)
                or (min_duration is not None and stats.npts / stats.sampling_rate < min_duration)
            ):
                continue
            if (stats.network, stats.station) != (network, station):
                raise ValueError(f"{path}: trace {trace.id} does not match {network}.{station}")
            positions = []
            reasons = []
            for label, time in (("start", start), ("end", end)):
                try:
                    positions.append(_position_at(time, times, fixes))
                except ValueError as error:
                    file_has_gps_failure = True
                    reasons.append(f"{label}: {error}")
            if not reasons:
                depth = _deployment_depth(start, end, pressure_times, pressures_mbar)
                if depth is not None:
                    start_position, end_position = positions
                    file_rows.append(_TraceRow(trace, start_position, end_position, depth, path))
                    continue
                reasons.append("no measured GeoCSV pressure available for deployment depth")
            file_exclusions.append(_quarantine_entry(path, trace, times, "; ".join(reasons)))
        if file_exclusions:
            quarantined_files.append(path)
            exclusions.extend(file_exclusions)
        if not file_has_gps_failure:
            rows.extend(file_rows)

    # Traces on the same float with identical timing and rate describe one IQOE row.
    groups: dict[tuple[int, int, float], list[_TraceRow]] = {}
    for row in rows:
        stats = row.trace.stats
        key = (stats.starttime.ns, stats.endtime.ns, stats.sampling_rate)
        groups.setdefault(key, []).append(row)

    rows = []
    for group in groups.values():
        representative = group[0]
        rows.append(representative)
        if len(group) == 1:
            continue
        for index, row in enumerate(group):
            if index == 0:
                reason = "duplicate workbook row (retained)"
            else:
                reason = f"duplicate workbook row (excluded, same row as {representative.source_path})"
            quarantined_files.append(row.source_path)
            exclusions.append(_quarantine_entry(row.source_path, row.trace, times, reason))

    with TemporaryDirectory(dir=output.parent) as temporary_directory:
        staged_outputs = []
        if rows:
            staged_workbook = Path(temporary_directory) / output.name
            _prepare_workbook(config, rows).save(staged_workbook)
            staged_outputs.append((staged_workbook, output))
        if exclusions:
            staged_report = Path(temporary_directory) / sidecar.name
            with staged_report.open("w", newline="", encoding="utf-8") as stream:
                report = csv.writer(stream)
                report.writerow(_REPORT_COLUMNS)
                report.writerows(exclusions)
            staged_outputs.append((staged_report, sidecar))

        # Publish complete files and refuse to replace any concurrent output.
        published = []
        try:
            for source, destination in staged_outputs:
                destination.hardlink_to(source)
                published.append(destination)
        except OSError:
            for destination in published:
                destination.unlink()
            raise
    return len(rows), list(dict.fromkeys(quarantined_files))
