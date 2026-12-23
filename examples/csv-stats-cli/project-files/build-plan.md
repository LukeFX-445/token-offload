# Build plan: csv-stats-cli

Hand-written six-step plan for a tiny zero-dependency Python CSV stats CLI named `csv_stats`.
The executor writes every target file under `project-files/project-output/`.

## Step: S1
- **ID:** S1
- **Goal:** Package scaffold and CSV loader
- **Target file(s):** csv_stats/__init__.py, csv_stats/loader.py
- **Spec:** Create a zero-dependency Python package named `csv_stats`.
  `csv_stats/__init__.py` may be empty or export a short package docstring. Do not import third-party libraries anywhere in this package.
  `csv_stats/loader.py` must provide `load_csv(path)` that opens a UTF-8 CSV file with the standard library `csv` module, treats the first row as headers, and returns a pair `(headers, rows)` where `headers` is a list of column names and `rows` is a list of dictionaries mapping each header to the raw string cell value.
  Preserve header order. Raise a clear exception if the file is missing, unreadable, or has no header row.
  Do not compute statistics in this step.
- **Dependencies:** none
- **Tier:** daily

## Step: S2
- **ID:** S2
- **Goal:** Numerically sensitive summary statistics
- **Target file(s):** csv_stats/stats.py
- **Spec:** Implement summary statistics in `csv_stats/stats.py` using only the Python standard library.
  Provide `parse_numeric_values(raw_values)` that accepts an iterable of cell strings and returns `(numbers, skipped)`:
  strip each cell; skip empty strings and values that are not valid finite floats; count every skipped cell in `skipped`; keep successfully parsed floats in `numbers` in input order.
  Provide `column_stats(raw_values)` that returns a dictionary with these keys:
  `n` (count of numeric values), `skipped`, `mean`, `median`, `stdev_sample`, `stdev_population`, `minimum`, `maximum`, `q1`, `q2`, `q3`.
  Compute mean, median, minimum, and maximum from the numeric values.
  Compute sample standard deviation with `statistics.stdev` (n-1 denominator). If fewer than 2 numeric values remain, set `stdev_sample` to `None`.
  Compute population standard deviation with `statistics.pstdev`. If no numeric values remain, set `stdev_population` to `None`.
  Compute quartiles with `statistics.quantiles(numbers, n=4, method="inclusive")`, mapping the three returned values to `q1`, `q2`, and `q3`. If fewer than 2 numeric values remain, set `q1`, `q2`, and `q3` to `None`.
  If no numeric values remain, set `mean`, `median`, `minimum`, and `maximum` to `None`.
  Do not coerce missing or non-numeric cells to zero. Do not round values inside the library functions.
- **Dependencies:** S1
- **Tier:** heavy
- **REVIEW:** true

## Step: S3
- **ID:** S3
- **Goal:** CLI entry point with argparse
- **Target file(s):** csv_stats/cli.py
- **Spec:** Add `csv_stats/cli.py` as a command-line entry point using `argparse` and the standard library only.
  Accept a required positional CSV path and an optional `--column` flag naming the column to summarise.
  If `--column` is omitted and the file has exactly one column, use that column. If `--column` is omitted and the file has more than one column, print an error to stderr and exit with status 1.
  If `--column` names a missing column, print an error to stderr and exit with status 1.
  Load the file with `csv_stats.loader.load_csv`, collect that column's cell strings from every data row, compute `csv_stats.stats.column_stats`, and print one `key: value` line per statistics key in this order: `n`, `skipped`, `mean`, `median`, `stdev_sample`, `stdev_population`, `minimum`, `maximum`, `q1`, `q2`, `q3`.
  Provide `main(argv=None)` and an `if __name__ == "__main__"` guard. The CLI must be runnable as `python3 -m csv_stats.cli --help`.
  `--help` must exit with status 0.
- **Dependencies:** S1, S2
- **Tier:** daily

## Step: S4
- **ID:** S4
- **Goal:** Unit test suite using stdlib unittest
- **Target file(s):** tests/test_csv_stats.py
- **Spec:** Write `tests/test_csv_stats.py` using only `unittest` and the rest of the Python standard library. Do not use pytest, pandas, or network calls.
  Cover loader behaviour for a small CSV with headers.
  Cover `column_stats` for a clean numeric column, including mean, median, sample standard deviation, population standard deviation, minimum, maximum, and inclusive quartiles.
  Cover missing cells (empty strings) and non-numeric cells: they must be skipped, counted in `skipped`, and must not be treated as zero.
  Cover the empty-numeric case where every statistic that cannot be computed is `None`.
  Tests must be runnable with `python3 -m unittest tests.test_csv_stats` from the project output directory.
- **Dependencies:** S1, S2, S3
- **Tier:** daily

## Step: S5
- **ID:** S5
- **Goal:** Sample CSV fixture and short usage guide
- **Target file(s):** sample_data.csv, USAGE.md
- **Spec:** Write `sample_data.csv` as a UTF-8 CSV with header `name,score,notes` and these data rows:
  `Ada,10,ok`
  `Grace,20,`
  `Alan,,missing`
  `Edsger,30,ok`
  `Barbara,not-a-number,bad`
  The `score` column therefore contains three numeric values (10, 20, 30), one empty cell, and one non-numeric cell.
  Write `USAGE.md` as a short usage guide for the CLI. Explain how to run `python3 -m csv_stats.cli sample_data.csv --column score`, describe `--column` and `--help`, and note that empty or non-numeric cells are skipped rather than treated as zero.
  Keep the guide concise and use UK English. Do not add third-party install instructions.
- **Dependencies:** S3
- **Tier:** prose

## Step: S6
- **ID:** S6
- **Goal:** End-to-end smoke script running the CLI on sample_data.csv
- **Target file(s):** verify_cli.py
- **Spec:** Write `verify_cli.py` as a zero-dependency smoke script.
  It must run the CLI as a module, i.e. `python3 -m csv_stats.cli sample_data.csv --column score`, as a subprocess with the current working directory. The subprocess should invoke `[sys.executable, '-m', 'csv_stats.cli', 'sample_data.csv', '--column', 'score']`. Capture stdout and the exit status, and fail if the CLI does not exit 0.
  Assert that stdout reports `n: 3`, `skipped: 2`, and that the printed mean is 20 (accept `20` or `20.0`).
  Print a short success line when the smoke check passes. Exit non-zero on any failure.
- **Dependencies:** S3, S4, S5
- **Tier:** daily
