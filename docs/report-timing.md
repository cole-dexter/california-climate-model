# Wildfire area at CAL FIRE update times

The standard [benchmark](benchmark.md) compares modeled spread with the acreage stored for each incident. This separate retrospective study asks how closely the same solver tracks the published CAL FIRE sizes **at the actual elapsed time of each update**. The original archive and benchmark scores remain unchanged.

For example, the [Park Fire](https://www.fire.ca.gov/incidents/2024/7/24/park-fire) started at 2:52 pm Pacific on July 24, 2024 according to CAL FIRE. Its [1:18 pm update](https://www.fire.ca.gov/incidents/2024/7/24/park-fire/updates/eaf52f33-d412-48bb-b3cb-78b243aa40f0) the next day listed 45,550 acres. The station replay reached 15,289 acres and the HRRR replay reached 14,906 acres at 22 hours 26 minutes. The stored 125,000-acre target at 24 hours never enters this score. The [4:14 pm update](https://www.fire.ca.gov/incidents/2024/7/24/park-fire/updates/b87f8b79-373e-42f1-be9d-904966096c19) still listed 45,550 acres.

## Results

Each row uses the same incident, update and size for both weather inputs. A smaller median factor error is better. A factor of two means twice or half the reported size.

| Paired selection | Reports | Incidents | Station median factor | HRRR median factor | Station within 2× | HRRR within 2× |
|---|---:|---:|---:|---:|---:|---:|
| All scored updates | 23 | 6 | 2.18× | 2.29× | 43.5% | 43.5% |
| Original bracketing reports only | 10 | 5 | 2.27× | 2.29× | 30% | 40% |
| First occurrence of each size per incident | 16 | 6 | 2.06× | 1.89× | 50% | 50% |
| Last paired update per incident | 6 | 6 | 2.15× | 1.89× | 50% | 50% |

The ordering changes with the selection. Seven scored updates repeat a previously listed size. Errors from updates of the same incident are correlated. The latest-update comparison gives each fire one vote but covers different growth durations. The sample is too small and selective to rank weather sources reliably or establish operational accuracy.

Across all paired updates, station and HRRR mean absolute errors are 5,369.9 and 5,374.5 acres respectively. Their geometric mean predicted-to-reported ratios are 0.7965 and 0.8702. Large incidents dominate absolute error. Factor error uses the larger of the ratio and its reciprocal. Scores inherit the benchmark's one-acre minimum prediction, which affects none of these pairs.

## Inputs and limits

- All 14 reports from the [timing audit](../data/benchmark_timing.csv) remain visible. Line and Bridge started on different dates from their benchmark records, so all four of their reports carry explicit exclusions.
- The [supplement](../data/report_timing.json) adds 13 unique CAL FIRE updates for Airport, Corral, Eaton, McKinney, Palisades and Park. The builder takes the last indexed update by 3, 6, 12, 18 and 24 elapsed hours within each nominal run, dropping duplicate URLs. It checks the listed start, update title timestamp and Size field on CAL FIRE pages. The five other documented starts had no matching indexed HTML updates in this snapshot. They may have evidence in other formats.
- The clock starts at CAL FIRE’s Date Started, which can differ from ignition. Reports can lag field mapping. The delay is unknown. A positive `horizon_offset_hours` means publication after the nominal benchmark end. `hours_since_same_size_report` measures time since the first retained update with that size, if any. Neither quantity estimates mapping delay.
- [Archived weather](historical-weather.md) is extended where needed through the first clock hour covering the later bracketing update. Each station replay begins with the latest preceding routine METAR and uses a reading only after its observation time, for at most one hour. Temperature, humidity, wind and preceding-hour precipitation are held constant between readings. The benchmark’s station selection and quality checks use historical availability. Station distance, maintenance flags and elevation mismatches warrant caution.
- HRRR uses the original cycle and grid cell. Each hourly forecast represents the preceding clock interval, including partial first and last hours. Each NOAA file’s recorded publication time must be at or before the documented start. A later valid time is acceptable because the forecast had already been issued. Missing coverage or publication evidence excludes the corresponding source. Neither source uses synthetic weather.
- The replay clips the existing one-hour Rothermel head, flank and backing distances to the duration of each weather interval. It splits at elapsed hour boundaries to apply the benchmark drag schedule with the original run length fixed for all updates, continuing that schedule past the nominal end when needed. The same ellipse and burnable fraction yield acreage. Fuel, slope, dry days and barrier assumptions still use retrospective benchmark inputs. No update is used to fit the solver.

## Reproduction

Use `GET /api/v1/validation/report-timing` for the full study. To see the offline scores from the repository root, run the following command.

```shell
python -c 'from src.fire_risk.report_timing import report_timing_study as study
print(study()["metrics"])'
```

Each report links to the incident, update and available weather sources. Times include UTC offsets. Run `python -m pytest tests/test_report_timing.py` for coverage and solver checks.

To refresh the supplement, install the dependencies for [archiving weather](historical-weather.md) and run `python scripts/archive_report_timing.py`. It contacts CAL FIRE, Iowa Environmental Mesonet, NOAA and HRRR-Zarr. The report hashes identify the fetched HTML encoded as UTF-8. Page formatting and dynamic markup can change independently of the values. Review the data diff before replacing a reference result.
