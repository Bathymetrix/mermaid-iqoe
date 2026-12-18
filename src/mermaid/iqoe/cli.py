"""Command-line interface for MERMAID IQOE metadata exports."""

import argparse
from datetime import datetime
from math import isfinite
from pathlib import Path
import sys

from obspy import UTCDateTime

from ._writer import write_workbook


def _parse_duration(value: str) -> float:
    """Parse a finite nonnegative duration in seconds."""
    try:
        duration = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("expected a nonnegative duration in seconds") from error
    if duration < 0 or not isfinite(duration):
        raise argparse.ArgumentTypeError("expected a nonnegative duration in seconds")
    return duration


def _parse_utc_time(value: str) -> int:
    """Parse an ISO 8601 date or timestamp as UTC epoch nanoseconds."""
    try:
        return UTCDateTime(datetime.fromisoformat(value)).ns
    except (ValueError, OverflowError) as error:
        raise argparse.ArgumentTypeError("expected an ISO 8601 date or timestamp") from error


def main(argv: list[str] | None = None) -> int:
    """Run the writer CLI and return an exit code."""
    parser = argparse.ArgumentParser(prog="mermaid-iqoe", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    writer = commands.add_parser("write", help="Write an IQOE workbook for one float")
    writer.add_argument("--mseed", required=True, nargs="+", type=Path, help="MiniSEED path(s)")
    writer.add_argument("--geocsv", required=True, type=Path, help="MERMAID GeoCSV path")
    writer.add_argument("--config", required=True, type=Path, help="Shared metadata TOML path")
    writer.add_argument("--output", required=True, type=Path, help="Output .xlsx path")
    writer.add_argument("--duration", type=_parse_duration, metavar="SECONDS",
                        help="Minimum trace duration in seconds")
    writer.add_argument("--startdate", type=_parse_utc_time, metavar="DATE",
                        help="Require the trace start to be after this ISO 8601 date or time")
    writer.add_argument("--enddate", type=_parse_utc_time, metavar="DATE",
                        help="Require the trace end to be before this ISO 8601 date or time")
    args = parser.parse_args(argv)
    if args.startdate is not None and args.enddate is not None and args.startdate >= args.enddate:
        writer.error("--startdate must be before --enddate")

    try:
        row_count, quarantined_files = write_workbook(
            args.mseed, args.geocsv, args.config, args.output,
            min_duration=args.duration, start_after_ns=args.startdate, end_before_ns=args.enddate,
        )
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    sidecar = args.output.with_suffix(".quarantine.csv")
    for path in quarantined_files:
        print(f"warning: quarantine entries for {path}. See {sidecar}", file=sys.stderr)
    if not row_count:
        if quarantined_files:
            print("error: all selected MiniSEED traces were quarantined", file=sys.stderr)
        else:
            print("error: no MiniSEED traces matched the filters", file=sys.stderr)
        return 1
    print(f"Wrote {row_count} rows to {args.output}")
    return 0
