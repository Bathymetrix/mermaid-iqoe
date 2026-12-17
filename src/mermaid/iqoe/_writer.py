"""Prepare trace metadata and write the IQOE v6 workbook and quarantine report."""

from bisect import bisect_left, bisect_right
import csv
from importlib.resources import files
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
import tomllib
from typing import NamedTuple

from mermaid import geocsv
from obspy import Trace, UTCDateTime, read
from openpyxl import Workbook, load_workbook


_TEMPLATE = "iqoe-hydrophone-metadata-submission_format-v6.xlsx"
_SUBMITTER_KEY = "Name(s) (First, optional middle, last):"
_SHARED_COLUMNS = {
    "metadata_visibility": "A",
    "data_contact": "B",
    "deployment_mode": "C",
    "hydrophone_type": "M",
    "purpose": "P",
    "acknowledgement": "Q",
    "public_data_link": "R",
}
_REQUIRED_CONFIG = {_SUBMITTER_KEY, *_SHARED_COLUMNS} - {"public_data_link"}
_REPORT_COLUMNS = (
    "mseed_path", "trace_id", "start_time_utc", "end_time_utc",
    "first_gps_time_utc", "last_gps_time_utc", "reason",
)


class _TraceRow(NamedTuple):
    trace: Trace
    start_position: tuple[float, float]
    end_position: tuple[float, float]
    deployment_depth: float | None


def _read_config(path: Path) -> dict[str, str]:
    with path.open("rb") as stream:
        try:
            config = tomllib.load(stream)
        except tomllib.TOMLDecodeError as error:
            raise ValueError(f"{path}: {error}") from error
    if "submitter_name" in config:
        if _SUBMITTER_KEY in config:
            raise ValueError(f'{path}: specify only one of "{_SUBMITTER_KEY}" and submitter_name')
        config[_SUBMITTER_KEY] = config.pop("submitter_name")
    unknown = config.keys() - _REQUIRED_CONFIG - {"public_data_link"}
    if unknown:
        raise ValueError(f"{path}: unknown TOML keys: {', '.join(sorted(unknown))}")
    for key, value in config.items():
        if not isinstance(value, str):
            raise ValueError(f"{path}: {key} must be a string")
    missing = sorted(key for key in _REQUIRED_CONFIG if not config.get(key, "").strip())
    if missing:
        raise ValueError(f"{path}: missing shared metadata: {', '.join(missing)}")
    return config


def _utc_text(nanoseconds: int) -> str:
    return str(UTCDateTime(ns=nanoseconds, precision=9))


def _position_at(
    time: int, times: list[int], fixes: dict[int, set[tuple[float, float]]]
) -> tuple[float, float]:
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
    """Estimate metres positive down from in-trace and bracketing pressures."""
    # Keep both endpoints and one strictly outside observation on each side.
    first = max(0, bisect_left(pressure_times, start) - 1)
    stop = bisect_right(pressure_times, end) + 1
    readings = pressures_mbar[first:stop]
    if not readings:
        return None
    # 100 mbar is 1 dbar, approximately 1 m of depth.
    return median(readings) / 100


def _prepare_workbook(config: dict[str, str], rows: list[_TraceRow]) -> Workbook:
    with files(__package__).joinpath(_TEMPLATE).open("rb") as stream:
        workbook = load_workbook(stream)
    sheet = workbook.active
    sheet["A1"] = sheet["A1"].value + config[_SUBMITTER_KEY]

    # The template has five blank data rows before the submission notes.
    if len(rows) > 5:
        sheet.insert_rows(9, amount=len(rows) - 5)
    for row, (trace, start, end, deployment_depth) in enumerate(rows, start=4):
        for key, column in _SHARED_COLUMNS.items():
            if value := config.get(key):
                cell = sheet[f"{column}{row}"]
                cell.value = value
                cell.data_type = "s"
        for column, coordinate in zip("DEFG", (*start, *end)):
            cell = sheet[f"{column}{row}"]
            cell.value = coordinate
            cell.number_format = "0.000"
        for column, timestamp in (("H", trace.stats.starttime), ("I", trace.stats.endtime)):
            cell = sheet[f"{column}{row}"]
            cell.value = timestamp.datetime
            cell.number_format = "d-mmm-yy"
        sheet[f"K{row}"] = trace.stats.sampling_rate
        # The available MERMAID data provide no independent seafloor depth.
        sheet[f"N{row}"] = None
        sheet[f"O{row}"] = deployment_depth
    return workbook


def write_workbook(
    mseed_paths: list[Path], geocsv_path: Path, config_path: Path, output: Path
) -> tuple[int, list[Path]]:
    """Write one workbook for a float and report GPS-related exclusions."""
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

    pressure = records.loc[records["type"].eq("pressure")].sort_values(
        "measured_time", kind="stable"
    )
    pressure_times = []
    pressures_mbar = []
    for observation in pressure.itertuples(index=False):
        pressure_times.append(UTCDateTime(observation.measured_time.to_pydatetime()).ns)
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
        for trace in traces:
            if (trace.stats.network, trace.stats.station) != (network, station):
                raise ValueError(f"{path}: trace {trace.id} does not match {network}.{station}")
            start, end = trace.stats.starttime.ns, trace.stats.endtime.ns
            positions = []
            reasons = []
            for label, time in (("start", start), ("end", end)):
                try:
                    positions.append(_position_at(time, times, fixes))
                except ValueError as error:
                    reasons.append(f"{label}: {error}")
            if reasons:
                file_exclusions.append((
                    str(path), trace.id, _utc_text(start), _utc_text(end),
                    _utc_text(times[0]), _utc_text(times[-1]), "; ".join(reasons),
                ))
            else:
                start_position, end_position = positions
                depth = _deployment_depth(start, end, pressure_times, pressures_mbar)
                file_rows.append(_TraceRow(trace, start_position, end_position, depth))
        if file_exclusions:
            quarantined_files.append(path)
            exclusions.extend(file_exclusions)
        else:
            rows.extend(file_rows)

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
