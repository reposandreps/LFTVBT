"""Offline timing reconstruction: BLE fragmentation, sensor rollover and fail-closed cases."""
import json
import struct
import tempfile
from pathlib import Path

from analyze_fifo_timing import analyze


def fixture(root: Path):
    prefix=root/"capture"
    frame=lambda i: struct.pack("<B6h",0x8c,i,i+1,i+2,i+3,i+4,i+5)
    raw=frame(1)+frame(10)+frame(20)
    prefix.with_suffix(".fifo.bin").write_bytes(raw)
    rows=[
        {"seq":0,"fifo_host_read_end_us":10000,"sensor_tick24":0xFFFFF0,
         "sensor_read_start_us":10100,"sensor_read_end_us":10200,"length":10},
        {"seq":1,"fifo_host_read_end_us":10000,"sensor_tick24":0xFFFFF0,
         "sensor_read_start_us":10100,"sensor_read_end_us":10200,"length":16},
        {"seq":2,"fifo_host_read_end_us":11250,"sensor_tick24":0x000010,
         "sensor_read_start_us":11350,"sensor_read_end_us":11450,"length":13},
    ]
    prefix.with_suffix(".packets.jsonl").write_text(
        "".join(json.dumps(row)+"\n" for row in rows))
    anchors=[
        {"tick24":0xFFFFF0,"sensor_ticks_since_first":0,
         "host_us_since_first":0,"sensor_read_span_us":100},
        {"tick24":0x000010,"sensor_ticks_since_first":32,
         "host_us_since_first":1250,"sensor_read_span_us":100},
    ]
    prefix.with_suffix(".anchors.jsonl").write_text(
        "".join(json.dumps(row)+"\n" for row in anchors))
    return prefix,rows


with tempfile.TemporaryDirectory() as d:
    prefix,rows=fixture(Path(d))
    summary,csv_file,summary_file=analyze(prefix)
    assert summary["frames"]==3 and summary["fifo_reads"]==2
    assert summary["estimated_sensor_clock_hz"]==25600
    assert summary["estimated_frame_interval_us"]==1250
    assert summary["phase_spread_ticks"]==0
    assert len(csv_file.read_text().splitlines())==4
    assert summary_file.exists()

with tempfile.TemporaryDirectory() as d:
    prefix,rows=fixture(Path(d))
    rows[2]["seq"]=4  # BLE packet missing: forbid splicing across it
    prefix.with_suffix(".packets.jsonl").write_text(
        "".join(json.dumps(row)+"\n" for row in rows))
    try:analyze(prefix)
    except ValueError as e:assert "Missing BLE packet" in str(e)
    else:raise AssertionError("Missing BLE packet was accepted")

with tempfile.TemporaryDirectory() as d:
    prefix,_=fixture(Path(d))
    data=bytearray(prefix.with_suffix(".fifo.bin").read_bytes())
    data[0]=0x84  # accel-only record must not be silently called six-axis
    prefix.with_suffix(".fifo.bin").write_bytes(data)
    try:analyze(prefix)
    except ValueError as e:assert "Non-combined FIFO" in str(e)
    else:raise AssertionError("Unsupported FIFO frame was accepted")

print("Sensor timing: fragmented transport, rollover and fail-closed tests passed")
