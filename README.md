# TFM2DB Field Notes

Field notes and small CSV roundtrip tools for Teamfight Manager 2 `.tfm2db`
reverse-engineering.

This repository is intended as a small technical reference for modding tool
authors. The tools are template-based patchers, not a full database generator.

## Contents

```text
TFM2DB_FIELD_NOTES_FOR_MODDERS.md  Field layout notes and offset details
tools/template_roundtrip/           Template-based CSV export/import tools
```

The roundtrip tools are:

```text
tools/template_roundtrip/tfm2db_to_csv.py
tools/template_roundtrip/csv_to_tfm2db.py
```

`tfm2db_to_csv.py` writes:

```text
players.csv
teams.csv
coaches.csv
```

## Usage

```bash
cd tools/template_roundtrip

python tfm2db_to_csv.py path/to/template_database.tfm2db original_csv
python csv_to_tfm2db.py path/to/template_database.tfm2db original_csv edited_csv output.tfm2db --dry-run
python csv_to_tfm2db.py path/to/template_database.tfm2db original_csv edited_csv output.tfm2db
```

`csv_to_tfm2db.py` compares `original_csv` with `edited_csv`, patches supported
fixed-width fields back into the original template database, then updates the
TFM2 wrapper gzip length and CRC32.

The edited CSV should be based on the matching template database and template
CSV export. Do not change untested structural fields such as record counts,
names, name lengths, logo strings, or language-vector length. Those may require
offset rebuilding and are intentionally outside this first importer.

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
- The exporter also includes coach rows with role, age, raw weekly salary in
  KRW, contract dates, named coach stats, and raw KRW team finance columns.
- The importer can patch supported player, coach, and team fields from edited
  CSV files back into the matching template `.tfm2db`.

These notes are based on local reverse-engineering and game-editor comparison.
Please treat the heuristic sections as reference material rather than a formal
file-format specification.

## Acknowledgements

Thanks to [eminyilmazz/tfm2-real-teams-and-rosters](https://github.com/eminyilmazz/tfm2-real-teams-and-rosters)
for publishing their TFM2DB modding tools. Their Go `unpack`, `repack`, and
`validate` workflow was a useful reference point for wrapper/gzip handling,
CSV-based roster editing, header length/CRC updates, LPString scanning, custom
logo validation, and general tool structure.

Their athlete parsing code also helped point this project toward the player
tail area that contains role aptitude, language/communication values, contract
dates, salary-like values, and age. The field layout in this repository was then
rechecked against controlled game-editor edits, which led to the dynamic-offset
model used here for language vectors, potential values, fans, raw weekly salary
values, and related fields.

## License

MIT. See `LICENSE`.
