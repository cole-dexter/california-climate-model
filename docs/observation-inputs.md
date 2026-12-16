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

For the local archives below, add `--verify-files DIRECTORY` to either command. It checks the bytes, stream, observation time and receipt-derived key of every selected JSON file before writing or auditing a manifest. It intentionally skips unselected files. This option is specific to the local measurement format. An external CSV with different edition IDs can still be pinned and audited without it.

## Record wood moisture as it arrives

The [Iowa Environmental Mesonet HADS archive](https://mesonet.agron.iastate.edu/cgi-bin/request/hads.py?help) reports observation time. A new download of an older reading cannot establish its historical delivery time. For a prospective log, use a synchronized UTC clock and record when the full response arrives locally. This command makes one request for up to 20 DCP station identifiers over the last 1–24 hours. Check the [California DCP catalog](https://mesonet.agron.iastate.edu/geojson/network/CA_DCP.geojson) for names and locations. Availability varies by station.

```sh
python -m scripts.archive_wood_moisture capture ATNC1 ALLC1 --hours 6 --output receipt-001.json
python -m scripts.archive_wood_moisture history receipt-*.json --output wood
```

Retain the original receipts, including any empty reports. Use a new filename per capture and a new output directory for each rebuild. Respect IEM's request limits and use serial requests. The second command is offline. It verifies checksums of the response and receipt metadata, then writes a version ledger and one JSON file per distinct measurement payload. Checksums detect accidental edits. They cannot authenticate the clock, prove a human opened the report or recover messages between downloads.

The [wood fuel moisture channel](https://mesonet.agron.iastate.edu/DCP/map.php) is MMIRGZZ. Treat the sensor reading as separate context. The field alone does not establish a time-lag class, represent a live plant sample or determine the moisture of a fire perimeter. The capture tool leaves simulations unchanged.

- The stream for Acton is `ATNC1.MMIRGZZ`. In an issue schedule use this name with an ISO 8601 issue time. Run the same pin and audit commands above with `wood/versions.csv`, `--verify-files wood` and your chosen age and processing allowances. A reading is ineligible before its first local receipt.
- The history builder accepts values above 0 through 100 percent as a conservative screen. It keeps the first receipt of an unchanged value at each observation time. A different value ends the old edition when the change arrives. An explicit invalid value ends the edition with no replacement. A blank field or absence from a later request says nothing about retraction. Conflicting values in the same response fail the import.
- Read the exact `wood/<sha256>.json` named by the manifest. Check its SHA-256 before use. Each file holds a stream, UTC observation time and `wood_moisture_pct`. The original response has its own digest. If the manifest is blank, preserve the missing measurement.

## Record a public perimeter as it arrives

[WFIGS Daily Perimeters](https://www.arcgis.com/home/item.html?id=7fa2437e625d49f7af1017c8617b68c1) records geometry changes and may update attributes on an existing feature. The publisher describes this as an automated progression that can include mistakes. A perimeter's map time, its source edit time and the moment this computer received it can differ. The following optional commands preserve all three. They make no changes to the live fire model or warning thresholds.

Set `IRWIN_ID` to one public incident UUID. Run the commands from the project root. Use a synchronized UTC clock, local storage outside the checkout and a new filename for each manual capture. The example assumes a new, private output directory.

```sh
mkdir ../perimeter-log
python -m scripts.archive_perimeters capture "$IRWIN_ID" --output ../perimeter-log/map-001.json
python -m scripts.archive_perimeters history ../perimeter-log/map-*.json --output ../perimeter-log/history
```

The first command makes a single request for approved, public, visible, undeleted NIFS daily wildfire perimeters for this incident. It records the query, request start, full-response receipt time, GeoJSON and SHA-256 digests. It requests longitude and latitude without geometry simplification. It rejects responses above 16 MiB, more than 500 features, reported truncation, inconsistent incident or access fields and malformed polygon rings. The structural checks cannot establish topological accuracy or completeness of the remote archive.

The second command works offline. Keep the receipts, including empty results. On a later rebuild supply all receipts and choose a new output directory.

1. Each response is evaluated independently. A map needs both timestamps, its nominal year must match the NIFS source year, and its edit must fall between nominal map time and local receipt. Midnight UTC stamps are excluded as a precaution against missing time-of-day information. This can remove genuine observations.
2. Select the latest qualifying map, breaking ties by latest source edit and then highest WFIGS object ID. The selected version first becomes eligible at full local receipt. An unchanged response preserves the earlier receipt time. A changed input closes the old interval at the new receipt, even when the timestamps on the feature are unchanged.
3. A complete response with no eligible feature clears the local selection. A failed request creates no receipt. In the absence of another successful response, the last local selection persists subject to the age limit. This rule describes this client's inputs. It cannot establish the time of withdrawal by the provider or a person's access.
4. Use the stream printed by the capture command (`WFIGS.` followed by the uppercase UUID without braces) in the issue schedule. Select the maximum acceptable age for the application. The example below allows two days from map time and one minute of processing after receipt. Missing or stale maps produce blank selections.

```sh
python -m scripts.pin_observations ../perimeter-log/history/versions.csv issues.csv --max-age-seconds 172800 --processing-seconds 60 --verify-files ../perimeter-log/history --output ../perimeter-log/pinned.csv
```

Each nonblank digest identifies one `history/<sha256>.json` file containing the selected GeoJSON Feature. Verify the hash of the stored bytes before reading the geometry. Keep reprojection, repair and any rasterization parameters with the forecast run. The receipt and feature files have distinct hashes. Preserve a record of failed requests and offline periods separately. A later download cannot be used to backdate a receipt.
