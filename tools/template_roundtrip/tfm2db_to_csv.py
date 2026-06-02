#!/usr/bin/env python3
"""Export reverse-engineered TFM2DB fields to CSV.

This script is a read-only companion for Teamfight Manager 2 `.tfm2db`
reverse-engineering. It does not rebuild Rust bincode; it anchors on known
record kind values and exports currently decoded player, team, and coach
fields.

Known record kinds used here:
  kind = 5   athlete/player
  kind = 3   staff/coach
  kind = 19  team

The important athlete detail is that language/communication entries are a
dynamic vector, so all later fields must be read from dynamic offsets instead
of fixed indices.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import math
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any


PLAYER_KIND = 5
COACH_KIND = 3
TEAM_KIND = 19
HEADER_SIZE = 24
MAX_NAME_LEN = 96
SLOT_SIZE = 8


ABILITY_BINARY_FIELDS = [
    "unit_kill",
    "skill_avoid",
    "skill_hit",
    "positioning",
    "control_speed",
    "concentration",
    "mental",
    "judgement",
    "order",
    "roaming",
    "aggressive",
    "ego",
]

ABILITY_DISPLAY_ORDER = [
    ("ability_unit_kill", "unit_kill"),
    ("ability_skill_avoid", "skill_avoid"),
    ("ability_skill_hit", "skill_hit"),
    ("ability_control_speed", "control_speed"),
    ("ability_positioning", "positioning"),
    ("ability_judgement", "judgement"),
    ("ability_mental", "mental"),
    ("ability_concentration", "concentration"),
    ("ability_order", "order"),
    ("ability_roaming", "roaming"),
    ("ability_aggressive", "aggressive"),
    ("ability_ego", "ego"),
]

LANE_FIELDS = [
    ("role_top", 13),
    ("role_jungle", 14),
    ("role_mid", 15),
    ("role_bottom", 16),
    ("role_support", 17),
]

REGION_NAMES = {
    0: "korea",
    1: "china",
    2: "europe",
    3: "north_america",
    4: "south_america",
    5: "japan",
}

POTENTIAL_FIELDS = [
    "potential_base",
    "potential_stamina_recovery_min",
    "potential_stamina_recovery_max",
    "potential_stamina_cost_per_set_min",
    "potential_stamina_cost_per_set_max",
    "potential_stress_sensitivity",
    "potential_condition_baseline",
    "potential_condition_amplitude",
    "potential_condition_period",
    "potential_condition_phase",
    "potential_match_result_sensitivity",
]

COACH_DISPLAY_ORDER = [0, 1, 5, 2, 3, 4, 6, 7, 8, 9]

COACH_DISPLAY_FIELDS = [
    "coach_bp",
    "coach_tactics",
    "coach_feedback",
    "coach_negotiation",
    "coach_player_ability_judgement",
    "coach_player_potential_judgement",
    "coach_power_analysis",
    "coach_mechanics_training",
    "coach_decision_training",
    "coach_mental_training",
]

COACH_ROLE_NAMES = {
    0: "head_coach",
    1: "coach",
    2: "scout",
    3: "analyst",
}


@dataclass(frozen=True)
class TeamRecord:
    team_id: int
    name: str
    offset: int
    name_end: int
    next_offset: int
    logo: str
    logo_offset: int | None


@dataclass(frozen=True)
class Row:
    row_id: int
    offset: int
    data: dict[str, Any]


def u64(data: bytes, offset: int) -> int:
    return struct.unpack_from("<Q", data, offset)[0]


def u32(data: bytes, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def f64(data: bytes, offset: int) -> float:
    return struct.unpack_from("<d", data, offset)[0]


def read_payload(path: Path) -> bytes:
    raw = path.read_bytes()
    gz = raw.find(b"\x1f\x8b")
    if gz < 0:
        raise ValueError(f"{path} does not contain a gzip stream")
    return gzip.decompress(raw[gz:])


def decode_text(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def is_printable_text(text: str) -> bool:
    return bool(text.strip()) and all(ord(ch) >= 32 and ord(ch) != 127 for ch in text)


def read_lp_string(data: bytes, offset: int, max_len: int = 256) -> tuple[int, str] | None:
    if offset < 0 or offset + 8 > len(data):
        return None
    length = u64(data, offset)
    if length < 0 or length > max_len or offset + 8 + length > len(data):
        return None
    raw = data[offset + 8 : offset + 8 + length]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not is_printable_text(text):
        return None
    return int(length), text


def normalized_age(age_raw: int) -> float | int | str:
    if age_raw == 0:
        return ""
    if age_raw <= 120:
        return int(age_raw)
    value = age_raw / 256.0
    if abs(value - round(value)) < 1e-9:
        return int(round(value))
    return round(value, 3)


def normalized_packed_u32(value: int) -> int:
    if value % 256 == 0:
        return value // 256
    return value


def parse_teams(data: bytes) -> list[TeamRecord]:
    raw: list[tuple[int, str, int, int, str, int | None]] = []
    marker = struct.pack("<Q", TEAM_KIND)
    pos = data.find(marker)
    while pos >= 0:
        if pos + HEADER_SIZE <= len(data):
            team_id = u64(data, pos + 8)
            name_len = u64(data, pos + 16)
            has_outer_key = pos >= 8 and u64(data, pos - 8) == team_id
            if has_outer_key and 0 <= team_id <= 10000 and 1 <= name_len <= MAX_NAME_LEN:
                name_start = pos + HEADER_SIZE
                name_end = name_start + name_len
                if name_end <= len(data):
                    name = decode_text(data[name_start:name_end])
                    if is_printable_text(name):
                        logo = ""
                        logo_offset: int | None = None
                        lp = read_lp_string(data, name_end, max_len=256)
                        if lp is not None:
                            _length, logo = lp
                            logo_offset = name_end
                        raw.append((int(team_id), name, pos, name_end, logo, logo_offset))
        pos = data.find(marker, pos + 1)

    raw.sort(key=lambda item: item[2])
    teams: list[TeamRecord] = []
    seen: set[int] = set()
    for index, (team_id, name, offset, name_end, logo, logo_offset) in enumerate(raw):
        if team_id in seen:
            continue
        seen.add(team_id)
        next_offset = raw[index + 1][2] if index + 1 < len(raw) else len(data)
        teams.append(TeamRecord(team_id, name, offset, name_end, next_offset, logo, logo_offset))
    return sorted(teams, key=lambda team: team.team_id)


def find_team_money_triple(data: bytes, team: TeamRecord) -> tuple[int, list[float]] | None:
    start = team.name_end + 300
    end = min(team.next_offset - 24, team.name_end + 900, len(data) - 24)
    candidates: list[tuple[int, int, list[float]]] = []
    for pos in range(start, max(start, end)):
        vals = [f64(data, pos + i * 8) for i in range(3)]
        if not all(math.isfinite(v) and 1e8 < v < 1e11 for v in vals):
            continue
        score = 0
        if vals[0] > vals[1] > vals[2]:
            score += 3
        if pos % 8 == 0:
            score += 1
        candidates.append((score, pos, vals))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], -item[1]), reverse=True)
    _score, pos, vals = candidates[0]
    return pos, vals


def export_teams(data: bytes, teams: list[TeamRecord], out_path: Path) -> None:
    columns = [
        "team_id",
        "team_name",
        "team_offset",
        "team_name_end",
        "team_logo",
        "team_logo_offset",
        "finance_offset",
        "finance_base_raw_krw",
        "transfer_budget_raw_krw",
        "salary_budget_raw_krw",
    ]
    with out_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        for team in teams:
            row: dict[str, Any] = {
                "team_id": team.team_id,
                "team_name": team.name,
                "team_offset": team.offset,
                "team_name_end": team.name_end,
                "team_logo": team.logo,
                "team_logo_offset": team.logo_offset if team.logo_offset is not None else "",
            }
            money = find_team_money_triple(data, team)
            if money is not None:
                money_offset, vals = money
                row.update(
                    {
                        "finance_offset": money_offset,
                        "finance_base_raw_krw": vals[0],
                        "transfer_budget_raw_krw": vals[1],
                        "salary_budget_raw_krw": vals[2],
                    }
                )
            writer.writerow(row)


def parse_contract_tail(data: bytes, after_name: int, date_idx: int) -> dict[str, Any]:
    date_offset = after_name + date_idx * SLOT_SIZE
    out: dict[str, Any] = {
        "contract_start_date": "",
        "contract_start_time": "",
        "contract_end_date": "",
        "contract_end_time": "",
        "contract_summary": "",
        "weekly_salary_raw_krw": "",
        "transfer_value_raw_krw_guess": "",
        "age_raw": "",
        "age": "",
        "age_offset": "",
        "salary_offset": "",
        "transfer_value_offset_guess": "",
    }

    if date_offset < 0 or date_offset + 8 > len(data):
        return out

    first = u64(data, date_offset)
    if first == 0:
        age_offset = date_offset + 9 * SLOT_SIZE
        if age_offset + 4 <= len(data):
            age_raw = u32(data, age_offset)
            out["age_raw"] = age_raw
            out["age"] = normalized_age(age_raw)
            out["age_offset"] = age_offset
        return out

    strings: list[str] = []
    offset = date_offset
    for _ in range(4):
        lp = read_lp_string(data, offset, max_len=64)
        if lp is None:
            return out
        length, text = lp
        strings.append(text)
        offset += 8 + length

    out["contract_start_date"] = strings[0]
    out["contract_start_time"] = strings[1]
    out["contract_end_date"] = strings[2]
    out["contract_end_time"] = strings[3]
    out["contract_summary"] = f"{strings[0]} {strings[1]} -> {strings[2]} {strings[3]}"

    if offset + 16 <= len(data):
        weekly_salary_raw_krw = f64(data, offset)
        transfer_value_raw_krw_guess = f64(data, offset + 8)
        out["salary_offset"] = offset
        out["transfer_value_offset_guess"] = offset + 8
        out["weekly_salary_raw_krw"] = weekly_salary_raw_krw
        out["transfer_value_raw_krw_guess"] = transfer_value_raw_krw_guess

    age_offset = offset + 112
    if age_offset + 4 <= len(data):
        age_raw = u32(data, age_offset)
        out["age_raw"] = age_raw
        out["age"] = normalized_age(age_raw)
        out["age_offset"] = age_offset

    return out


def parse_coach_contract_tail(data: bytes, stats_start: int) -> dict[str, Any]:
    out: dict[str, Any] = {
        "contract_start_date": "",
        "contract_start_time": "",
        "contract_end_date": "",
        "contract_end_time": "",
        "contract_summary": "",
        "weekly_salary_raw_krw": "",
        "salary_offset": "",
        "transfer_value_raw_krw_guess": "",
        "transfer_value_offset_guess": "",
        "age_raw": "",
        "age": "",
        "age_offset": "",
        "coach_role_raw": "",
        "coach_role_id": "",
        "coach_role_name": "",
        "coach_role_offset": "",
    }

    offset = stats_start + 104
    strings: list[str] = []
    for _index in range(4):
        if offset + 8 > len(data):
            return out
        length = u64(data, offset)
        if length > 64 or offset + 8 + length > len(data):
            return out
        text = decode_text(data[offset + 8 : offset + 8 + length])
        if not is_printable_text(text):
            return out
        strings.append(text)
        offset += 8 + int(length)

    out["contract_start_date"] = strings[0]
    out["contract_start_time"] = strings[1]
    out["contract_end_date"] = strings[2]
    out["contract_end_time"] = strings[3]
    out["contract_summary"] = f"{strings[0]} {strings[1]} -> {strings[2]} {strings[3]}"

    if offset + 16 <= len(data):
        out["salary_offset"] = offset
        out["transfer_value_offset_guess"] = offset + 8
        out["weekly_salary_raw_krw"] = f64(data, offset)
        out["transfer_value_raw_krw_guess"] = f64(data, offset + 8)

    age_offset = offset + 112
    if age_offset + 4 <= len(data):
        age_raw = u32(data, age_offset)
        out["age_offset"] = age_offset
        out["age_raw"] = age_raw
        out["age"] = normalized_age(age_raw)

    role_offset = offset + 128
    if role_offset + 4 <= len(data):
        role_raw = u32(data, role_offset)
        role_id = normalized_packed_u32(role_raw)
        out["coach_role_offset"] = role_offset
        out["coach_role_raw"] = role_raw
        out["coach_role_id"] = role_id
        out["coach_role_name"] = COACH_ROLE_NAMES.get(role_id, "")

    return out


def build_player_row(data: bytes, pos: int, teams_by_id: dict[int, TeamRecord]) -> Row | None:
    player_id = u64(data, pos + 8)
    name_len = u64(data, pos + 16)
    if not (0 <= player_id <= 200000 and 1 <= name_len <= MAX_NAME_LEN):
        return None

    name_start = pos + HEADER_SIZE
    name_end = name_start + name_len
    if name_end + 24 * SLOT_SIZE >= len(data):
        return None
    name = decode_text(data[name_start:name_end])
    if not is_printable_text(name):
        return None

    after_name = name_end
    if u64(data, after_name) != 1:
        return None

    abilities = {field: u64(data, after_name + (i + 1) * SLOT_SIZE) for i, field in enumerate(ABILITY_BINARY_FIELDS)}
    if any(value > 100 for value in abilities.values()):
        return None

    lanes = {column: u64(data, after_name + idx * SLOT_SIZE) for column, idx in LANE_FIELDS}
    if any(value > 100 for value in lanes.values()):
        return None

    language_count = u64(data, after_name + 20 * SLOT_SIZE)
    if language_count > 16:
        return None

    languages: dict[int, int] = {}
    for index in range(int(language_count)):
        language_id = u64(data, after_name + (21 + 2 * index) * SLOT_SIZE)
        language_value = u64(data, after_name + (22 + 2 * index) * SLOT_SIZE)
        if language_id > 1000 or language_value > 100:
            return None
        languages[int(language_id)] = int(language_value)

    marker_idx = 21 + 2 * int(language_count)
    if u64(data, after_name + marker_idx * SLOT_SIZE) != 3:
        return None

    potential_start_idx = marker_idx + 1
    potentials = [u64(data, after_name + (potential_start_idx + i) * SLOT_SIZE) for i in range(11)]
    if any(value > 100 for value in potentials):
        return None

    zero_idx = potential_start_idx + 11
    in_team_idx = zero_idx + 1
    team_id_idx = zero_idx + 2
    date_idx = zero_idx + 3
    in_team = u64(data, after_name + in_team_idx * SLOT_SIZE)
    team_id = u64(data, after_name + team_id_idx * SLOT_SIZE)
    if in_team > 1 or team_id > 10000:
        return None

    fans_offset = after_name + 885 + int(language_count) * 16
    fans = u32(data, fans_offset) if fans_offset + 4 <= len(data) else ""

    row: dict[str, Any] = {
        "player_id": int(player_id),
        "player_name": name,
        "in_team": int(in_team),
        "team_id": int(team_id) if in_team else "",
        "team_name": teams_by_id.get(int(team_id)).name if in_team and int(team_id) in teams_by_id else "",
        "language_count": int(language_count),
        "language_vector_json": json.dumps(languages, ensure_ascii=False, separators=(",", ":")),
        "player_offset": pos,
        "after_name_offset": after_name,
        "potential_start_index": potential_start_idx,
        "fans_offset": fans_offset,
    }

    row.update(parse_contract_tail(data, after_name, date_idx))

    for column, field in ABILITY_DISPLAY_ORDER:
        row[column] = int(abilities[field])
    for column, _idx in LANE_FIELDS:
        row[column] = int(lanes[column])
    for language_id, name_suffix in REGION_NAMES.items():
        row[f"language_{name_suffix}"] = languages.get(language_id, 0)
    row["language_other_json"] = json.dumps(
        {str(k): v for k, v in sorted(languages.items()) if k not in REGION_NAMES},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    for column, value in zip(POTENTIAL_FIELDS, potentials):
        row[column] = int(value)
    row["fans"] = fans

    return Row(int(player_id), pos, row)


def parse_players(data: bytes, teams_by_id: dict[int, TeamRecord]) -> list[Row]:
    rows: dict[int, Row] = {}
    marker = struct.pack("<Q", PLAYER_KIND)
    pos = data.find(marker)
    while pos >= 0:
        if pos + HEADER_SIZE <= len(data):
            row = build_player_row(data, pos, teams_by_id)
            if row is not None:
                old = rows.get(row.row_id)
                if old is None or row.offset < old.offset:
                    rows[row.row_id] = row
        pos = data.find(marker, pos + 1)
    return [rows[row_id] for row_id in sorted(rows)]


def export_players(rows: list[Row], out_path: Path) -> None:
    columns = [
        "player_id",
        "player_name",
        "in_team",
        "team_id",
        "team_name",
        "age",
        "age_raw",
        "age_offset",
        "weekly_salary_raw_krw",
        "salary_offset",
        "transfer_value_raw_krw_guess",
        "transfer_value_offset_guess",
        "contract_summary",
        "contract_start_date",
        "contract_start_time",
        "contract_end_date",
        "contract_end_time",
    ]
    columns.extend(column for column, _field in ABILITY_DISPLAY_ORDER)
    columns.extend(column for column, _idx in LANE_FIELDS)
    columns.extend(f"language_{REGION_NAMES[index]}" for index in sorted(REGION_NAMES))
    columns.extend(["language_count", "language_vector_json", "language_other_json"])
    columns.extend(POTENTIAL_FIELDS)
    columns.extend(["fans", "player_offset", "after_name_offset", "potential_start_index", "fans_offset"])
    write_csv(out_path, columns, [row.data for row in rows])


def build_coach_row(data: bytes, pos: int, teams_by_id: dict[int, TeamRecord]) -> Row | None:
    coach_id = u64(data, pos + 8)
    name_len = u64(data, pos + 16)
    if not (0 <= coach_id <= 100000 and 1 <= name_len <= MAX_NAME_LEN):
        return None

    name_start = pos + HEADER_SIZE
    name_end = name_start + name_len
    if name_end + 120 >= len(data):
        return None
    name = decode_text(data[name_start:name_end])
    if not is_printable_text(name):
        return None

    stats_start = name_end + 8
    raw_stats = [u64(data, stats_start + i * SLOT_SIZE) for i in range(10)]
    if any(value > 100 for value in raw_stats):
        return None

    in_team = u64(data, stats_start + 88)
    team_id = u64(data, stats_start + 96)
    if in_team > 1 or team_id > 10000:
        return None

    display_stats = [raw_stats[index] for index in COACH_DISPLAY_ORDER]
    row: dict[str, Any] = {
        "coach_id": int(coach_id),
        "coach_name": name,
        "in_team": int(in_team),
        "team_id": int(team_id) if in_team else "",
        "team_name": teams_by_id.get(int(team_id)).name if in_team and int(team_id) in teams_by_id else "",
        "coach_offset": pos,
        "stats_start_offset": stats_start,
    }
    row.update(parse_coach_contract_tail(data, stats_start))
    for column, value in zip(COACH_DISPLAY_FIELDS, display_stats):
        row[column] = int(value)
    for index, value in enumerate(display_stats, 1):
        row[f"coach_display_stat_{index}"] = int(value)
    for index, value in enumerate(raw_stats, 1):
        row[f"coach_raw_stat_{index}"] = int(value)
    return Row(int(coach_id), pos, row)


def parse_coaches(data: bytes, teams_by_id: dict[int, TeamRecord]) -> list[Row]:
    rows: dict[int, Row] = {}
    marker = struct.pack("<Q", COACH_KIND)
    pos = data.find(marker)
    while pos >= 0:
        if pos + HEADER_SIZE <= len(data):
            row = build_coach_row(data, pos, teams_by_id)
            if row is not None:
                old = rows.get(row.row_id)
                if old is None or row.offset < old.offset:
                    rows[row.row_id] = row
        pos = data.find(marker, pos + 1)
    return [rows[row_id] for row_id in sorted(rows)]


def export_coaches(rows: list[Row], out_path: Path) -> None:
    columns = [
        "coach_id",
        "coach_name",
        "in_team",
        "team_id",
        "team_name",
        "coach_role_id",
        "coach_role_name",
        "coach_role_raw",
        "coach_role_offset",
        "age",
        "age_raw",
        "age_offset",
        "weekly_salary_raw_krw",
        "salary_offset",
        "transfer_value_raw_krw_guess",
        "transfer_value_offset_guess",
        "contract_summary",
        "contract_start_date",
        "contract_start_time",
        "contract_end_date",
        "contract_end_time",
    ]
    columns.extend(COACH_DISPLAY_FIELDS)
    columns.extend(f"coach_display_stat_{index}" for index in range(1, 11))
    columns.extend(f"coach_raw_stat_{index}" for index in range(1, 11))
    columns.extend(["coach_offset", "stats_start_offset"])
    write_csv(out_path, columns, [row.data for row in rows])


def write_csv(path: Path, columns: list[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def make_output_dir(input_path: Path, output_dir: Path | None) -> Path:
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir
    root = input_path.parent / "exports"
    root.mkdir(exist_ok=True)
    out_dir = root / f"{input_path.stem}-field-export"
    suffix = 1
    while out_dir.exists():
        out_dir = root / f"{input_path.stem}-field-export-{suffix}"
        suffix += 1
    out_dir.mkdir()
    return out_dir


def main() -> int:
    parser = argparse.ArgumentParser(description="Export decoded TFM2DB player, team, and coach fields to CSV.")
    parser.add_argument("input", type=Path, help="Input .tfm2db file")
    parser.add_argument("output_dir", type=Path, nargs="?", help="Output directory; defaults to exports/<stem>-field-export")
    args = parser.parse_args()

    data = read_payload(args.input)
    teams = parse_teams(data)
    teams_by_id = {team.team_id: team for team in teams}
    players = parse_players(data, teams_by_id)
    coaches = parse_coaches(data, teams_by_id)

    out_dir = make_output_dir(args.input, args.output_dir)
    export_players(players, out_dir / "players.csv")
    export_teams(data, teams, out_dir / "teams.csv")
    export_coaches(coaches, out_dir / "coaches.csv")

    print(f"Exported {len(players)} players, {len(teams)} teams, {len(coaches)} coaches -> {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
