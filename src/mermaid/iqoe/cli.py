"""Command-line interface for MERMAID IQOE metadata exports."""

import argparse
from pathlib import Path
import sys

from ._writer import write_workbook


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mermaid-iqoe", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    writer = commands.add_parser("write", help="Write an IQOE workbook for one float")
    writer.add_argument("--mseed", required=True, nargs="+", type=Path, help="MiniSEED paths")
    writer.add_argument("--geocsv", required=True, type=Path, help="MERMAID GeoCSV path")
    writer.add_argument("--config", required=True, type=Path, help="Shared metadata TOML path")
    writer.add_argument("--output", required=True, type=Path, help="Output .xlsx path")
    args = parser.parse_args(argv)

    try:
        row_count, quarantined_files = write_workbook(
            args.mseed, args.geocsv, args.config, args.output
        )
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    sidecar = args.output.with_suffix(".quarantine.csv")
    for path in quarantined_files:
        print(f"warning: quarantine entries for {path}. See {sidecar}", file=sys.stderr)
    if not row_count:
        print("error: all MiniSEED traces were quarantined", file=sys.stderr)
        return 1
    return 0
