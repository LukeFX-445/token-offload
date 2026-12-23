# End state: csv-stats-cli

Acceptance criteria and verification commands for each build-plan step.
Run every verification command with cwd set to `project-files/project-output/`.

## Step: S1
- **Acceptance criteria:**
  - `csv_stats/__init__.py` and `csv_stats/loader.py` exist
  - `load_csv` reads a header row and returns dictionaries of raw string cells
  - The package imports with no third-party dependencies
- **Verification:**
```bash
python3 -c "from pathlib import Path; from csv_stats.loader import load_csv; p=Path('_s1_fixture.csv'); p.write_text('name,score\nAda,10\n', encoding='utf-8'); headers, rows = load_csv(str(p)); p.unlink(); assert headers == ['name', 'score']; assert rows == [{'name': 'Ada', 'score': '10'}]"
```

## Step: S2
- **Acceptance criteria:**
  - `column_stats` reports mean, median, sample standard deviation, population standard deviation, minimum, maximum, and inclusive quartiles
  - Empty and non-numeric cells are skipped and counted, never treated as zero
  - With no remaining numeric values, incalculable statistics are `None`
  - This step is numerically sensitive and must be reviewed; a passing command does not auto-accept it
- **Verification:**
```bash
python3 -c "import math, statistics; from csv_stats.stats import column_stats; s=column_stats(['10','20','','30','not-a-number']); assert s['n']==3; assert s['skipped']==2; assert s['mean']==20.0; assert s['median']==20.0; assert s['minimum']==10.0; assert s['maximum']==30.0; assert s['stdev_sample']==statistics.stdev([10.0,20.0,30.0]); assert math.isclose(s['stdev_population'], statistics.pstdev([10.0,20.0,30.0])); assert s['q1']==15.0 and s['q2']==20.0 and s['q3']==25.0; empty=column_stats(['', 'n/a']); assert empty['n']==0 and empty['mean'] is None and empty['stdev_sample'] is None"
```

## Step: S3
- **Acceptance criteria:**
  - `csv_stats/cli.py` exposes an argparse CLI with a CSV path and `--column`
  - `--help` exits successfully
  - `main` is callable
- **Verification:**
```bash
python3 -c "import csv_stats.cli as cli; import subprocess, sys; assert callable(getattr(cli, 'main', None)); r=subprocess.run([sys.executable, '-m', 'csv_stats.cli', '--help'], capture_output=True, text=True); assert r.returncode==0; assert '--column' in (r.stdout + r.stderr)"
```

## Step: S4
- **Acceptance criteria:**
  - `tests/test_csv_stats.py` uses stdlib `unittest`
  - Tests cover loading, summary statistics, and skipped missing or non-numeric cells
  - The suite passes with `python3 -m unittest`
- **Verification:** `python3 -m unittest tests.test_csv_stats`

## Step: S5
- **Acceptance criteria:**
  - `sample_data.csv` has header `name,score,notes` and the five specified data rows
  - `USAGE.md` explains how to run the CLI on `sample_data.csv` with `--column score`
  - The usage guide states that empty or non-numeric cells are skipped
- **Verification:**
```bash
python3 -c "from pathlib import Path; csv_text=Path('sample_data.csv').read_text(encoding='utf-8').strip().splitlines(); assert csv_text[0]=='name,score,notes'; assert csv_text[1:]==['Ada,10,ok','Grace,20,','Alan,,missing','Edsger,30,ok','Barbara,not-a-number,bad']; usage=Path('USAGE.md').read_text(encoding='utf-8'); assert 'sample_data.csv' in usage and '--column' in usage and 'score' in usage"
```

## Step: S6
- **Acceptance criteria:**
  - `verify_cli.py` runs the CLI against `sample_data.csv`
  - The smoke script exits 0 only when the CLI succeeds and reports the expected `score` counts and mean
- **Verification:** `python3 verify_cli.py`
