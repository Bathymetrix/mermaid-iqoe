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

The writer estimates each trace's start and end coordinates from measured GPS
fixes. It uses the trace's UTC start and end timestamps for the date columns
and reports the nominal sampling frequency in Hz from the trace metadata.
The workbook contains one row per eligible trace.

Deployment depth in metres is estimated from the median of all measured
GeoCSV pressures within the trace interval, including both endpoints,
plus the nearest reading outside each endpoint when available. The
writer uses approximately 1 metre per dbar and leaves the cell blank
when the GeoCSV supplies no pressure readings.

The writer always leaves **Water Depth** (column N) blank. MERMAID
currently has no independent measurement of seafloor depth. Submitters
can fill this column in the workbook when they have a known value.

The frequency range is the approximate band over which the hydrophone
response is flat. Frequency range and duty cycle are blank in the first
pass.

The TOML file supplies shared submission metadata. Replace the example
values with the float's metadata.

```toml
"Name(s) (First, optional middle, last):" = "Alex Rivera <alex@example.org>"
metadata_visibility = "Public"
data_contact = "Alex Rivera <alex@example.org>"
deployment_mode = "Autonomous"
hydrophone_type = "MERMAID"
purpose = "Passive hydroacoustic recording"
acknowledgement = "Please acknowledge the MERMAID project."

# Optional. Omit to leave the cell blank.
# public_data_link = "https://example.org/recordings"
```

The name field appears once above the table. Existing configurations can
use `submitter_name` for the same field.

If any trace in a MiniSEED file exceeds measured GPS coverage or needs
conflicting fixes, the writer quarantines the entire file and warns on
standard error. The sidecar `P0045-iqoe.quarantine.csv` records the reason
and timing for each offending trace. A run that quarantines every file
writes the sidecar and exits with an error. The writer protects existing
workbooks and sidecars from overwrite.
