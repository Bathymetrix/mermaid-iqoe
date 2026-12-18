"""Exercise the workbook writer through its CLI using synthetic inputs."""

import csv
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from obspy import Stream, Trace, UTCDateTime
from openpyxl import load_workbook

from mermaid.iqoe.cli import main


_GEOCSV_HEADER = """\
# dataset: GeoCSV 2.0
# schema: MERMAID GeoCSV v1.0.0-rc2
# created: 2020-01-01T00:00:00.000000Z
# lineterminator: \\n
# delimiter: ,
# field_unit: unitless,iso8601,iso8601,unitless,unitless,unitless,unitless,unitless,degrees_north,degrees_east,degrees_north,degrees_east,mbar,mbar,hertz,unitless,seconds,seconds
# field_type: string,datetime,datetime,string,string,string,string,string,float,float,float,float,float,float,float,integer,float,float
type,measured_time,derived_time,network,station,location,channel,data_quality,measured_latitude,measured_longitude,estimated_latitude,estimated_longitude,measured_pressure,estimated_pressure,sample_rate,sample_count,clock_offset,time_correction_applied
"""
_CONFIG = """\
submitter_name = "Alex Rivera"
metadata_visibility = "Public"
data_contact = "alex@example.org"
deployment_mode = "Autonomous"
hydrophone_type = "MERMAID"
purpose = "Passive hydroacoustic recording"
acknowledgement = "Please acknowledge the MERMAID project."
"""


