"""Read-only stationary IMU QA from a *verified* v4 FIFO capture.

This is a per-session baseline for analysis, not an IMU hardware trim or a
six-degree-of-freedom orientation solution. Preserve raw data and anchors.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import struct
import tempfile
from pathlib import Path

from fifo_v4_preview import anchor_rate, check_saved_integrity, read_result

FRAME = struct.Struct('<B6h')
# Pinned M5Unified BMI270 conversion-path defaults. Must be confirmed by
# reading actual ACC_RANGE/GYR_RANGE registers before accuracy claims.
ACCEL_G_PER_COUNT = 8.0 / 32768.0
GYRO_DPS_PER_COUNT = 2000.0 / 32768.0


def analyze_stationary(prefix, *, start_s=0.5, duration_s=3.0):
    """Analyze full-resolution raw gyro XYZ / accel XYZ without altering files.

    A calibration record is issued only when the *original v4 receiver* issued
    integrity PASS and the current raw bytes still match its terminal CRC.
    Separate those transport checks from our heuristic stationarity verdict.
    """
    prefix = Path(prefix)
    result = read_result(prefix)
    if not result:
        raise ValueError('No terminal v4 receiver result')
    good, reason = check_saved_integrity(prefix, result)
    if not good:
        raise ValueError('Capture integrity not qualified: ' + reason)
    if start_s < 0 or duration_s < 2:
        raise ValueError('Need a stationary window of at least 2 seconds')
    raw = prefix.with_suffix('.fifo.bin').read_bytes()
    if len(raw) % FRAME.size:
        raise ValueError('Raw length is not a whole frame')
    n = len(raw) // FRAME.size
    rate, anchor_count = anchor_rate(prefix.with_suffix('.anchors.jsonl'), n)
    hz = rate or float(result['last_status']['odr_hz'])
    if not 300 <= hz <= 1800:
        raise ValueError('Invalid stationary time scale')
    i0, i1 = round(start_s * hz), round((start_s+duration_s) * hz)
    if i1 > n:
        raise ValueError('Not enough samples for requested stationary interval')
    if i1 - i0 < 400:
        raise ValueError('Stationary interval too short')
    means = [0.0] * 6
    m2 = [0.0] * 6
    count = 0
    for i in range(i0, i1):
        header, *channels = FRAME.unpack_from(raw, i * FRAME.size)
        if header != 0x8c:
            raise ValueError(f'Invalid FIFO frame at sample {i}')
        count += 1
        for j, val in enumerate(channels):
            delta = val - means[j]
            means[j] += delta / count
            m2[j] += delta * (val - means[j])
    std = [math.sqrt(max(0, s/count)) for s in m2]
    gyro_bias_dps = [v*GYRO_DPS_PER_COUNT for v in means[:3]]
    gyro_noise_rms_dps = math.sqrt(sum((x*GYRO_DPS_PER_COUNT)**2 for x in std[:3]))
    accel_noise_rms_g = math.sqrt(sum((x*ACCEL_G_PER_COUNT)**2 for x in std[3:]))
    gravity_g = [x*ACCEL_G_PER_COUNT for x in means[3:]]
    gravity_norm_g = math.sqrt(sum(x*x for x in gravity_g))
    gravity_unit = [x/gravity_norm_g for x in gravity_g] if gravity_norm_g else None
    problems = []
    # Conservative screening heuristics, not laboratory-grade validation.
    if gyro_noise_rms_dps > 3.0:
        problems.append('gyro movement/noise exceeds 3 deg/s RMS')
    if accel_noise_rms_g > 0.05:
        problems.append('acceleration movement/noise exceeds 0.05 g RMS')
    if max(map(abs, gyro_bias_dps)) > 5.0:
        problems.append('nonzero rotation too large for a stationary gyro bias')
    if not 0.80 <= gravity_norm_g <= 1.20:
        problems.append('measured gravity magnitude inconsistent with 1 g')
    return {
        'kind': 'stationary_calibration',
        'schema_version': 1,
        'capture_session': result['session'],
        'capture_crc32': result['last_status']['crc32'],
        'capture_integrity': 'PASS',
        'stationary_qc': 'REVIEW' if problems else 'PASS',
        'qc_warnings': problems,
        'window_seconds': [start_s, start_s+duration_s],
        'window_samples': count,
        'rate_hz_estimated': round(hz, 4),
        'timing_basis': 'fifo-anchor cadence estimate' if rate else 'nominal v4 STATUS ODR',
        'anchor_count': anchor_count,
        'gyro_bias_counts_xyz': [round(x, 4) for x in means[:3]],
        'gyro_bias_dps_xyz_nominal': [round(x, 5) for x in gyro_bias_dps],
        'gyro_noise_rms_dps_nominal': round(gyro_noise_rms_dps, 5),
        'accel_mean_counts_xyz': [round(x, 4) for x in means[3:]],
        'accel_noise_rms_g_nominal': round(accel_noise_rms_g, 6),
        'initial_gravity_direction_sensor_xyz': [round(x, 7) for x in gravity_unit] if gravity_unit else None,
        'gravity_magnitude_g_nominal': round(gravity_norm_g, 6),
        'scale_provenance': 'M5Unified BMI270 assumed +/-8g, +/-2000 dps; actual range registers not verified',
        'limitations': 'No world yaw or full accelerometer bias from one static orientation; not applied to source samples',
    }


def save_calibration(prefix, report):
    """Atomic sidecar only; native .fifo.bin/.anchors/.state/.result are untouched."""
    target = Path(prefix).with_suffix('.calibration.json')
    target.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', dir=target.parent, suffix='.tmp',
                                         prefix=target.name+'.', delete=False) as f:
            name = f.name
            json.dump(report, f, indent=2, sort_keys=True, allow_nan=False)
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, target)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prefix', type=Path, help='Verified existing v4 capture prefix')
    parser.add_argument('--save', action='store_true', help='write .calibration.json sidecar')
    args = parser.parse_args()
    report = analyze_stationary(args.prefix)
    if args.save:
        print('sidecar', save_calibration(args.prefix, report))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
