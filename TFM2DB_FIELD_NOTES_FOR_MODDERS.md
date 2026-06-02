# TFM2DB Field Notes and CSV Roundtrip Reference

This document summarizes field-level TFM2DB reverse-engineering notes that may be useful for modding tools. It is focused on read/export logic, dynamic offsets, and fixed-width CSV patching. The companion tools are:

```text
tools/template_roundtrip/tfm2db_to_csv.py
tools/template_roundtrip/csv_to_tfm2db.py
```

The exporter writes:

```text
players.csv
teams.csv
coaches.csv
```

The importer is conservative: it patches supported fixed-width values back into
the matching template database. It does not add/remove records, resize strings,
or rebuild dynamic vectors.

## Wrapper

The `.tfm2db` files tested use:

```text
offset  size  meaning
0       4     ASCII "TFM2"
4       1     package kind byte
5       8     timestamp, little-endian u64, Unix milliseconds
13      8     gzip payload length, little-endian u64
21      4     CRC32 of gzip payload, little-endian u32
25/...  ...   gzip-compressed payload
```

Direct import packages commonly start gzip at offset `25`. AppData saves may use a different gzip offset.

## Record Kinds

Known record kinds used by the exporter:

```text
kind = 5   athlete/player
kind = 3   staff/coach
kind = 19  team
```

Other kind values are not mapped here.

## Team Records

The team records tested fit this shape:

```text
[outer_team_id:u64][kind:u64=19][team_id:u64][name_len:u64][team_name][logo_len:u64][logo_ref]...
```

The `outer_team_id` immediately before `kind=19` matches `team_id` in the records tested.

Do not assume that the byte after `team_name` is always `3`. In default generated databases the next string is often a default logo reference such as `0_0`, whose LPString length is `3`. In custom-logo databases the next string can be `custom:custom_team_logo/N`, whose length is different.

### Team Finance

A plausible team finance block appears inside each team record as three consecutive little-endian `float64` values:

```text
money[0] = base/economy-like value
money[1] = transfer budget
money[2] = salary budget
```

These values appear to be stored as raw KRW amounts. The game converts the raw
KRW value into the selected display currency at render time. Language/locale then
controls formatting, such as `K/M` versus `万/亿`.

```text
finance_base_raw_krw      = money[0]
transfer_budget_raw_krw   = money[1]
salary_budget_raw_krw     = money[2]
```

The exporter scans near the team name tail for a three-f64 block in a plausible money range. This is heuristic, but it has worked on both generated and custom-logo databases tested locally.

## Athlete Records

The athlete/player records tested fit this shape:

```text
[outer_player_id:u64][kind:u64=5][player_id:u64][name_len:u64][name][version_or_flag:u64=1]...
```

In code:

```text
afterName = name_end
```

All indices below are `u64` slots relative to `afterName`:

```text
field_offset = afterName + index * 8
```

### Visible Ability Stats

The first 12 visible ability values are:

```text
idx 1   unit kill / last hit
idx 2   skill avoid
idx 3   skill hit
idx 4   positioning
idx 5   control speed
idx 6   concentration
idx 7   mental
idx 8   judgement
idx 9   order / shotcalling
idx 10  roaming
idx 11  aggressive
idx 12  ego
```

The in-game display order used by the exporter is:

```text
unit kill
skill avoid
skill hit
control speed
positioning
judgement
mental
concentration
order
roaming
aggressive
ego
```

The binary order and the in-game display order are not identical.

### Role Proficiency

Role proficiency values are:

```text
idx 13  top
idx 14  jungle
idx 15  mid
idx 16  bottom
idx 17  support
```

Observed values are 0-100, where the game displays them as stars. For example, `100` is five stars and `70` is three and a half stars.

### Dynamic Language / Communication Vector

The communication-region entries are dynamic, not fixed-width after `idx20`.

```text
idx 20 = language_count

for each language entry j:
  idx 21 + 2*j = language_id
  idx 22 + 2*j = communication_value
```

Observed language ids:

```text
0 = Korea
1 = China
2 = Europe
3 = North America
4 = South America
5 = Japan
```

The order of entries in the file is not necessarily sorted by value. It may follow edit order or an internal ordering. Tools should preserve the vector unless intentionally rewriting it.

After the language vector:

```text
marker_idx           = 21 + 2 * language_count
marker value         = 3
potential_start_idx  = marker_idx + 1
```

This dynamic language vector is the main reason fixed schemas such as:

```text
idx 21..31 = hidden stats
idx 32..36 = contract fields
idx 37     = face
```

can become shifted for players with multiple language entries.

### Potential Values

The 11 editor-visible potential slots start at dynamic `potential_start_idx`:

```text
potential_start_idx + 0   base potential
potential_start_idx + 1   stamina recovery min
potential_start_idx + 2   stamina recovery max
potential_start_idx + 3   stamina cost per set min
potential_start_idx + 4   stamina cost per set max
potential_start_idx + 5   stress sensitivity
potential_start_idx + 6   condition baseline
potential_start_idx + 7   condition amplitude
potential_start_idx + 8   condition period
potential_start_idx + 9   condition phase
potential_start_idx + 10  match result sensitivity
```

### Fans

Fans behave like a 12th editor-visible potential-area value, but are stored separately as a `uint32`.

The dynamic offset used by the exporter:

