# TFM2DB Field Notes

Read-only field notes and a compact CSV exporter for Teamfight Manager 2
`.tfm2db` reverse-engineering.

This repository is intended as a small technical reference for modding tool
authors. It is not a replacement for a full unpack/repack pipeline.

## Contents

```text
TFM2DB_FIELD_NOTES_FOR_MODDERS.md  Field layout notes and offset details
tfm2db_field_export.py             Read-only CSV exporter
```

The exporter writes:

```text
players.csv
teams.csv
coaches.csv
```

## Usage

```bash
python tfm2db_field_export.py path/to/database.tfm2db out_csv
```

The script does not edit, repack, or rebuild the database. It only reads the
gzip payload and exports currently decoded fields.

## Main Notes

- Known record kinds:
  - `kind = 5`: athlete/player
  - `kind = 3`: staff/coach
  - `kind = 19`: team
- Athlete/player tail fields should be read from dynamic offsets because the
  language/communication vector can vary in length.
- The exporter decodes visible player stats, role aptitude, communication
  aptitude, dynamic potential fields, fans, team assignment, age, raw weekly
  salary in KRW, and contract date fields.
- The exporter also includes optional coach rows and raw KRW team finance
  columns.

These notes are based on local reverse-engineering and game-editor comparison.
Please treat the heuristic sections as reference material rather than a formal
file-format specification.

## License

MIT. See `LICENSE`.
