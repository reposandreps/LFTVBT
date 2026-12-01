#!/usr/bin/env python3
"""Capture unmodified BMI270 register counts over BLE as a local CSV.

Protocol v2 carries 1–8 consecutive 20-byte raw samples per notification.
The microsecond time is when the ESP32 finished each register read, NOT the
BMI270's internal sample timestamp. Sequence gaps indicate lost data.
"""
import argparse
import asyncio
import csv
import datetime as dt
import struct
from pathlib import Path

from bleak import BleakClient, BleakScanner

SERVICE = "137a4a00-42a6-44d6-987e-b310174d0001"
DATA = "137a4a00-42a6-44d6-987e-b310174d0002"
CONTROL = "137a4a00-42a6-44d6-987e-b310174d0003"
STATUS = "137a4a00-42a6-44d6-987e-b310174d0004"
CAL = "137a4a00-42a6-44d6-987e-b310174d0005"
SAMPLE = struct.Struct("<II6h")
STAT_V1 = struct.Struct("<BBHIIII")
STAT_V2 = struct.Struct("<BBHIIIIHBBII")
REFERENCE = struct.Struct("<BB6h")
CAL_RESULTS = {0: "none", 1: "running", 2: "success",
               3: "motion rejected", 4: "timed out"}


def show_status(buffer: bytes, label: str) -> None:
    if len(buffer) < STAT_V1.size:
        print(f"{label}: unexpected status length {len(buffer)}")
        return
    version, mode, poll_hz, emitted, qlost, failures, uptime = STAT_V1.unpack_from(buffer)
    print(f"{label}: protocol={version} mode={mode} poll target={poll_hz} Hz "
          f"emitted={emitted} queue drops={qlost} failed BLE sends={failures} "
          f"uptime={uptime / 1000:.1f}s")
    if version >= 2 and len(buffer) >= STAT_V2.size:
        *_, mtu, cal_result, last_cmd, attempts, frames = STAT_V2.unpack_from(buffer)
        print(f"  MTU={mtu}, calibration={CAL_RESULTS.get(cal_result, cal_result)}, "
              f"attempts={attempts}, frames={frames}, "
              f"last command={chr(last_cmd) if last_cmd else '-'}")


async def capture(seconds: float, path: Path) -> None:
    print("Scanning for OpenVBT-S3 service...")
    device = await BleakScanner.find_device_by_filter(
        lambda d, adv: SERVICE in [s.lower() for s in adv.service_uuids]
        or "openvbt-s3" in (d.name or "").lower(),
        timeout=15,
    )
    if device is None:
        raise RuntimeError("StickS3 not found. Check power and BLE advertising.")

    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    gaps = 0
    previous = None
    previous_us = None
    wrap = 0
    notifications = 0
    bad_payloads = 0
    with path.open("w", newline="") as fp:
        writer = csv.writer(fp)
        writer.writerow(["recv_utc", "sequence", "host_read_us32", "host_read_us64",
                         "ax_raw", "ay_raw", "az_raw", "gx_raw", "gy_raw", "gz_raw"])

        def on_data(_sender, payload):
            nonlocal count, gaps, previous, previous_us, wrap, notifications, bad_payloads
            notifications += 1
            if not payload or len(payload) % SAMPLE.size:
                bad_payloads += 1
                if bad_payloads <= 3:
                    print(f"Unexpected packet size: {len(payload)} bytes")
                return
            received_at = dt.datetime.now(dt.timezone.utc).isoformat()
            for seq, timestamp, *axes in SAMPLE.iter_unpack(payload):
                if previous is not None and seq != (previous + 1) & 0xFFFFFFFF:
                    missing = (seq - previous - 1) & 0xFFFFFFFF
                    gaps += missing
                    if gaps <= 8:
                        print(f"Sequence gap after {previous}: {missing} samples")
                if previous_us is not None and timestamp < previous_us:
                    wrap += 1 << 32
                previous, previous_us = seq, timestamp
                writer.writerow([received_at, seq, timestamp, wrap + timestamp, *axes])
                count += 1

        async with BleakClient(device) as client:
            print("Connected to StickS3")
            try:
                show_status(bytes(await client.read_gatt_char(STATUS)), "Initial")
                cal = bytes(await client.read_gatt_char(CAL))
                if len(cal) == REFERENCE.size:
                    ver, valid, *refs = REFERENCE.unpack(cal)
                    print(f"Calibration v{ver} valid={valid}, raw stationary refs={refs}")
                await client.start_notify(DATA, on_data)
                await client.write_gatt_char(CONTROL, b"S", response=True)
                print(f"Recording {seconds:.1f}s...")
                await asyncio.sleep(seconds)
            finally:
                try:
                    await client.write_gatt_char(CONTROL, b"X", response=True)
                except Exception as exc:
                    print(f"WARNING: stop command failed: {exc}")
                await asyncio.sleep(0.5)  # drain queued notifications
                try:
                    show_status(bytes(await client.read_gatt_char(STATUS)), "Final")
                except Exception as exc:
                    print(f"WARNING: status read failed: {exc}")
                try:
                    await client.stop_notify(DATA)
                except Exception as exc:
                    print(f"WARNING: stop_notify failed: {exc}")
    print(f"Saved {count} raw samples ({notifications} notifications) to {path}")
    print(f"Sequence gaps: {gaps} / {count + gaps} "
          f"({100 * gaps / max(1, count + gaps):.2f}%); bad payloads={bad_payloads}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=30.0)
    parser.add_argument("--out", type=Path, default=Path("openvbt_capture.csv"))
    args = parser.parse_args()
    if args.seconds <= 0:
        parser.error("--seconds must be positive")
    asyncio.run(capture(args.seconds, args.out))


if __name__ == "__main__":
    main()