```text
fans_offset = afterName + 885 + language_count * 16
fans        = uint32(fans_offset)
```

Equivalent form:

```text
fans_offset = afterName + 901 + (language_count - 1) * 16
```

This value can exceed UI/editor limits in the file.

### Visible Team Fields

After the 11 potential slots:

```text
zero_idx           = potential_start_idx + 11
in_team_idx        = zero_idx + 1
team_id_idx        = zero_idx + 2
contract_date_idx  = zero_idx + 3
```

Fields:

```text
in_team = u64(afterName + in_team_idx * 8)
team_id = u64(afterName + team_id_idx * 8)
```

This `team_id` is the visible team relation used by the exporter.

### Contract Dates, Salary, Value Candidate, Age

At `contract_date_idx`, players with contracts store four LPStrings:

```text
[start_date LPString]
[start_time LPString]
[end_date LPString]
[end_time LPString]
```

Immediately after those four LPStrings:

```text
weekly_salary_raw_krw        = f64(offset)
transfer_value_raw_krw_guess = f64(offset + 8)
```

The first f64 appears to be the raw weekly salary in KRW. The editor displays
annual salary by applying the selected currency settings and display format,
roughly:

```text
game_display_salary ~= weekly_salary_raw_krw * 52 / selected_currency_rate
```

The second f64 is exported as a transfer/value-like candidate. Its exact game-facing meaning should be cross-checked before editing.

Age is read at:

```text
age_raw = uint32(salary_offset + 112)
```

Two encodings have been observed across tested files:

```text
if age_raw <= 120:
    age = age_raw
else:
    age = age_raw / 256
```

The exporter keeps both `age_raw` and normalized `age`.

### Face / Profile Fields

Face/profile fields are intentionally not decoded here. The exporter preserves and ignores them.

## Coach Records

The staff/coach records tested fit:

```text
[kind:u64=3][coach_id:u64][name_len:u64][name]
```

After the name:

```text
stats_start = name_end + 8
raw_stat[i] = u64(stats_start + i * 8), i = 0..9
```

Observed in-game display order:

```text
display_order = [0, 1, 5, 2, 3, 4, 6, 7, 8, 9]
display_stat[i] = raw_stat[display_order[i]]
```

Observed display meanings:

```text
display_stat_1   BP
display_stat_2   tactics
display_stat_3   feedback
display_stat_4   negotiation
display_stat_5   player ability judgement
display_stat_6   player potential judgement
display_stat_7   power analysis
display_stat_8   mechanics training
display_stat_9   decision training
display_stat_10  mental training
```

Coach team fields:

```text
in_team = u64(stats_start + 88)
team_id = u64(stats_start + 96)
```

Coach contract fields start immediately after the team fields:

```text
contract_tail = stats_start + 104

[start_date LPString]
[start_time LPString]
[end_date LPString]
[end_time LPString]

weekly_salary_raw_krw        = f64(offset_after_four_strings)
transfer_value_raw_krw_guess = f64(offset_after_four_strings + 8)
```

Coach age and role use the same packed-u32 style seen in some athlete age
fields:

```text
age_raw        = u32(salary_offset + 112)
age            = age_raw / 256

coach_role_raw = u32(salary_offset + 128)
coach_role_id  = coach_role_raw / 256
```

Observed role ids:

```text
0 = head coach
1 = coach
2 = scout
3 = analyst
```

## Exported CSV Files

### players.csv

Includes:

```text
player id/name
visible team id/name
age and age_raw
raw weekly salary in KRW
contract dates
12 ability values in game display order
5 role proficiency values
communication-region values
dynamic language vector JSON
11 potential values
fans
field offsets useful for debugging
```

### teams.csv

Includes:

```text
team id/name
logo reference
team offsets
finance triple, if found
raw KRW finance, transfer budget, and salary budget values
```

### coaches.csv

Includes:

```text
coach id/name
visible team id/name
age, role, raw weekly salary in KRW, and contract dates
10 named display-order coach values
10 display-order coach values
10 raw-order coach values
coach offsets
```

## Tool Usage

```powershell
cd tools/template_roundtrip
python tfm2db_to_csv.py input.tfm2db original_csv
python csv_to_tfm2db.py input.tfm2db original_csv edited_csv output.tfm2db --dry-run
python csv_to_tfm2db.py input.tfm2db original_csv edited_csv output.tfm2db
```

If the export `output_dir` is omitted, the exporter writes to:

```text
exports/<input-stem>-field-export
```

Example:

```powershell
python tfm2db_to_csv.py tfm2_teams_and_rosters.tfm2db exports/field-export
```

## Notes For Porting To Go Tools

The highest-impact changes to port are:

```text
1. Parse the dynamic language vector instead of treating idx21..31 as a fixed hidden-stat window.
2. Read potential fields from dynamic potential_start_idx.
3. Add fans as a separate dynamic uint32 field.
4. Read visible team fields from dynamic offsets.
5. Export contract date strings and raw weekly_salary f64.
6. Normalize age from either raw age or age*256 encoding.
7. Expose coach roles, coach age, coach salary, and named coach stats.
8. Expose team finance columns.
9. Use exported offsets for a conservative fixed-width CSV patcher.
```

For editing/repacking, string and vector length changes remain riskier than fixed-width numeric edits. The included importer intentionally limits itself to fields whose offsets can be exported and patched without resizing the payload.
