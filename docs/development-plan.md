# Development plan

`mermaid-iqoe` is a Python package with a CLI as its initial public interface.
The first command will write IQOE metadata workbooks. Keep trace processing
and workbook generation independent of CLI argument parsing so a future
`from mermaid import iqoe` interface can reuse them.

The IQOE submission describes recordings and helps scientists find the
underlying data. The writer reads MiniSEED files as inputs and produces
a metadata-only workbook.

## Writer inputs and first milestone

- Each invocation handles one MERMAID float and accepts one or more MiniSEED
  waveform files, one MERMAID GeoCSV metadata file for that float, and one
  TOML configuration file with shared metadata.
- Produce one row for every ObsPy `Trace` returned from each MiniSEED file
  that passes the GPS checks. Use `trace.stats.starttime` and
  `trace.stats.endtime` in UTC to estimate the trace's start and end positions.
- The first milestone is to write one formatted data row using the
  [IQOE v6 template](../src/mermaid/iqoe/iqoe-hydrophone-metadata-submission_format-v6.xlsx).

## Proposed writer CLI and I/O

```sh
mermaid-iqoe write \
  --mseed waveforms/*.mseed \
  --geocsv P0045.geocsv \
  --config P0045.toml \
  --output P0045-iqoe.xlsx
```

- `--mseed` is required and accepts one or more MiniSEED paths. The shell
  can expand a glob into those paths. All paths in one run must describe
  the float represented by the GeoCSV.
- `--geocsv`, `--config`, and `--output` are required. The output path
  names the `.xlsx` workbook. The writer uses the bundled IQOE v6 layout.
- Write one row per eligible trace in input-file order and in the order
  ObsPy returns traces within each file. Populate the coordinate columns
  from the endpoint estimates, sampling rate in Hz from
  `trace.stats.sampling_rate`, and shared fields from TOML.
- When files are quarantined, write a CSV beside the workbook by replacing
  `.xlsx` with `.quarantine.csv`. Include one row per offending trace with
  the MiniSEED path, trace ID, start and end times, measured GPS coverage
  bounds, and the reason for quarantine. Write times in UTC. Send one
  warning per excluded MiniSEED file to standard error.
- A run that writes at least one workbook row succeeds even if some files
  are quarantined. If all files are quarantined, write the sidecar, omit
  the workbook, and return a nonzero status. Refuse to replace existing
  output files.

## Shared row metadata

Each field that the writer fills from configuration has the same value in
every data row of that invocation. Examples include the data contact,
hydrophone type, and acknowledgement or paper citation. Read these values
once per run. Leave optional cells blank when their values are omitted.

Use a flat TOML file with one key per shared field. TOML supports comments
and readable text values for hand-edited metadata. Python 3.11 and later
can read it with the standard-library `tomllib` module.

## Start and end dates and positions

Use the public `mermaid-geocsv` reader, `mermaid.geocsv.read`, to load the
metadata once. For this estimate, use measured GPS fixes from `gps` rows
with `measured_time`, `measured_latitude`, and `measured_longitude`.
GeoCSV parsing and schema interpretation stay with `mermaid-geocsv`.

Use `trace.stats.starttime` in UTC for Start Date (H) and
`trace.stats.endtime` in UTC for End of Deployment (I). The latter is the
end of the trace's recording interval. Interpolate at the full UTC
timestamps for Start Lat/Long (D–E) and End Lat/Long (F–G), respectively.

For each endpoint independently, use the measured GPS fix if the timestamp
matches exactly. Otherwise, use the last measured fix before the endpoint
and the first measured fix after it. Estimate latitude and longitude by
linear interpolation in UTC time between those fixes. Across the
antimeridian, interpolate longitude along the shorter angular interval and
wrap it back to the GeoCSV longitude range.

This time-linear estimate is sufficient for IQOE data discovery. The
interpolation belongs in the writer and uses the two measured fixes
directly.

## Quarantine for GPS coverage and conflicts

The GPS coverage interval runs from the first to the last measured GPS
fix in the GeoCSV, inclusive. Quarantine the entire MiniSEED file if any
trace starts before the first fix or ends after the last fix. Also
quarantine the file if an endpoint's exact match or either of its
interpolation fixes has conflicting measured coordinates at the same
timestamp. Include the conflicting timestamp in the sidecar note. Exclude
all traces from the quarantined file, warn once, and continue processing
the other MiniSEED files.

## Planned depth sources

- **Water Depth (N)** comes from the
  [GEBCO bathymetry grid](https://www.gebco.net/data-products/gridded-bathymetry-data).
  GEBCO provides NetCDF grids that Python can open with
  [`xarray.open_dataset`](https://docs.xarray.dev/en/stable/generated/xarray.open_dataset.html)
  and a NetCDF backend. The grid release, lookup location, and sampling
  method are open.
- **Deployment Depth (O)** is estimated from the GeoCSV pressure readings.
  The choice of pressure samples for each trace and the pressure-to-depth
  conversion are open.

## Open decisions

- Confirm output units for both depth columns.
- Decide the sources for frequency range and duty cycle.
