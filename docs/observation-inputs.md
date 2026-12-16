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
