#!/usr/bin/env python3
"""Pure-stdlib RepOne 0273/0274 decoding and capture validation helpers."""
from __future__ import annotations

import json
import math
import struct
from collections import defaultdict
from pathlib import Path
from typing import Iterable

REPONE_SERVICE_UUID = "a5183278-ca65-45b7-b6c3-a68552f2026d"
SUMMARY_UUID = "a5183278-ca65-45b7-b6c3-a68552f20273"
BULK_UUID = "a5183278-ca65-45b7-b6c3-a68552f20274"
SUMMARY_SIZE = 22
BULK_SIZE = 14


def decode_summary(payload: bytes) -> dict:
    if len(payload) != SUMMARY_SIZE:
        raise ValueError(f"0273 summary must be {SUMMARY_SIZE} bytes, got {len(payload)}")
    words = struct.unpack("<11H", payload)
    (
        device_rep_id,
        rep_number,
        mean_v_mm_s,
        rom_mm,
        peak_v_mm_s,
        peak_height_mm,
        duration_ms,
        sample_count_raw,
        linear3d_mean_raw,
        linear3d_rom_raw,
        time_to_peak_ms_raw,
    ) = words
    sample_count = None if sample_count_raw == 0xFFFF else sample_count_raw
    return {
        "device_rep_id": device_rep_id,
        "rep_number": rep_number,
        "mean_velocity_mm_s": mean_v_mm_s,
        "mean_velocity_m_s": mean_v_mm_s / 1000.0,
        "rom_mm": rom_mm,
        "rom_m": rom_mm / 1000.0,
        "peak_velocity_mm_s": peak_v_mm_s,
        "peak_velocity_m_s": peak_v_mm_s / 1000.0,
        "peak_height_mm": peak_height_mm,
        "peak_location_pct": (peak_height_mm / rom_mm * 100.0) if rom_mm else None,
        "peak_location_pct_app_display": (
            int(math.floor((peak_height_mm / rom_mm * 100.0) + 0.5)) if rom_mm else None
        ),
        "duration_ms": duration_ms,
        "duration_s": duration_ms / 1000.0,
        "sample_count": sample_count,
        "linear3d_mean_velocity_mm_s": None if linear3d_mean_raw == 0xFFFF else linear3d_mean_raw,
        "linear3d_rom_mm": None if linear3d_rom_raw == 0xFFFF else linear3d_rom_raw,
        "time_to_peak_velocity_ms": None if time_to_peak_ms_raw == 0xFFFF else time_to_peak_ms_raw,
        "raw_words": list(words),
    }


def decode_bulk(payload: bytes) -> dict:
    if len(payload) != BULK_SIZE:
        raise ValueError(f"0274 bulk record must be {BULK_SIZE} bytes, got {len(payload)}")
    device_rep_id, sample_id, time_us, x_raw, y_raw, z_raw = struct.unpack("<HHIhhh", payload)
    return {
        "device_rep_id": device_rep_id,
        "sample_id": sample_id,
        "time_us": time_us,
        "x_raw_0_1mm": x_raw,
        "y_raw_0_1mm": y_raw,
        "z_raw_0_1mm": z_raw,
        "x_mm": x_raw / 10.0,
        "y_mm": y_raw / 10.0,
        "z_mm": z_raw / 10.0,
    }


def _distance_mm(a: dict, b: dict) -> float:
    return math.sqrt(
        (b["x_mm"] - a["x_mm"]) ** 2
        + (b["y_mm"] - a["y_mm"]) ** 2
        + (b["z_mm"] - a["z_mm"]) ** 2
    )


def summarize_bulk(records: list[dict]) -> dict:
    if not records:
        return {
            "records_received": 0,
            "sample_ids": [],
            "sample_id_starts_at_zero": None,
            "sample_id_contiguous_in_arrival_order": None,
            "missing_sample_ids": [],
            "duplicate_sample_ids": [],
            "time_monotonic": None,
            "time_span_us": None,
            "time_span_ms": None,
            "endpoint_displacement_mm": None,
            "path_length_mm": None,
            "axis_ranges_mm": None,
        }

    ids = [r["sample_id"] for r in records]
    seen: set[int] = set()
    duplicates: list[int] = []
    for sample_id in ids:
        if sample_id in seen and sample_id not in duplicates:
            duplicates.append(sample_id)
        seen.add(sample_id)
    lo, hi = min(ids), max(ids)
    missing = [i for i in range(lo, hi + 1) if i not in seen]
    contiguous = all(b == a + 1 for a, b in zip(ids, ids[1:]))
    times = [r["time_us"] for r in records]
    time_monotonic = all(b >= a for a, b in zip(times, times[1:]))
    span_us = times[-1] - times[0] if time_monotonic else None
    endpoint_mm = _distance_mm(records[0], records[-1])
    path_mm = sum(_distance_mm(a, b) for a, b in zip(records, records[1:]))
    axis_ranges = {
        axis: max(r[f"{axis}_mm"] for r in records) - min(r[f"{axis}_mm"] for r in records)
        for axis in ("x", "y", "z")
    }
    return {
        "records_received": len(records),
        "sample_ids": ids,
        "sample_id_starts_at_zero": ids[0] == 0,
        "sample_id_contiguous_in_arrival_order": contiguous,
        "missing_sample_ids": missing,
        "duplicate_sample_ids": duplicates,
        "time_monotonic": time_monotonic,
        "time_span_us": span_us,
        "time_span_ms": (span_us / 1000.0) if span_us is not None else None,
        "endpoint_displacement_mm": endpoint_mm,
        "path_length_mm": path_mm,
        "axis_ranges_mm": axis_ranges,
        "first_coordinate_mm": {axis: records[0][f"{axis}_mm"] for axis in ("x", "y", "z")},
        "last_coordinate_mm": {axis: records[-1][f"{axis}_mm"] for axis in ("x", "y", "z")},
    }


