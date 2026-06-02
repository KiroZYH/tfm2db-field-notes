# Changelog

## 2026-06-02

- Added `tools/template_roundtrip/tfm2db_to_csv.py`.
- Added `tools/template_roundtrip/csv_to_tfm2db.py` for template-based CSV
  patching back into `.tfm2db` files.
- Added documentation for the template roundtrip workflow and current
  fixed-width editing limits.
- Improved coach decoding:
  - named the 10 visible coach stat fields;
  - decoded coach role id and role name;
  - decoded coach age;
  - decoded coach contract dates;
  - decoded raw weekly coach salary in KRW.
- Clarified that player salaries and team finance values are exported as raw
  KRW-like game values rather than locale-specific display conversions.
- Added acknowledgements for the public `tfm2-real-teams-and-rosters` tooling,
  including its help as a reference for wrapper/gzip, CSV, repack, validation,
  and the athlete tail area later revalidated with controlled editor edits.
