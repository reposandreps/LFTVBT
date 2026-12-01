#!/usr/bin/env python3
"""Opt-in stock RepOne notification-only receiver.

Normal paired capture subscribes only to 0273; experimental diagnostics also
subscribe to 0274. Original bytes and host timestamps are separate from M5
protocol-v4 acquisition. Never send vendor-specific writes or bulk ACKs.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    from bleak import BleakClient
except ImportError:  # Decoder and simulated receiver tests do not need BLE.
    BleakClient = None

from repone_packets import (
    REPONE_SERVICE_UUID, SUMMARY_UUID, BULK_UUID,
    decode_summary, decode_bulk, analyze_capture_file,
)

REQUIRED_UUIDS = (SUMMARY_UUID, BULK_UUID)
MAX_SECONDS = 60.0  # Diagnostic recording limit.
PAIRED_WATCHDOG_SECONDS = 120.0  # Includes primary startup and final-summary grace.


def source_files(prefix: Path) -> tuple[Path, Path]:
    return (Path(str(prefix) + ".repone.jsonl"),
            Path(str(prefix) + ".repone.report.json"))


def _json_line(stream, obj: dict) -> None:
    stream.write(json.dumps(obj, allow_nan=False, ensure_ascii=False) + "\n")


def _observed() -> dict:
    return {"time_unix_ns": time.time_ns(),
            "time_monotonic_ns": time.monotonic_ns()}


def validate_reference_characteristics(client, mode="bulk") -> None:
    uuids = {
        characteristic.uuid.lower()
        for service in client.services
        if service.uuid.lower() == REPONE_SERVICE_UUID
        for characteristic in service.characteristics
        if "notify" in characteristic.properties
    }
    missing = set((SUMMARY_UUID,) if mode == "summary" else REQUIRED_UUIDS) - uuids
    if missing:
        raise RuntimeError(f"RepOne missing notify characteristics {sorted(missing)}")


async def capture_reference(device_id: str, prefix: Path, seconds: float | None,
                            stop: threading.Event, *, client_factory=None, mode="bulk") -> dict:
    """Capture a single bounded session; preserve failures without claiming PASS.

    `client_factory` is injectable for offline no-write tests. Only the caller
    explicitly selecting a RepOne reference should invoke this function.
    """
    if mode not in ("summary", "bulk"):
        raise ValueError("unsupported reference mode")
    required = (SUMMARY_UUID,) if mode == "summary" else REQUIRED_UUIDS
    limit = PAIRED_WATCHDOG_SECONDS if mode == "summary" else MAX_SECONDS
    if not device_id or (seconds is None and mode != "summary") or (seconds is not None and not 0 < seconds <= limit):
        raise ValueError(f"device ID required and duration must be >0 and <={limit:g} seconds")
    factory = client_factory or BleakClient
    if factory is None:
        raise RuntimeError("Bleak is needed for live reference capture")
    raw, report_file = source_files(Path(prefix))
    if raw.exists() or report_file.exists():
        raise FileExistsError("RepOne reference files already exist")
    if not raw.parent.is_dir():
        raise FileNotFoundError("Select an existing local capture directory")

    event_tag = "REFERENCE_EVENT" if mode == "summary" else "REPONE_EVENT"
    count = 0
    error = None
    callback_error = None
    bulk_counts: dict[int, int] = {}
    async with factory(device_id, timeout=20) as client:
        validate_reference_characteristics(client, mode)
        # Raw original bytes are durable evidence even if the reference link
        # breaks. Source-agnostic M5 receiver/CRC ownership stays elsewhere.
        with raw.open("x", encoding="utf-8") as handle:
            _json_line(handle, {
                "event": "session_start", "mode": "repone_reference",
                "device_identifier": device_id,
                "characteristics": list(required), "capture_mode": mode,
                "time_utc": datetime.now(timezone.utc).isoformat(),
                **_observed(),
                "safety": "notification-only; no vendor characteristic writes",
            })
            handle.flush()

            def received(sender, data) -> None:
                nonlocal count, callback_error
                try:
                    uuid = sender.uuid.lower()
                    if uuid not in required:
                        return
                    original = bytes(data)
                    count += 1
                    _json_line(handle, {
                        "event": "notification", "characteristic_uuid": uuid,
                        "length": len(original), "hex": original.hex(), **_observed(),
                    })
                    # Isolated receiver process: no Tk callback or M5 raw file access.
                    if uuid == SUMMARY_UUID:
                        summary = decode_summary(original)
                        print(event_tag + " SUMMARY " + json.dumps({
                            "device_rep_id": summary["device_rep_id"],
                            "rep_number": summary["rep_number"],
                            "mean_velocity_m_s": summary["mean_velocity_m_s"],
                            "peak_velocity_m_s": summary["peak_velocity_m_s"],
                            "rom_m": summary["rom_m"],
                            "duration_s": summary["duration_s"],
                            "expected_bulk": summary["sample_count"],
                            "peak_height_mm": summary["peak_height_mm"],
                            "peak_location_pct": summary["peak_location_pct"],
                            "time_to_peak_velocity_ms": summary["time_to_peak_velocity_ms"],
                        }), flush=True)
                        handle.flush()
                    elif uuid == BULK_UUID:
                        bulk = decode_bulk(original)
                        rep_id = bulk["device_rep_id"]
                        bulk_counts[rep_id] = bulk_counts.get(rep_id, 0) + 1
                        if bulk_counts[rep_id] == 1 or bulk_counts[rep_id] % 20 == 0:
                            print(f"REPONE_EVENT BULK {rep_id} {bulk_counts[rep_id]}", flush=True)
                    if count % 64 == 0:
                        handle.flush()
                except Exception as exc:
                    callback_error = f"{type(exc).__name__}: {exc}"
                    stop.set()

            subscribed = []
            try:
                for uuid in required:
                    await client.start_notify(uuid, received)
                    subscribed.append(uuid)
                print(event_tag + " READY", flush=True)
                deadline = None if seconds is None else time.monotonic() + seconds
                while not stop.is_set() and (deadline is None or time.monotonic() < deadline):
                    if not client.is_connected:
                        raise ConnectionError("RepOne BLE link dropped during capture")
                    await asyncio.sleep(0.05 if deadline is None else min(0.05, max(0, deadline - time.monotonic())))
                if mode == "summary" and not stop.is_set():
                    error = "reference watchdog expired before coordinated STOP"
                elif not client.is_connected:
                    error = "RepOne BLE link dropped during capture"
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
            finally:
                for uuid in reversed(subscribed):
                    try:
                        await client.stop_notify(uuid)
                    except Exception as exc:
                        if error is None:
                            error = f"stop_notify {type(exc).__name__}: {exc}"
                if error is None and callback_error is not None:
                    error = callback_error
                _json_line(handle, {
                    "event": "session_end", "count": count, "error": error,
                    "time_utc": datetime.now(timezone.utc).isoformat(), **_observed(),
                })
                handle.flush()
                os.fsync(handle.fileno())

    analysis = analyze_capture_file(raw)
    if mode == "summary":
        reps = analysis["reps"]
        for rep in reps:
            # Absence of a deliberately unrequested trajectory is not a failure.
            rep["sample_count_match"] = None
            rep["bulk_minus_summary_count"] = None
        summaries = sorted((r["summary"] for r in reps if r["summary"]),
                           key=lambda r: r["host_time_monotonic_ns"] or 0)
        duplicate = any(r["summary_notifications_received"] != 1 for r in reps)
        gaps = any((b["rep_number"] - a["rep_number"]) % 65536 != 1
                   for a, b in zip(summaries, summaries[1:]))
        verdict = ("INCOMPLETE" if error or analysis["parse_errors"] or not summaries
                   else "REVIEW" if duplicate or gaps else "SUMMARIES_CAPTURED")
        analysis["summary_checks"] = {"duplicate_rep_ids": duplicate, "rep_number_gap": gaps}
        analysis["notes"] = ["Summary-only capture; trajectory not requested.",
                             "Notification arrival time is not device rep-end time; completeness and timing are not independently guaranteed."]
    else:
        missing_bulk = any(
            rep["summary"] is None or rep["sample_count_match"] is not True
            or rep["bulk"]["sample_id_contiguous_in_arrival_order"] is not True
            or rep["bulk"]["duplicate_sample_ids"]
            or rep["bulk"]["time_monotonic"] is not True
            for rep in analysis["reps"]
        )
        verdict = ("INCOMPLETE" if error or analysis["parse_errors"] or count == 0
                   or missing_bulk else "CAPTURED_UNVERIFIED")
    report = {
        "capture_type": "repone_reference", "capture_mode": mode, "integrity": verdict,
        "trajectory_status": "NOT_REQUESTED" if mode == "summary" else "DIAGNOSTIC",
        "raw_file": raw.name, "notification_count": count,
        "error": error, "analysis": analysis,
    }
    with report_file.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    print(f"{event_tag} FINALIZED {verdict} notifications={count}", flush=True)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device-id", required=True,
                        help="Selected RepOne macOS BLE identifier")
    parser.add_argument("--prefix", type=Path, required=True,
                        help="Trial prefix shared with the independently recorded M5 trial")
    duration = parser.add_mutually_exclusive_group()
    duration.add_argument("--seconds", type=float, default=MAX_SECONDS)
    duration.add_argument("--until-stop", action="store_true")
    parser.add_argument("--mode", choices=("summary", "bulk"), default="bulk")
    parser.add_argument("--stdin-stop", action="store_true")
    args = parser.parse_args()
    if args.until_stop and (args.mode != "summary" or not args.stdin_stop):
        parser.error("open-ended reference requires summary mode and stdin STOP")
    stop = threading.Event()
    if args.stdin_stop:
        # Reuse the proven raw-fd STOP reader; Python buffered stdin in a daemon
        # caused an actual macOS receiver shutdown crash on 23 November.
        from capture_fifo_v4 import watch_stdin_stop
        threading.Thread(target=watch_stdin_stop,
                         args=(stop, sys.stdin.fileno(), args.until_stop), daemon=True).start()
    asyncio.run(capture_reference(args.device_id, args.prefix, None if args.until_stop else args.seconds, stop, mode=args.mode))


if __name__ == "__main__":
    main()
