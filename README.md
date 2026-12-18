# mermaid-iqoe

`mermaid-iqoe` generates International Quiet Ocean Experiment (IQOE)
metadata workbooks for MERMAID recordings. Each run handles one float
and uses the [IQOE v6 submission template](src/mermaid/iqoe/iqoe-hydrophone-metadata-submission_format-v6.xlsx).

## Install

From the `mermaid-iqoe` checkout, use Python 3.11 or newer to create a
virtual environment if `.venv` is absent:

```sh
python3 -m venv .venv
```

Check out `mermaid-geocsv` next to `mermaid-iqoe` and install both local
checkouts into the virtual environment:

```sh
.venv/bin/python -m pip install ../mermaid-geocsv .
```

If your configured package index provides a compatible `mermaid-geocsv`
release, you can use `.venv/bin/python -m pip install .`.

## Write a workbook

For the P0023 submission, keep traces with at least 24 hours of samples
and an end time before 2023-08-01 UTC. These filters select 96 traces
from the local P0023 buffer.

With virtual environment active:

```sh
mermaid-iqoe write \
  --mseed $MERMAID/buffers/P0023/mseed/*.mseed \
  --geocsv $MERMAID/metadata/geocsv/452.020-P-23.geocsv \
  --config config/P0023.toml \
  --duration 86400 \
  --enddate 2023-08-01 \
  --output P0023-iqoe.xlsx
```

The filters are optional and apply to individual traces:

- `--duration SECONDS` keeps traces with at least this many seconds of
  samples, calculated as sample count divided by sample rate.
- `--startdate DATE` requires the first sample to be strictly after the
  specified time. Omit it to include the earliest supplied traces.
- `--enddate DATE` requires the last sample to be strictly before the
  specified time. Omit it to include the latest supplied traces.

Dates and timestamps use ISO 8601. A date by itself means midnight UTC,
and timestamps without a zone are interpreted in UTC. The writer skips
traces outside the requested selection before checking them for quarantine.

Each invocation builds a fresh workbook with one row per unique eligible
trace interval and sampling rate for the float. To add or change waveforms,
rerun the writer with the complete set of waveform files and an unused
output path.
After writing the workbook, the CLI prints its row count and path to stdout.

**Start Date** and **End of Deployment** are the trace's first and last
sample times, stored as ISO 8601 UTC text with six fractional-second digits
(`2019-03-08T12:48:39.825000Z`). Each endpoint uses the measured GeoCSV GPS fix at
that time when available, or linear interpolation between the two bracketing
fixes. The sampling rate in Hz comes from the MiniSEED trace header. Coordinates
and sampling rate are displayed to six decimal places as a display convention.

Deployment depth in metres is estimated from the arithmetic mean of all measured
GeoCSV pressures within the trace interval, including both endpoints, plus the
nearest reading strictly before and after the interval when available.
Standalone pressure rows use their measurement time. Waveform rows with a
measured pressure use the associated corrected waveform start time. The
writer uses approximately 1 metre per dbar and rounds the result to the
nearest whole metre. A trace with no available pressure readings is quarantined.

The writer always leaves **Water Depth** (column N) blank. MERMAID
currently has no independent measurement of seafloor depth. Submitters
can fill this column in the workbook when they have a known value.

The frequency range is the approximate band over which the hydrophone
response is flat.

The TOML file supplies additional shared submission metadata. Replace the
example values with the float's metadata.

```toml
"Name(s) (First, optional middle, last):" = "Joel D. Simon <jdsimon@bathymetrix.com>"
"Public or Private*" = "Public"
"Data Contact" = "mermaid@princeton.edu"
"Cabled or Autonomous" = "Autonomous"
"Freq. Range (Hz)" = "0.1-10"
"Duty Cycle (min/hr)" = "60"
"Hydrophone Type" = "High Tech HTI-96-Min Hex"
"Purpose" = "Mobile Earthquake Recording in Marine Areas by Independent Divers (MERMAID)"
"Acknowledgement/Paper Citation" = "https://doi.org/10.1093/gji/ggab271, https://doi.org/10.1093/gji/ggab296"
"***Public data link or DOI (optional)" = "https://doi.org/10.7914/SN/MH"
```

The name field appears once above the table. Existing configs using keys
such as `submitter_name` and `data_contact` are also supported.
Visibility must be `Public` or `Private`, and deployment mode must be
`Cabled` or `Autonomous`. Matching ignores capitalization and asterisks in
workbook labels and these choices. The writer uses the workbook spelling in
the output.

If any trace in a MiniSEED file exceeds measured GPS coverage or needs
conflicting fixes, the writer quarantines the entire file. If pressure is
unavailable for a trace, the writer quarantines that trace. The sidecar
`P0023-iqoe.quarantine.csv` records the reason and timing for each
offending trace, and the writer emits a warning per affected file.
Traces with identical start and end timestamps and sampling rates produce
one workbook row. Every matched input is listed in the quarantine CSV,
including the retained representative, with its disposition. If every
trace is excluded, the writer produces the sidecar and exits
with an error. The writer protects existing workbooks and sidecars from
overwrite.
