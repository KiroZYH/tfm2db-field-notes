#!/usr/bin/env python3
"""Patch a TFM2DB file from CSV files exported by tfm2db_to_csv.py.

This is a conservative importer. It only edits fixed-width fields, or fixed-size
date/time strings whose byte length stays unchanged. It does not add/remove
records, resize strings, rebuild vectors, or change names/logos.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import struct
import time
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import tfm2db_to_csv as exp


SLOT_SIZE = 8


PLAYER_U64_RANGES = {
    "ability": (0, 100),
    "role": (0, 100),
    "language": (0, 100),
    "potential": (0, 100),
    "in_team": (0, 1),
    "team_id": (0, 10000),
}

COACH_STAT_RANGE = (0, 100)
COACH_ROLE_RANGE = (0, 3)
AGE_RANGE = (0, 120)
FANS_RANGE = (0, 2**32 - 1)
MONEY_RANGE = (0.0, 1e13)


@dataclass
class Change:
    kind: str
    row_name: str
    column: str
    old: Any
    new: Any
    offset: int


def read_wrapper(path: Path) -> tuple[bytes, int, bytes]:
    raw = path.read_bytes()
    gzip_offset = raw.find(b"\x1f\x8b")
    if gzip_offset < 0:
        raise ValueError(f"{path} does not contain a gzip stream")
    payload = gzip.decompress(raw[gzip_offset:])
    return raw, gzip_offset, payload


def write_wrapper(original_raw: bytes, gzip_offset: int, payload: bytes, out_path: Path) -> None:
    compressed = gzip.compress(payload, compresslevel=9, mtime=0)
    result = bytearray(original_raw[:gzip_offset])
    if original_raw.startswith(b"TFM2") and gzip_offset >= 25:
        struct.pack_into("<Q", result, 5, int(time.time() * 1000))
        struct.pack_into("<Q", result, 13, len(compressed))
        struct.pack_into("<I", result, 21, zlib.crc32(compressed) & 0xFFFFFFFF)
    result.extend(compressed)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(result)


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def parse_int(value: str, column: str) -> int | None:
    text = str(value).strip()
    if text == "":
        return None
    try:
        return int(float(text))
    except ValueError as exc:
        raise ValueError(f"{column}: expected integer, got {value!r}") from exc


def parse_float(value: str, column: str) -> float | None:
    text = str(value).strip()
    if text == "":
        return None
    try:
        return float(text)
    except ValueError as exc:
        raise ValueError(f"{column}: expected float, got {value!r}") from exc


def require_range(value: int | float, low: int | float, high: int | float, column: str) -> None:
    if not (low <= value <= high):
        raise ValueError(f"{column}: {value!r} outside allowed range {low}..{high}")


def patch_u64(payload: bytearray, offset: int, value: int, change: Change, changes: list[Change]) -> None:
    old = exp.u64(payload, offset)
    if old == value:
        return
    struct.pack_into("<Q", payload, offset, value)
    change.old = old
    changes.append(change)


def patch_u32(payload: bytearray, offset: int, value: int, change: Change, changes: list[Change]) -> None:
    old = exp.u32(payload, offset)
    if old == value:
        return
    struct.pack_into("<I", payload, offset, value)
    change.old = old
    changes.append(change)


def patch_f64(payload: bytearray, offset: int, value: float, change: Change, changes: list[Change]) -> None:
    old = exp.f64(payload, offset)
    if abs(old - value) <= 1e-9:
        return
    struct.pack_into("<d", payload, offset, value)
    change.old = old
    changes.append(change)


def patch_same_length_text(payload: bytearray, offset: int, value: str, change: Change, changes: list[Change]) -> None:
    length = exp.u64(payload, offset)
    old_raw = bytes(payload[offset + 8 : offset + 8 + length])
    old = old_raw.decode("utf-8", errors="replace")
    new_raw = value.encode("utf-8")
    if len(new_raw) != length:
        raise ValueError(
            f"{change.kind} {change.row_name} {change.column}: string length change is not supported "
            f"({length} bytes -> {len(new_raw)} bytes)"
        )
    if old == value:
        return
    payload[offset + 8 : offset + 8 + length] = new_raw
    change.old = old
    changes.append(change)


def encoded_age(row: dict[str, str], desired_age: int, raw_column: str = "age_raw") -> int:
    raw = parse_int(row.get(raw_column, ""), raw_column)
    if raw is not None and raw > 120:
        return desired_age * 256
    return desired_age


def encoded_role(role_id: int) -> int:
    return role_id * 256


def find_player_date_string_offsets(payload: bytearray, row: dict[str, str]) -> dict[str, int]:
    after_name = parse_int(row["after_name_offset"], "after_name_offset")
    potential_start = parse_int(row["potential_start_index"], "potential_start_index")
    if after_name is None or potential_start is None:
        return {}
    date_idx = potential_start + 14
    offset = after_name + date_idx * SLOT_SIZE
    return read_four_lp_offsets(payload, offset)


def find_coach_date_string_offsets(payload: bytearray, row: dict[str, str]) -> dict[str, int]:
    stats_start = parse_int(row["stats_start_offset"], "stats_start_offset")
    if stats_start is None:
        return {}
    return read_four_lp_offsets(payload, stats_start + 104)


def read_four_lp_offsets(payload: bytearray, offset: int) -> dict[str, int]:
    result: dict[str, int] = {}
    for column in ["contract_start_date", "contract_start_time", "contract_end_date", "contract_end_time"]:
        if offset + 8 > len(payload):
            return {}
        length = exp.u64(payload, offset)
        if length > 64 or offset + 8 + length > len(payload):
            return {}
        result[column] = offset
        offset += 8 + int(length)
    return result


def rows_by_id(rows: list[dict[str, str]], id_column: str) -> dict[int, dict[str, str]]:
    out: dict[int, dict[str, str]] = {}
    for row in rows:
        value = parse_int(row.get(id_column, ""), id_column)
        if value is not None:
            out[value] = row
    return out


def patch_players(payload: bytearray, original_rows: list[dict[str, str]], edited_rows: list[dict[str, str]]) -> list[Change]:
    original = rows_by_id(original_rows, "player_id")
    changes: list[Change] = []
    ability_slot_by_column = {
        column: exp.ABILITY_BINARY_FIELDS.index(binary_field) + 1 for column, binary_field in exp.ABILITY_DISPLAY_ORDER
    }
    lane_slot_by_column = {column: slot for column, slot in exp.LANE_FIELDS}

    for row in edited_rows:
        player_id = parse_int(row.get("player_id", ""), "player_id")
        if player_id is None or player_id not in original:
            continue
        base = original[player_id]
        name = base.get("player_name", f"player:{player_id}")
        after_name = parse_int(base["after_name_offset"], "after_name_offset")
        potential_start = parse_int(base["potential_start_index"], "potential_start_index")
        if after_name is None or potential_start is None:
            continue

        for column, slot in ability_slot_by_column.items():
            patch_u64_column(payload, row, base, column, after_name + slot * SLOT_SIZE, PLAYER_U64_RANGES["ability"], name, changes, "player")
        for column, slot in lane_slot_by_column.items():
            patch_u64_column(payload, row, base, column, after_name + slot * SLOT_SIZE, PLAYER_U64_RANGES["role"], name, changes, "player")

        language_count = parse_int(base.get("language_count", ""), "language_count") or 0
        try:
            language_vector = json.loads(base.get("language_vector_json", "{}") or "{}")
        except json.JSONDecodeError:
            language_vector = {}
        for index in range(language_count):
            language_id = exp.u64(payload, after_name + (21 + 2 * index) * SLOT_SIZE)
            suffix = exp.REGION_NAMES.get(int(language_id))
            if suffix is None:
                continue
            column = f"language_{suffix}"
            if str(language_id) not in language_vector and int(language_id) not in language_vector:
                continue
            patch_u64_column(
                payload,
                row,
                base,
                column,
                after_name + (22 + 2 * index) * SLOT_SIZE,
                PLAYER_U64_RANGES["language"],
                name,
                changes,
                "player",
            )

        for index, column in enumerate(exp.POTENTIAL_FIELDS):
            patch_u64_column(
                payload,
                row,
                base,
                column,
                after_name + (potential_start + index) * SLOT_SIZE,
                PLAYER_U64_RANGES["potential"],
                name,
                changes,
                "player",
            )

        fans_offset = parse_int(base.get("fans_offset", ""), "fans_offset")
        if fans_offset is not None:
            patch_u32_column(payload, row, base, "fans", fans_offset, FANS_RANGE, name, changes, "player")

        zero_idx = potential_start + 11
        patch_u64_column(payload, row, base, "in_team", after_name + (zero_idx + 1) * SLOT_SIZE, PLAYER_U64_RANGES["in_team"], name, changes, "player")
        patch_u64_column(payload, row, base, "team_id", after_name + (zero_idx + 2) * SLOT_SIZE, PLAYER_U64_RANGES["team_id"], name, changes, "player")

        patch_age_column(payload, row, base, "age", "age_offset", name, changes, "player")
        patch_f64_column(payload, row, base, "weekly_salary_raw_krw", "salary_offset", MONEY_RANGE, name, changes, "player")
        patch_f64_column(
            payload,
            row,
            base,
            "transfer_value_raw_krw_guess",
            "transfer_value_offset_guess",
            MONEY_RANGE,
            name,
            changes,
            "player",
        )
        patch_date_columns(payload, row, base, find_player_date_string_offsets(payload, base), name, changes, "player")

    return changes


def patch_coaches(payload: bytearray, original_rows: list[dict[str, str]], edited_rows: list[dict[str, str]]) -> list[Change]:
    original = rows_by_id(original_rows, "coach_id")
    changes: list[Change] = []
    display_to_raw = dict(zip(exp.COACH_DISPLAY_FIELDS, exp.COACH_DISPLAY_ORDER))

    for row in edited_rows:
        coach_id = parse_int(row.get("coach_id", ""), "coach_id")
        if coach_id is None or coach_id not in original:
            continue
        base = original[coach_id]
        name = base.get("coach_name", f"coach:{coach_id}")
        stats_start = parse_int(base["stats_start_offset"], "stats_start_offset")
        if stats_start is None:
            continue

        for column, raw_index in display_to_raw.items():
            patch_u64_column(
                payload,
                row,
                base,
                column,
                stats_start + raw_index * SLOT_SIZE,
                COACH_STAT_RANGE,
                name,
                changes,
                "coach",
            )

        patch_u64_column(payload, row, base, "in_team", stats_start + 88, PLAYER_U64_RANGES["in_team"], name, changes, "coach")
        patch_u64_column(payload, row, base, "team_id", stats_start + 96, PLAYER_U64_RANGES["team_id"], name, changes, "coach")
        patch_age_column(payload, row, base, "age", "age_offset", name, changes, "coach")
        patch_coach_role(payload, row, base, name, changes)
        patch_f64_column(payload, row, base, "weekly_salary_raw_krw", "salary_offset", MONEY_RANGE, name, changes, "coach")
        patch_f64_column(
            payload,
            row,
            base,
            "transfer_value_raw_krw_guess",
            "transfer_value_offset_guess",
            MONEY_RANGE,
            name,
            changes,
            "coach",
        )
        patch_date_columns(payload, row, base, find_coach_date_string_offsets(payload, base), name, changes, "coach")

    return changes


def patch_teams(payload: bytearray, original_rows: list[dict[str, str]], edited_rows: list[dict[str, str]]) -> list[Change]:
    original = rows_by_id(original_rows, "team_id")
    changes: list[Change] = []
    columns = [
        ("finance_base_raw_krw", 0),
        ("transfer_budget_raw_krw", 8),
        ("salary_budget_raw_krw", 16),
    ]

    for row in edited_rows:
        team_id = parse_int(row.get("team_id", ""), "team_id")
        if team_id is None or team_id not in original:
            continue
        base = original[team_id]
        name = base.get("team_name", f"team:{team_id}")
        finance_offset = parse_int(base.get("finance_offset", ""), "finance_offset")
        if finance_offset is None:
            continue
        for column, rel in columns:
            patch_f64_column(payload, row, base, column, finance_offset + rel, MONEY_RANGE, name, changes, "team")
    return changes


def patch_u64_column(
    payload: bytearray,
    edited: dict[str, str],
    original: dict[str, str],
    column: str,
    offset: int,
    limits: tuple[int, int],
    row_name: str,
    changes: list[Change],
    kind: str,
) -> None:
    if edited.get(column, "") == original.get(column, ""):
        return
    value = parse_int(edited.get(column, ""), column)
    if value is None:
        return
    require_range(value, limits[0], limits[1], column)
    patch_u64(payload, offset, value, Change(kind, row_name, column, None, value, offset), changes)


def patch_u32_column(
    payload: bytearray,
    edited: dict[str, str],
    original: dict[str, str],
    column: str,
    offset: int,
    limits: tuple[int, int],
    row_name: str,
    changes: list[Change],
    kind: str,
) -> None:
    if edited.get(column, "") == original.get(column, ""):
        return
    value = parse_int(edited.get(column, ""), column)
    if value is None:
        return
    require_range(value, limits[0], limits[1], column)
    patch_u32(payload, offset, value, Change(kind, row_name, column, None, value, offset), changes)


def patch_f64_column(
    payload: bytearray,
    edited: dict[str, str],
    original: dict[str, str],
    column: str,
    offset_column_or_value: str | int,
    limits: tuple[float, float],
    row_name: str,
    changes: list[Change],
    kind: str,
) -> None:
    if edited.get(column, "") == original.get(column, ""):
        return
    value = parse_float(edited.get(column, ""), column)
    if value is None:
        return
    require_range(value, limits[0], limits[1], column)
    if isinstance(offset_column_or_value, int):
        offset = offset_column_or_value
    else:
        parsed = parse_int(original.get(offset_column_or_value, ""), offset_column_or_value)
        if parsed is None:
            return
        offset = parsed
    patch_f64(payload, offset, value, Change(kind, row_name, column, None, value, offset), changes)


def patch_age_column(
    payload: bytearray,
    edited: dict[str, str],
    original: dict[str, str],
    column: str,
    offset_column: str,
    row_name: str,
    changes: list[Change],
    kind: str,
) -> None:
    if edited.get(column, "") == original.get(column, ""):
        return
    value = parse_int(edited.get(column, ""), column)
    if value is None:
        return
    require_range(value, AGE_RANGE[0], AGE_RANGE[1], column)
    offset = parse_int(original.get(offset_column, ""), offset_column)
    if offset is None:
        return
    patch_u32(payload, offset, encoded_age(original, value), Change(kind, row_name, column, None, value, offset), changes)


def patch_coach_role(
    payload: bytearray,
    edited: dict[str, str],
    original: dict[str, str],
    row_name: str,
    changes: list[Change],
) -> None:
    if edited.get("coach_role_id", "") == original.get("coach_role_id", ""):
        return
    value = parse_int(edited.get("coach_role_id", ""), "coach_role_id")
    if value is None:
        return
    require_range(value, COACH_ROLE_RANGE[0], COACH_ROLE_RANGE[1], "coach_role_id")
    offset = parse_int(original.get("coach_role_offset", ""), "coach_role_offset")
    if offset is None:
        return
    patch_u32(payload, offset, encoded_role(value), Change("coach", row_name, "coach_role_id", None, value, offset), changes)


def patch_date_columns(
    payload: bytearray,
    edited: dict[str, str],
    original: dict[str, str],
    offsets: dict[str, int],
    row_name: str,
    changes: list[Change],
    kind: str,
) -> None:
    for column, offset in offsets.items():
        if edited.get(column, "") == original.get(column, ""):
            continue
        value = edited.get(column, "")
        if not value:
            continue
        patch_same_length_text(payload, offset, value, Change(kind, row_name, column, None, value, offset), changes)


def print_changes(changes: list[Change], limit: int) -> None:
    print(f"Applied {len(changes)} changes")
    for change in changes[:limit]:
        print(
            f"{change.kind:6} {change.row_name:24} {change.column:36} "
            f"@{change.offset}: {change.old!r} -> {change.new!r}"
        )
    if len(changes) > limit:
        print(f"... {len(changes) - limit} more changes")


def main() -> int:
    parser = argparse.ArgumentParser(description="Patch a TFM2DB file from exported/edited CSV files.")
    parser.add_argument("input", type=Path, help="Original .tfm2db file used for the export")
    parser.add_argument("original_csv_dir", type=Path, help="CSV directory exported from the original database")
    parser.add_argument("edited_csv_dir", type=Path, help="CSV directory after editing")
    parser.add_argument("output", type=Path, help="Output patched .tfm2db file")
    parser.add_argument("--dry-run", action="store_true", help="Validate and print changes without writing output")
    parser.add_argument("--change-log-limit", type=int, default=80, help="Maximum number of changes to print")
    args = parser.parse_args()

    original_raw, gzip_offset, payload_bytes = read_wrapper(args.input)
    payload = bytearray(payload_bytes)

    changes: list[Change] = []
    changes.extend(
        patch_players(
            payload,
            read_csv(args.original_csv_dir / "players.csv"),
            read_csv(args.edited_csv_dir / "players.csv"),
        )
    )
    changes.extend(
        patch_coaches(
            payload,
            read_csv(args.original_csv_dir / "coaches.csv"),
            read_csv(args.edited_csv_dir / "coaches.csv"),
        )
    )
    changes.extend(
        patch_teams(
            payload,
            read_csv(args.original_csv_dir / "teams.csv"),
            read_csv(args.edited_csv_dir / "teams.csv"),
        )
    )

    print_changes(changes, args.change_log_limit)
    if args.dry_run:
        return 0
    write_wrapper(original_raw, gzip_offset, bytes(payload), args.output)
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
