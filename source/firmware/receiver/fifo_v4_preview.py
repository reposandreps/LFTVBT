"""Read-only, bounded decimation of native v4 raw files for operator plots.

Never writes or alters the capture; plot time is estimated, not a measured
per-frame timestamp. Final capture integrity belongs to v4_recovery.py.
"""
from __future__ import annotations

import json
import math
import struct
import zlib
from pathlib import Path

FRAME = struct.Struct('<B6h')  # BMI270 0x8c: gyro xyz then accel xyz
MAX_VIEW_POINTS = 900


def capture_paths(prefix):
    p = Path(prefix)
    return (p.with_suffix('.fifo.bin'), p.with_suffix('.anchors.jsonl'),
            p.with_suffix('.result.json'))


def anchor_rate(anchors_path, frames):
    """Return approximate Hz from observed ESP32 FIFO-read anchors, if valid.

    Source anchors attach to FIFO blocks, not individual samples. The fit
    estimates *cadence* only; it cannot determine an absolute sample phase.
    The source 32-bit micros clock may wrap; unsigned modular delta applies.
    """
    if not anchors_path.exists():
        return None, 0
    anchors = []
    for line in anchors_path.read_text().splitlines():
        if line.strip():
            a = json.loads(line)
            if a.get('start', -1) < frames * FRAME.size:
                anchors.append(a)
    if len(anchors) < 2:
        return None, len(anchors)
    a, b = anchors[0], anchors[-1]
    df = (int(b['start']) - int(a['start'])) / FRAME.size
    dt = (int(b['fifo_end_us']) - int(a['fifo_end_us'])) % (1 << 32)
    if df <= 0 or not 0 < dt < 120_000_000:
        return None, len(anchors)
    hz = df * 1_000_000 / dt
    if not 300 <= hz <= 1800:
        return None, len(anchors)
    return hz, len(anchors)



def integrate_relative_velocity(raw, plotted_indexes, hz):
    """Naive, unfiltered *sensor-frame* delta-v for UI inspection only.

    Subtract the first 0.5s acceleration mean, assume the device was still
    then, use the initial measured gravity magnitude as 1g for a provisional
    counts->m/s² factor, and sum every source frame at estimated cadence.
    This is not gravity/orientation compensation, world velocity, VBT, or
    a motion reconstruction. Never replace / modify the recorded raw bytes.
    """
    frames = len(raw) // FRAME.size
    reference_frames = min(frames, max(1, round(hz * 0.5)))
    if reference_frames < 40:
        return None, 'Need 0.5 s of initial stationary data for a velocity preview'
    sums = [0.0, 0.0, 0.0]
    accel = []
    for i in range(reference_frames):
        h, _, _, _, ax, ay, az = FRAME.unpack_from(raw, i * FRAME.size)
        if h != 0x8c:
            raise ValueError(f'bad BMI270 frame at index {i}')
        a = (ax, ay, az)
        accel.append(a)
        for axis in range(3):
            sums[axis] += a[axis]
    baseline = [x / reference_frames for x in sums]
    gravity_counts = math.sqrt(sum(x*x for x in baseline))
    if not 1000 <= gravity_counts <= 20000:
        return None, 'Initial gravity reference outside plausible raw-count range'
    noise = math.sqrt(sum(sum((a[k]-baseline[k])**2 for k in range(3))
                          for a in accel)/reference_frames)
    motion_warning = ('Initial 0.5s moved; zero reference unreliable'
                      if noise > gravity_counts * 0.025 else None)
    # Scale inferred from the measured initial 1g vector, not a verified
    # hardware register read. A different starting acceleration biases it.
    scale = 9.80665 / gravity_counts / hz
    values = [[], [], []]
    integral = [0.0, 0.0, 0.0]
    next_index = 0
    for i in range(frames):
        h, _, _, _, ax, ay, az = FRAME.unpack_from(raw, i * FRAME.size)
        if h != 0x8c:
            raise ValueError(f'bad BMI270 frame at index {i}')
        for axis, count in enumerate((ax, ay, az)):
            integral[axis] += (count-baseline[axis]) * scale
        if next_index < len(plotted_indexes) and i == plotted_indexes[next_index]:
            for axis in range(3):
                values[axis].append(integral[axis])
            next_index += 1
    assert next_index == len(plotted_indexes)
    return values, motion_warning


def preview(prefix, *, live=False, max_points=MAX_VIEW_POINTS):
    """Decode only for display; any sampled header defect is visible as error.

    Read one <=60s source file (<1MiB) per UI refresh. Raw acquisition runs in
    a separate process, so a plot stall cannot block BLE or fsync/ACK.
    """
    raw, anchors, _ = capture_paths(prefix)
    if not raw.exists():
        return None
    data = raw.read_bytes()
    n = len(data) // FRAME.size
    if n == 0:
        return None
    if not live and len(data) != n * FRAME.size:
        raise ValueError('incomplete 13-byte FIFO frame in saved trial')
    if not live and any(data[i] != 0x8c for i in range(0, n * 13, 13)):
        raise ValueError('unsupported or misaligned BMI270 FIFO frame')
    first = max(0, n - 8 * 800) if live else 0
    step = max(1, math.ceil((n - first) / max_points))
    indexes = list(range(first, n, step))
    series = [[] for _ in range(6)]
    for i in indexes:
        h, gx, gy, gz, ax, ay, az = FRAME.unpack_from(data, i * FRAME.size)
        if h != 0x8c:
            raise ValueError(f'bad BMI270 frame header at frame {i}')
        for values, v in zip(series, (ax, ay, az, gx, gy, gz)):
            values.append(v)
    hz, count = anchor_rate(anchors, n) if not live else (None, 0)
    estimated_hz = hz or 800.0
    velocity, velocity_warning = integrate_relative_velocity(data[:n*FRAME.size],
                                                             indexes, estimated_hz)
    return {
        'times': [i / estimated_hz for i in indexes],
        'series': series,
        'velocity': velocity, 'velocity_warning': velocity_warning,
        'frames': n, 'bytes': len(data),
        'plotted': len(indexes), 'anchors': count,
        'hz': estimated_hz,
        'timing': ('estimated from FIFO-read host anchors'
                   if hz else 'provisional nominal 800 Hz'),
    }


def read_result(prefix):
    _, _, path = capture_paths(prefix)
    if not path.exists():
        return None
    return json.loads(path.read_text())


def check_saved_integrity(prefix, result):
    """Recheck saved bytes against the receiver's *previously issued* verdict.

    This proves present disk content still matches the recorded device CRC;
    it does not contact the device or requalify a failed collection.
    """
    if result.get('integrity') != 'PASS' or result.get('error') is not None:
        return False, 'The original receiver did not issue PASS'
    raw, anchors, _ = capture_paths(prefix)
    state_path = Path(prefix).with_suffix('.state.json')
    if not raw.is_file() or not anchors.is_file() or not state_path.is_file():
        return False, 'Missing native capture artifact(s)'
    try:
        status = result['last_status']
        state = json.loads(state_path.read_text())
        contents = raw.read_bytes()
        checksum = zlib.crc32(contents)
        if (status['mode'] == 5 and result['session'] == status['session']
                == state['session'] and state['version'] == 4
                and len(contents) == status['produced'] == status['acknowledged']
                == state['acked_offset'] and checksum == status['crc32']
                == state['crc32']):
            return True, f'{len(contents):,} bytes and CRC32 rechecked against terminal v4 result'
    except (KeyError, TypeError, ValueError, OSError, json.JSONDecodeError):
        pass
    return False, 'Saved raw byte count, CRC32 or checkpoint no longer matches final result'