class WriterTest(unittest.TestCase):
    """Test the CLI using temporary GeoCSV and MiniSEED files."""

    def setUp(self):
        """Create isolated paths and a default configuration."""
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.geocsv = self.root / "P0006.geocsv"
        self.config = self.root / "P0006.toml"
        self.config.write_text(_CONFIG, encoding="utf-8")
        self.output = self.root / "iqoe.xlsx"
        self.sidecar = self.output.with_suffix(".quarantine.csv")
        self.epoch = UTCDateTime("2020-01-01")

    def write_metadata(self, fixes, pressures=(), waveform_pressures=()):
        """Write synthetic GPS, pressure, and waveform GeoCSV rows."""
        with self.geocsv.open("w", encoding="utf-8", newline="") as stream:
            stream.write(_GEOCSV_HEADER)
            rows = csv.writer(stream, lineterminator="\n")
            for offset, latitude, longitude in fixes:
                rows.writerow([
                    "gps", str(self.epoch + offset), "", "MH", "P0006", "", "", "",
                    latitude, longitude, "", "", "", "", "", "", "", "",
                ])
            for offset, pressure in pressures:
                rows.writerow([
                    "pressure", str(self.epoch + offset), "", "MH", "P0006", "", "", "",
                    "", "", "", "", pressure, "", "", "", "", "",
                ])
            for offset, pressure in waveform_pressures:
                quality = "D" if pressure is None else "Q"
                rows.writerow([
                    "waveform", "", str(self.epoch + offset), "MH", "P0006",
                    "00", "BDH", quality, "", "", 10, 20, pressure, "", 2, 20, "", 0,
                ])

    def write_mseed(self, filename, *spans):
        """Write zero-valued 2 Hz traces for the supplied spans."""
        path = self.root / filename
        traces = Stream()
        for index, (start, end) in enumerate(spans):
            traces.append(Trace(
                np.zeros(2 * (end - start) + 1, dtype=np.int32),
                header={
                    "network": "MH", "station": "P0006", "location": f"{index:02}",
                    "channel": "BDH", "starttime": self.epoch + start, "sampling_rate": 2,
                },
            ))
        traces.write(str(path), format="MSEED")
        return path

    def run_writer(self, *inputs, filters=()):
        """Invoke the CLI and return its status, stdout, and stderr."""
        stdout = StringIO()
        stderr = StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            status = main([
                "write", "--mseed", *map(str, inputs), "--geocsv", str(self.geocsv),
                "--config", str(self.config), "--output", str(self.output),
                *filters,
            ])
        return status, stdout.getvalue(), stderr.getvalue()

    def test_writes_trace_endpoints_and_keeps_template_notes(self):
        """Verify metadata, endpoint values, and template notes."""
        self.epoch += 0.123456
        self.config.write_text(
            """\
"Name(s) (First, optional middle, last):" = "Alex Rivera <alex@example.org>"
"public or private" = " PUBLIC* "
"Data Contact" = "alex@example.org"
"CABLED OR AUTONOMOUS" = "autonomous"
"Freq. Range (Hz)" = "0.1-10"
"Duty Cycle (min/hr)" = "60"
"Hydrophone Type" = "MERMAID"
"Purpose" = "Passive hydroacoustic recording"
"Acknowledgement/Paper Citation" = "Please acknowledge the MERMAID project."
"public data link or DOI (optional)" = "https://example.org/recordings"
""",
            encoding="utf-8",
        )
        self.write_metadata([(40, 14, -179), (0, 10, 179)], [(20, 150_000)])
        path = self.write_mseed("valid.mseed", (0, 20), (20, 40), (19, 40),
                                (18, 40), (17, 40), (16, 40))

        self.assertEqual(self.run_writer(path), (0, f"Wrote 6 rows to {self.output}\n", ""))
        workbook = load_workbook(self.output)
        self.addCleanup(workbook.close)
        sheet = workbook.active
        self.assertEqual(
            sheet["A1"].value,
            "Name(s) (First, optional middle, last): Alex Rivera <alex@example.org>",
        )
        self.assertEqual(sheet["A4"].value, "Public")
        self.assertEqual(sheet["C4"].value, "Autonomous")
        self.assertEqual(sheet["D4"].value, 10)
        self.assertEqual(sheet["E4"].value, 179)
        self.assertEqual(sheet["F4"].value, 12)
        self.assertEqual(sheet["G4"].value, -180)
        for column in "DEFG":
            self.assertEqual(sheet[f"{column}4"].number_format, "0.000000")
        self.assertEqual(sheet["H4"].value, "2020-01-01T00:00:00.123456Z")
        self.assertEqual(sheet["I4"].value, "2020-01-01T00:00:20.123456Z")
        for column in "HI":
            self.assertGreaterEqual(sheet.column_dimensions[column].width, len(sheet[f"{column}4"].value))
        self.assertEqual(sheet["J4"].value, "0.1-10")
        self.assertEqual(sheet["K4"].value, 2)
        self.assertEqual(sheet["K4"].number_format, "0.000000")
        self.assertEqual(sheet["L4"].value, 60)
        self.assertEqual(sheet["O4"].value, 1500)
        self.assertEqual(sheet["R4"].value, "https://example.org/recordings")
        self.assertEqual(sheet["G9"].value, -179)
        self.assertTrue(sheet["A10"].value.startswith("*Note"))
        self.assertFalse(self.sidecar.exists())

    def test_rejects_misspelled_submission_categories(self):
        """Verify rejection of invalid submission categories."""
        self.write_metadata([(0, 10, 20), (40, 14, 24)], [(20, 150_000)])
        path = self.write_mseed("valid.mseed", (10, 20))
        for original, typo, choices in (
            ('metadata_visibility = "Public"', '"Public or Private*" = "Publci"', "Public or Private"),
            ('deployment_mode = "Autonomous"', 'deployment_mode = "Autonmous"', "Cabled or Autonomous"),
        ):
            with self.subTest(choices=choices):
                self.config.write_text(_CONFIG.replace(original, typo), encoding="utf-8")
                status, _, stderr = self.run_writer(path)
                self.assertEqual(status, 1)
                self.assertIn(f"must be {choices}", stderr)
                self.assertFalse(self.output.exists())
                self.assertFalse(self.sidecar.exists())

    def test_estimates_depth_from_mean_of_internal_and_nearest_outside_pressures(self):
        """Verify rounded depths from the selected pressures."""
        self.write_metadata(
            [(0, 10, 20), (90, 14, 24)],
            [(70, 180_000), (30, 130_000), (25, 160_120), (4, 100_000),
             (19, 150_120), (40, 170_000), (20, 155_000)],
            waveform_pressures=[(22, 155_060), (45, 149_000), (77, None)],
        )
        path = self.write_mseed("depth.mseed", (20, 25), (20, 24), (45, 55), (75, 80), (31, 39))

        self.assertEqual(self.run_writer(path), (0, f"Wrote 5 rows to {self.output}\n", ""))
        workbook = load_workbook(self.output)
        self.addCleanup(workbook.close)
        sheet = workbook.active
        self.assertIsNone(sheet["N4"].value)
        self.assertEqual(sheet["O4"].value, 1501)
        self.assertEqual(sheet["O5"].value, 1551)
        self.assertEqual(sheet["O6"].value, 1663)
        self.assertEqual(sheet["O7"].value, 1800)
        self.assertEqual(sheet["O8"].value, 1500)
        self.assertFalse(self.sidecar.exists())

    def test_filters_each_trace_by_duration_and_exclusive_date_bounds(self):
        """Verify filters retain only the trace meeting all bounds."""
        self.write_metadata([(0, 10, 20), (40, 14, 24)], [(15, 150_000)])
        path = self.write_mseed("mixed.mseed", (0, 29), (1, 9), (10, 29), (10, 30), (11, 41))

        status, stdout, stderr = self.run_writer(path, filters=[
            "--duration", "19.5", "--startdate", "2019-12-31T19:00:00-05:00",
            "--enddate", "2020-01-01T00:00:30Z",
        ])
        self.assertEqual((status, stdout, stderr), (0, f"Wrote 1 rows to {self.output}\n", ""))
        workbook = load_workbook(self.output)
        self.addCleanup(workbook.close)
        self.assertEqual(workbook.active["H4"].value, "2020-01-01T00:00:10.000000Z")
        self.assertEqual(workbook.active["I4"].value, "2020-01-01T00:00:29.000000Z")
        self.assertIsNone(workbook.active["H5"].value)
        self.assertFalse(self.sidecar.exists())

    def test_reports_empty_selection_without_creating_outputs(self):
        """Verify an empty selection creates no output files."""
        self.write_metadata([(0, 10, 20), (40, 14, 24)], [(15, 150_000)])
        path = self.write_mseed("valid.mseed", (10, 20))

        status, stdout, stderr = self.run_writer(path, filters=["--startdate", "2020-01-02"])
        self.assertEqual(status, 1)
        self.assertEqual(stdout, "")
        self.assertIn("no MiniSEED traces matched the filters", stderr)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.sidecar.exists())

    def test_retains_one_duplicate_row_and_reports_all_matched_inputs(self):
        """Verify repeated and renamed files are grouped for review."""
        self.write_metadata([(0, 10, 20), (40, 14, 24)], [(20, 150_000)])
        original = self.write_mseed("original.mseed", (10, 20))
        renamed = self.root / "renamed.mseed"
        copyfile(original, renamed)
        other = self.write_mseed("other.mseed", (15, 25))

        status, stdout, stderr = self.run_writer(original, renamed, original, other)
        self.assertEqual(status, 0)
        self.assertEqual(stdout, f"Wrote 2 rows to {self.output}\n")
        self.assertEqual(stderr.count("warning:"), 2)
        workbook = load_workbook(self.output)
        self.addCleanup(workbook.close)
        self.assertEqual(workbook.active["H4"].value, "2020-01-01T00:00:10.000000Z")
        self.assertEqual(workbook.active["H5"].value, "2020-01-01T00:00:15.000000Z")
        self.assertIsNone(workbook.active["H6"].value)
        with self.sidecar.open(newline="") as stream:
            matches = list(csv.DictReader(stream))
        self.assertEqual([row["mseed_path"] for row in matches], [
            str(original), str(renamed), str(original),
        ])
        self.assertEqual(matches[0]["reason"], "duplicate workbook row (retained)")
        self.assertTrue(all("excluded" in row["reason"] for row in matches[1:]))

    def test_writes_only_quarantine_when_no_trace_has_pressure(self):
        """Verify missing pressure creates only a quarantine CSV."""
        self.write_metadata([(0, 10, 20), (40, 14, 24)])
        path = self.write_mseed("no-pressure.mseed", (10, 20))

        status, stdout, stderr = self.run_writer(path)
        self.assertEqual(status, 1)
        self.assertEqual(stdout, "")
        self.assertIn("all selected MiniSEED traces were quarantined", stderr)
        self.assertFalse(self.output.exists())
        with self.sidecar.open(newline="") as stream:
            record, = csv.DictReader(stream)
        self.assertEqual(record["reason"], "no measured GeoCSV pressure available for deployment depth")

    def test_quarantines_entire_file_when_one_trace_exceeds_coverage(self):
        """Verify one GPS coverage failure excludes the entire file."""
        self.write_metadata([(0, 10, 20), (40, 14, 24)], [(20, 150_000)])
        valid = self.write_mseed("valid.mseed", (10, 20))
        excluded = self.write_mseed("mixed.mseed", (10, 20), (20, 41))

        status, stdout, stderr = self.run_writer(valid, excluded)
        self.assertEqual(status, 0)
        self.assertEqual(stdout, f"Wrote 1 rows to {self.output}\n")
        self.assertEqual(stderr.count("warning:"), 1)
        workbook = load_workbook(self.output)
        self.addCleanup(workbook.close)
        self.assertEqual(workbook.active["D4"].value, 11)
        self.assertIsNone(workbook.active["D5"].value)
        with self.sidecar.open(newline="") as stream:
            record, = csv.DictReader(stream)
        self.assertEqual(record["mseed_path"], str(excluded))
        self.assertEqual(record["reason"], "end: outside measured GPS coverage")
        self.assertEqual(self.run_writer(valid, excluded)[0], 1)

    def test_reports_conflicting_anchor_when_all_inputs_are_quarantined(self):
        """Verify a conflicting GPS anchor is reported."""
        self.write_metadata([(0, 10, 20), (40, 14, 24), (40, 16, 24)])
        path = self.write_mseed("conflict.mseed", (0, 30))

        status, _, stderr = self.run_writer(path)
        self.assertEqual(status, 1)
        self.assertEqual(stderr.count("warning:"), 1)
        self.assertFalse(self.output.exists())
        with self.sidecar.open(newline="") as stream:
            record, = csv.DictReader(stream)
        self.assertIn("end: conflicting measured GPS positions", record["reason"])
        self.assertIn("2020-01-01T00:00:40", record["reason"])
