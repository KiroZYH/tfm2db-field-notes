# Template Roundtrip Tools

These two scripts provide a conservative CSV roundtrip workflow for Teamfight
Manager 2 `.tfm2db` files.

```text
tfm2db_to_csv.py    Export decoded fields to CSV.
csv_to_tfm2db.py    Patch edited CSV values back into the matching template DB.
```

The workflow is based on a template database. Export CSV from a specific
`.tfm2db`, edit a copy of those CSV files, then import the differences back into
that same original `.tfm2db`.

## Export

```powershell
python tfm2db_to_csv.py E:\path\to\template.tfm2db E:\path\to\original_csv
```

This writes:

```text
players.csv
teams.csv
coaches.csv
```

## Edit

Copy `original_csv` to a new directory, then edit the copy with Excel,
LibreOffice, Python, scripts, or any CSV-capable tool.

Keep structural fields based on the template. The importer has not tested:

```text
record count changes
player/coach/team name changes
name length changes
logo string changes
adding/removing language entries
adding/removing players, coaches, or teams
```

Supported fixed-width edits include:

```text
players.csv:
  ability_* values
  role_* values
  existing language_* values
  potential_* values
  fans
  in_team / team_id
  age
  weekly_salary_raw_krw
  transfer_value_raw_krw_guess
  same-length contract date/time strings

coaches.csv:
  coach_* named stat values
  in_team / team_id
  coach_role_id
  age
  weekly_salary_raw_krw
  transfer_value_raw_krw_guess
  same-length contract date/time strings

teams.csv:
  finance_base_raw_krw
  transfer_budget_raw_krw
  salary_budget_raw_krw
```

## Dry Run

```powershell
python csv_to_tfm2db.py `
  E:\path\to\template.tfm2db `
  E:\path\to\original_csv `
  E:\path\to\edited_csv `
  E:\path\to\patched.tfm2db `
  --dry-run
```

Dry-run validates ranges and prints changes without writing a file.

## Import

```powershell
python csv_to_tfm2db.py `
  E:\path\to\template.tfm2db `
  E:\path\to\original_csv `
  E:\path\to\edited_csv `
  E:\path\to\patched.tfm2db
```

The output file may have a different compressed size because it is gzip
compressed again. For the supported fixed-width edits, the decompressed payload
length should stay the same.

## Verify

Re-export the patched file and compare the edited rows:

```powershell
python tfm2db_to_csv.py E:\path\to\patched.tfm2db E:\path\to\reexport_check
```