def analyze_notification_records(records: Iterable[dict]) -> dict:
    summaries: dict[int, list[dict]] = defaultdict(list)
    bulk: dict[int, list[dict]] = defaultdict(list)
    parse_errors: list[dict] = []

    for record in records:
        if record.get("event") != "notification":
            continue
        uuid = str(record.get("characteristic_uuid", "")).lower()
        try:
            payload = bytes.fromhex(record["hex"])
            if uuid == SUMMARY_UUID:
                decoded = decode_summary(payload)
                decoded["host_time_unix_ns"] = record.get("time_unix_ns")
                decoded["host_time_monotonic_ns"] = record.get("time_monotonic_ns")
                summaries[decoded["device_rep_id"]].append(decoded)
            elif uuid == BULK_UUID:
                decoded = decode_bulk(payload)
                decoded["host_time_unix_ns"] = record.get("time_unix_ns")
                decoded["host_time_monotonic_ns"] = record.get("time_monotonic_ns")
                bulk[decoded["device_rep_id"]].append(decoded)
        except (KeyError, TypeError, ValueError) as exc:
            parse_errors.append({
                "characteristic_uuid": uuid,
                "hex": record.get("hex"),
                "error": f"{type(exc).__name__}: {exc}",
            })

    rep_ids = sorted(set(summaries) | set(bulk))
    reps = []
    for rep_id in rep_ids:
        summary_list = summaries.get(rep_id, [])
        summary = summary_list[-1] if summary_list else None
        bulk_records = bulk.get(rep_id, [])
        bulk_summary = summarize_bulk(bulk_records)
        expected = summary.get("sample_count") if summary else None
        reps.append({
            "device_rep_id": rep_id,
            "summary_notifications_received": len(summary_list),
            "summary": summary,
            "bulk": bulk_summary,
            "sample_count_match": (
                bulk_summary["records_received"] == expected
                if expected is not None else None
            ),
            "bulk_minus_summary_count": (
                bulk_summary["records_received"] - expected
                if expected is not None else None
            ),
        })

    return {
        "reps": reps,
        "parse_errors": parse_errors,
        "notes": [
            "0273 uses the same summary metrics consumed by RepOne Personal and is the primary app-equivalent comparison surface.",
            "0274 contains every third encoder event by default, so exact firmware mean/peak velocity cannot be reconstructed from bulk records alone.",
            "Bulk timing/geometry values are diagnostics for count, continuity, trajectory, and gross timing; they are not substitutes for 0273 mean/peak metrics.",
        ],
    }


def analyze_capture_file(path: Path) -> dict:
    records = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSONL at {path}:{line_number}: {exc}") from exc
    return analyze_notification_records(records)


def app_equivalent_line(summary: dict) -> str:
    peak_pct = summary["peak_location_pct_app_display"]
    peak_text = "n/a" if peak_pct is None else f"{peak_pct}%"
    return (
        f"rep={summary['rep_number']} avg={summary['mean_velocity_m_s']:.3f} m/s "
        f"ROM={summary['rom_m']:.3f} m peak={summary['peak_velocity_m_s']:.3f} m/s "
        f"peak_location={peak_text} duration={summary['duration_s']:.3f} s"
    )


def format_report(report: dict) -> str:
    lines = []
    for rep in report["reps"]:
        lines.append(f"Rep deviceRepID={rep['device_rep_id']}")
        summary = rep["summary"]
        if summary:
            lines.append(f"  app fields       {app_equivalent_line(summary)}")
            ttp = summary["time_to_peak_velocity_ms"]
            ttp_text = "n/a" if ttp is None else f"{ttp} ms"
            lines.append(
                "  0273 extras      "
                f"deviceRepID={summary['device_rep_id']} bulk_count={summary['sample_count']} "
                f"time_to_peak={ttp_text}"
            )
        else:
            lines.append("  app fields       no 0273 summary received")
        bulk = rep["bulk"]
        lines.append(
            "  bulk            "
            f"records={bulk['records_received']} count_match={rep['sample_count_match']} "
            f"contiguous={bulk['sample_id_contiguous_in_arrival_order']} "
            f"missing={bulk['missing_sample_ids']} duplicates={bulk['duplicate_sample_ids']}"
        )
        if bulk["records_received"]:
            span_text = (
                f"{bulk['time_span_ms']:.3f} ms"
                if bulk["time_span_ms"] is not None else "n/a"
            )
            lines.append(
                "  bulk geometry   "
                f"span={span_text} endpoint={bulk['endpoint_displacement_mm']:.1f} mm "
                f"path={bulk['path_length_mm']:.1f} mm axes={bulk['axis_ranges_mm']}"
            )
    if report["parse_errors"]:
        lines.append(f"Parse errors: {len(report['parse_errors'])}")
        for error in report["parse_errors"]:
            lines.append(f"  {error}")
    if not report["reps"]:
        lines.append("No RepOne 0273/0274 notifications found in capture.")
    return "\n".join(lines)