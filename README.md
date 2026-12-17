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

The explicit `.venv/bin/` paths work without activating the environment.

## Write a workbook

Select the MiniSEED files before running the writer. For the P0023
submission, select contiguous traces with at least 24 hours of samples
and an end time before 2023-08-01 UTC. The local selection contains 96
traces. Point the glob at that set and supply the path to its GeoCSV.

```sh
.venv/bin/mermaid-iqoe write \
  --mseed /path/to/selected-waveforms/*.mseed \
  --geocsv /path/to/P0023.geocsv \
  --config docs/P0023.toml \
  --output P0023-iqoe.xlsx
```

Each invocation builds a fresh workbook with one row per eligible trace
supplied. To add or change waveforms, rerun the writer with the complete set
of waveform files for the new workbook and an unused output path.

**Start Date** and **End of Deployment** are the trace's first
and last sample times in UTC. Each endpoint uses the measured GeoCSV GPS fix at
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
offending trace, and the writer emits a warning per affected file. If
every trace is quarantined, the writer produces the sidecar and exits
with an error. The writer protects existing workbooks and sidecars from
overwrite.
