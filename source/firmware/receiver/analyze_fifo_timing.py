#!/usr/bin/env python3
"""Reconstruct an ESTIMATED sample-time axis from loss-free BMI270 FIFO captures.

Inputs are the exact bytes and manifests written by capture_fifo_raw.py protocol
v3. Never overwrites original raw data. Fails closed if any BLE packet is absent
or if the FIFO contains anything but the validated 0x8C combined 13-byte frames.

The 24-bit BMI270 clock is synchronized to ODR, but is only read once per FIFO
drain. Per-frame sensor ticks are therefore an ESTIMATE inferred from 32 ticks
per sample at 800 Hz; absolute phase remains unqualified. Host-time conversion
uses the observed sensor-to-host clock ratio, not the nominal 39.0625 us/tick.
"""
import argparse
import csv
import json
import statistics
import struct
from pathlib import Path

FRAME = struct.Struct("<B6h")
TICKS_PER_FRAME_AT_800HZ = 32


def analyze(prefix: Path):
    packets_path = prefix.with_suffix(".packets.jsonl")
    anchors_path = prefix.with_suffix(".anchors.jsonl")
    fifo_path = prefix.with_suffix(".fifo.bin")
    packets = [json.loads(s) for s in packets_path.read_text().splitlines() if s]
    anchors = [json.loads(s) for s in anchors_path.read_text().splitlines() if s]
    raw = fifo_path.read_bytes()
    if not packets or not anchors:
        raise ValueError("Empty packet or anchor manifest")

    # Rebuild FIFO sensor-read blocks from ordered BLE packets.
    # Do not assume a FIFO read fits in one ATT notification.
    blocks = []
    offset = 0
    last_sequence = None
    current_key = None
    current_bytes = bytearray()
    def finish():
        nonlocal current_bytes
        if current_key is not None:
            if len(current_bytes) % FRAME.size:
                raise ValueError("Incomplete FIFO sensor frame")
            if any((current_bytes[j] & 0xFC) != 0x8C
                   for j in range(0, len(current_bytes), FRAME.size)):
                raise ValueError("Non-combined FIFO frame or misalignment detected")
            blocks.append((current_key, bytes(current_bytes)))
            current_bytes = bytearray()

    for packet in packets:
        seq = packet["seq"]
        if last_sequence is not None and seq != ((last_sequence + 1) & 0xFFFFFFFF):
            raise ValueError("Missing BLE packet; no timing interpolation permitted")
        last_sequence = seq
        if not all(k in packet for k in (
            "sensor_tick24","sensor_read_start_us","sensor_read_end_us",
            "fifo_host_read_end_us")):
            raise ValueError("Capture lacks v3 sensor clock anchors")
        n = packet["length"]
        if not 0 < n <= 512 or offset + n > len(raw):
            raise ValueError("Packet/raw byte-length mismatch")
        key = (packet["fifo_host_read_end_us"],packet["sensor_tick24"],
               packet["sensor_read_start_us"],packet["sensor_read_end_us"])
        if current_key is not None and key != current_key:
            finish()
        current_key = key
        current_bytes.extend(raw[offset:offset+n])
        offset += n
    finish()
    if offset != len(raw):
        raise ValueError("Extra FIFO bytes not described in packet manifest")
    if len(blocks) != len(anchors):
        raise ValueError("Sensor-anchor count does not match FIFO read blocks")

    cumulative = 0
    phases = []
    for (key, blob), anchor in zip(blocks, anchors):
        _,tick,_,_ = key
        if tick != anchor["tick24"]:
            raise ValueError("Anchor/packet ordering mismatch")
        if anchor["sensor_read_span_us"] > 100000:
            raise ValueError("Invalid sensor read interval")
        cumulative += len(blob) // FRAME.size
        phases.append(anchor["sensor_ticks_since_first"]
                      - TICKS_PER_FRAME_AT_800HZ * cumulative)

    tick_total = anchors[-1]["sensor_ticks_since_first"]
    host_total = anchors[-1]["host_us_since_first"]
    if tick_total <= 0 or host_total <= 0:
        raise ValueError("Too few clock anchors to estimate elapsed time")
    phase_median = round(statistics.median(phases))
    clock_hz = 1_000_000 * tick_total / host_total
    estimated_sample_hz = clock_hz / TICKS_PER_FRAME_AT_800HZ
    micros_per_tick = host_total / tick_total

    timed_path = prefix.with_suffix(".timed.csv")
    summary_path = prefix.with_suffix(".timing.json")
    index = 0
    with timed_path.open("w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["frame_index","estimated_sensor_ticks_since_first_anchor",
                         "estimated_host_us_since_first_anchor",
                         "ax_raw","ay_raw","az_raw","gx_raw","gy_raw","gz_raw"])
        for _, blob in blocks:
            for j in range(0, len(blob), FRAME.size):
                header, gx,gy,gz,ax,ay,az = FRAME.unpack_from(blob,j)
                index += 1
                ticks = phase_median + TICKS_PER_FRAME_AT_800HZ * index
                writer.writerow((index,ticks,round(ticks * micros_per_tick),
                                 ax,ay,az,gx,gy,gz))

    summary = {
        "status":"estimated_only_not_per_sample_hardware_timestamps",
        "frames":index,
        "fifo_reads":len(blocks),
        "ble_notifications":len(packets),
        "sensor_tick_resolution_nominal_us":39.0625,
        "estimated_sensor_clock_hz":round(clock_hz,3),
        "estimated_frame_rate_hz":round(estimated_sample_hz,3),
        "estimated_frame_interval_us":round(1_000_000/estimated_sample_hz,3),
        "sensor_tick_delta":tick_total,
        "host_us_delta":host_total,
        "phase_median_ticks":phase_median,
        "phase_spread_ticks":max(phases)-min(phases),
        "phase_max_deviation_ticks":max(abs(p-phase_median) for p in phases),
        "sensor_read_span_us_median":statistics.median(
            a["sensor_read_span_us"] for a in anchors),
        "sensor_read_span_us_max":max(a["sensor_read_span_us"] for a in anchors),
        "caveat":("Per-frame relative spacing assumes exactly 32 sensor ticks "
                  "between consecutive 800Hz FIFO frames and no unseen sensor "
                  "skips. The constant absolute phase comes from median FIFO "
                  "read anchors; its true sample-time offset is not proven. "
                  "Do not equate ESP32/BMI270 clocks with UTC."),
    }
    summary_path.write_text(json.dumps(summary,indent=2)+"\n")
    return summary, timed_path, summary_path


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--prefix",required=True,type=Path)
    args = cli.parse_args()
    summary,timed_path,meta_path=analyze(args.prefix)
    print(json.dumps(summary,indent=2))
    print("ESTIMATED_DATA",timed_path,"TIMING_REPORT",meta_path)


if __name__=="__main__":
    main()
