# mermaid-iqoe

`mermaid-iqoe` generates International Quiet Ocean Experiment (IQOE)
metadata workbooks for MERMAID recordings. Each run handles one float
and uses the [IQOE v6 submission template](src/mermaid/iqoe/iqoe-hydrophone-metadata-submission_format-v6.xlsx).

## Write a workbook

Install the package in a Python 3.11 or newer environment. From a source
checkout with an active virtual environment, run `python -m pip install .`.
To use a sibling checkout of the GeoCSV reader, run
`python -m pip install ../mermaid-geocsv .`.

```sh
mermaid-iqoe write \
  --mseed waveforms/*.mseed \
  --geocsv P0045.geocsv \
  --config P0045.toml \
  --output P0045-iqoe.xlsx
```

The writer uses one row per eligible trace. **Start Date** and **End of
Deployment** are the trace's first and last sample times in UTC. Each
endpoint uses the measured GeoCSV GPS fix at that time when available,
or linear interpolation between the two bracketing fixes. The sampling
rate in Hz comes from the MiniSEED trace header. Coordinates and sampling
rate are displayed to six decimal places as a display convention.

Deployment depth in metres is estimated from the arithmetic mean of all
measured GeoCSV pressures within the trace interval, including both endpoints,
plus the nearest reading strictly before and after the interval when available.
Standalone pressure rows use their measurement time. Waveform rows with
a measured pressure use the associated corrected waveform start time.
The writer uses approximately 1 metre per dbar and rounds the result to
the nearest whole metre. A trace with no available pressure readings is
quarantined.

The writer always leaves **Water Depth** (column N) blank. MERMAID
currently has no independent measurement of seafloor depth. Submitters
can fill this column in the workbook when they have a known value.

The frequency range is the approximate band over which the hydrophone
response is flat. Frequency range and duty cycle can be supplied in TOML.

The TOML file supplies shared submission metadata. Replace the example
values with the float's metadata.

```toml
"Name(s) (First, optional middle, last):" = "Alex Rivera <alex@example.org>"
"Public or Private*" = "Public"
"Data Contact" = "Alex Rivera <alex@example.org>"
"Cabled or Autonomous" = "Autonomous"
"Hydrophone Type" = "MERMAID"
"Purpose" = "Passive hydroacoustic recording"
"Acknowledgement/Paper Citation" = "Please acknowledge the MERMAID project."

# Optional. Omit to leave the cell blank.
# "Freq. Range (Hz)" = "0.1-10"
# "Duty Cycle (min/hr)" = 60
# "***Public data link or DOI (optional)" = "https://example.org/recordings"
```

The name field appears once above the table. Existing configs using keys
such as `submitter_name` and `data_contact` are also supported.

If any trace in a MiniSEED file exceeds measured GPS coverage or needs
conflicting fixes, the writer quarantines the entire file. If pressure is
unavailable for a trace, the writer quarantines that trace. The sidecar
`P0045-iqoe.quarantine.csv` records the reason and timing for each
offending trace, and the writer emits a warning per affected file. If
every trace is quarantined, the writer produces the sidecar and exits
with an error. The writer protects existing workbooks and sidecars from
overwrite.

Select submission inputs before invoking the writer. The P0023 submission
uses contiguous traces with at least 24 hours of samples and an end time
before 2023-08-01 UTC. The local selection contains 96 traces.
