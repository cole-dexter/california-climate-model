# Freeze observations for a historical comparison

For two forecasts of the same case, the edition of each input matters. A provider may update the content of an observation after issue time without changing the time it describes. The offline helper below selects the newest eligible version from a supplied history. It makes no network requests, and it changes no forecast defaults.

## Files

Prepare two UTF-8 CSV files with exactly these headers. This synthetic example uses placeholder digests. In a real replay use the lowercase SHA-256 of the exact bytes used by the model, calculated when loading those bytes. Hash the same representation in both runs.

**versions.csv**

```csv
stream,key,observed,available,expires,sha256
example,1,2025-05-01T10:00Z,2025-05-01T10:10Z,2025-05-01T12:30Z,aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
example,2,2025-05-01T10:00Z,2025-05-01T12:30Z,,bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
```

**issues.csv**

```csv
stream,issue
example,2025-05-01T10:05Z
example,2025-05-01T12:00Z
example,2025-05-01T13:00Z
```

- A stream identifies one case and observation source, such as one station and a specific measurement. Start with a letter or digit and use letters, digits, dots, slashes, colons, underscores or hyphens. Use a different stream for each independent series.
- Each key is a nonnegative integer unique within that stream. Supply ISO 8601 timestamps with UTC offsets. Use an empty expiry only for an open interval. Do not invent publication dates or substitute acquisition times when availability is unknown.
- Specify which system the availability clock describes and keep evidence for those timestamps. A published object cannot establish its receipt on a particular computer. These checks cover observations. Forecast products with valid times after publication need separate checks of issuance and validity.

## Freeze the schedule

Run from the project root with the model dependencies installed.

```sh
python -m scripts.pin_observations versions.csv issues.csv --max-age-seconds 86400 --output pinned.csv
```

The tool requires observation time at or before availability, availability by issue and expiry strictly after issue. It applies the maximum age to observation time. Use `--processing-seconds` to reserve time after availability. Order eligible versions by observation time, availability and integer key, taking the latest. The manifest includes the requested age and processing limits. The example gives a blank selection, key 1 and then key 2. Missing streams also produce a blank key and digest. A future expiry date never appears in the manifest.

Give both forecast jobs the same frozen inputs and retain the version history separately. The tool refuses to overwrite an existing output.

## Check actual usage

Each job should log what it actually loaded, with the exact header `stream,issue,key,sha256` and one row for every scheduled request. Retain both empty fields for a missing observation.

```sh
python -m scripts.pin_observations versions.csv issues.csv --max-age-seconds 86400 --check run-a.csv
python -m scripts.pin_observations versions.csv issues.csv --max-age-seconds 86400 --check run-b.csv
```

Supply the same history, issue list and allowances. A mismatch in a key or digest, a duplicate request, an omitted issue or an unexpected issue fails the check. Deliberate use of an older edition will also fail under this newest-version contract. The tool compares recorded identifiers and digests. It cannot establish that a supplied history is complete, a timestamp is correct, a job logged inputs honestly or a model is accurate.

## Record wood moisture as it arrives

The [Iowa Environmental Mesonet HADS archive](https://mesonet.agron.iastate.edu/cgi-bin/request/hads.py?help) reports observation time. A new download of an older reading cannot establish its historical delivery time. For a prospective log, use a synchronized UTC clock and record when the full response arrives locally. This command makes one request for up to 20 DCP station identifiers over the last 1–24 hours. Check the [California DCP catalog](https://mesonet.agron.iastate.edu/geojson/network/CA_DCP.geojson) for names and locations. Availability varies by station.

```sh
python -m scripts.archive_wood_moisture capture ATNC1 ALLC1 --hours 6 --output receipt-001.json
python -m scripts.archive_wood_moisture history receipt-*.json --output wood
```

Retain the original receipts, including any empty reports. Use a new filename per capture and a new output directory for each rebuild. Respect IEM's request limits and use serial requests. The second command is offline. It verifies checksums of the response and receipt metadata, then writes a version ledger and one JSON file per distinct measurement payload. Checksums detect accidental edits. They cannot authenticate the clock, prove a human opened the report or recover messages between downloads.

The [wood fuel moisture channel](https://mesonet.agron.iastate.edu/DCP/map.php) is MMIRGZZ. Treat the sensor reading as separate context. The field alone does not establish a time-lag class, represent a live plant sample or determine the moisture of a fire perimeter. The capture tool leaves simulations unchanged.

- The stream for Acton is `ATNC1.MMIRGZZ`. In an issue schedule use this name with an ISO 8601 issue time. Run the same pin and audit commands above with `wood/versions.csv` and your chosen age and processing allowances. A reading is ineligible before its first local receipt.
- The history builder accepts values above 0 through 100 percent as a conservative screen. It keeps the first receipt of an unchanged value at each observation time. A different value ends the old edition when the change arrives. An explicit invalid value ends the edition with no replacement. A blank field or absence from a later request says nothing about retraction. Conflicting values in the same response fail the import.
- Read the exact `wood/<sha256>.json` named by the manifest. Check its SHA-256 before use. Each file holds a stream, UTC observation time and `wood_moisture_pct`. The original response has its own digest. If the manifest is blank, preserve the missing measurement.
