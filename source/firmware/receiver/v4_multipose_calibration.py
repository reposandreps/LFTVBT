"""Three user-facing stationary calibration modes; raw v4 captures stay immutable.

A flat surface and StickS3 suffice to collect six approximate static poses.
This does NOT establish a lab-grade sensor alignment or gyro scale.
"""
from __future__ import annotations
import json
import math
import os
import tempfile
from pathlib import Path
from v4_stationary_calibration import analyze_stationary

POSES = {
    'basic': ('back',),
    'standard': ('back', 'long_edge', 'short_edge'),
    'extended': ('back', 'long_edge', 'short_edge',
                 'opposite_back', 'opposite_long_edge', 'opposite_short_edge'),
}
POSE_LABELS = {
    'back': 'Back flat on the surface (screen facing up)',
    'long_edge': 'Rest on one long edge',
    'short_edge': 'Rest on one short edge',
    'opposite_back': 'Opposite of back (screen downward; verify it rests securely)',
    'opposite_long_edge': 'Opposite long edge',
    'opposite_short_edge': 'Opposite short edge',
}

def _dot(a,b):
    return sum(x*y for x,y in zip(a,b))

def _unit(a):
    n=math.sqrt(_dot(a,a))
    return [v/n for v in a] if n>0 else None

def _pose_angles(vectors,labels):
    out=[]
    for i in range(len(labels)):
        for j in range(i+1,len(labels)):
            degrees=math.degrees(math.acos(max(-1.,min(1.,_dot(vectors[i],vectors[j])))))
            out.append({'pair':[labels[i],labels[j]],'angle_deg':round(degrees,2)})
    return out

def build_profile(mode, captures):
    """Combine independently CRC-qualified five-second captures by pose label.

    A three-pose profile is QC only; six reasonably orthogonal, opposing poses
    can estimate diagonal gain/offset, with explicit conditioning checks.
    """
    if mode not in POSES:
        raise ValueError(f'Unknown calibration mode {mode!r}')
    labels=POSES[mode]
    if set(captures) != set(labels):
        raise ValueError('Calibrations must have precisely the requested poses')
    poses={pose:analyze_stationary(captures[pose]) for pose in labels}
    warnings=[]
    for pose,reading in poses.items():
        if reading['stationary_qc']!='PASS':
            warnings.append(f'{pose}: motion/noise detected; re-record this pose')
    directions=[poses[pose]['initial_gravity_direction_sensor_xyz'] for pose in labels]
    if any(v is None for v in directions):
        warnings.append('Invalid zero-length gravity vector')
    axis_map=[]
    if not any(v is None for v in directions):
        for i,pose in enumerate(labels[:min(3,len(labels))]):
            dominant=max(range(3),key=lambda idx:abs(directions[i][idx]))
            axis_map.append(dominant)
        if len(set(axis_map))!=len(axis_map):
            warnings.append('Three basic poses do not expose three distinct IMU axes')
        for i in range(len(axis_map)):
            if abs(directions[i][axis_map[i]]) < 0.80:
                warnings.append(f'{labels[i]}: dominant gravity axis is weak; case may be tilted')
            for j in range(i+1,len(axis_map)):
                if abs(_dot(directions[i],directions[j]))>0.35:
                    warnings.append(f'{labels[i]}/{labels[j]} are not sufficiently perpendicular')
        if mode=='extended':
            for i in range(3):
                if abs(directions[i][axis_map[i]])<0.95:
                    warnings.append(f'{labels[i]} not aligned enough for per-axis gain fit')
                if abs(directions[i+3][axis_map[i]])<0.95:
                    warnings.append(f'{labels[i+3]} not aligned enough for per-axis gain fit')
                if _dot(directions[i],directions[i+3])> -0.95:
                    warnings.append(f'{labels[i+3]} not opposite {labels[i]}')

    # Gyro zero bias is refreshed per trial; this is one multi-pose summary.
    gyro=[sum(poses[p]['gyro_bias_counts_xyz'][i] for p in labels)/len(labels)
          for i in range(3)]
    accel_fit=None
    if mode=='extended' and not warnings:
        # Use only dominant components of approximate + and - gravity along
        # each chip axis. Axis labels are inferred from the observed gravity.
        bias=[None]*3; sensitivity=[None]*3
        for i,axis in enumerate(axis_map):
            a=poses[labels[i]]['accel_mean_counts_xyz'][axis]
            b=poses[labels[i+3]]['accel_mean_counts_xyz'][axis]
            bias[axis]=round((a+b)/2,4)
            sensitivity[axis]=round(abs(a-b)/2,4)
            if not 3000 <= sensitivity[axis] <= 5100:
                warnings.append('Implausible calibrated sensitivity; verify actual accelerometer range')
        if not warnings:
            accel_fit={
                'model':'diagonal accelerometer offset/sensitivity from opposing poses',
                'bias_counts_xyz':bias,
                'counts_per_g_xyz':sensitivity,
                'warnings':'Not a full misalignment/cross-axis calibration',
            }
    temperatures=[{'pose':p,'sensor_temperature':
                  _temperature_from_capture(captures[p])} for p in labels]
    return {
        'kind':'multi_pose_stationary_calibration',
        'schema_version':1,
        'mode':mode,
        'pose_order':list(labels),
        'source_prefixes':{p:str(Path(captures[p])) for p in labels},
        'poses':poses,
        'gyro_bias_counts_xyz_mean':[round(x,4) for x in gyro],
        'axis_map_from_gravity':axis_map,
        'measured_pair_angles':_pose_angles(directions,labels) if all(v is not None for v in directions) else [],
        'accelerometer_fit':accel_fit,
        'temperature_by_pose':temperatures,
        'stationary_qc':'PASS' if not warnings else 'REVIEW',
        'qc_warnings':warnings,
        'reference':'stationary only (1 g magnitude, zero angular velocity)',
        'bosch_nominal':'use selected register-derived scale; zero device-specific offset prior, fit observed offset',
        'temperature_policy':'log chip Celsius; no unsigned universal Bosch temperature slope applied',
        'bosch_offset_drift_specification': {
            'accelerometer_mg_per_kelvin_max_abs':0.25,
            'gyroscope_dps_per_kelvin_max_abs':0.02,
            'meaning':'datasheet limits, not device-specific signed coefficients; NOT applied',
        },
    }

def _temperature_from_capture(prefix):
    p=Path(prefix).with_suffix('.result.json')
    data=json.loads(p.read_text())
    return data.get('sensor_temperature')

def save_profile(path, profile):
    """Atomic derived sidecar; never rewrites source .fifo.bin or anchors."""
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    tempname=None
    try:
        with tempfile.NamedTemporaryFile('w',delete=False,prefix=path.name+'.',suffix='.tmp',dir=path.parent) as f:
            tempname=f.name
            json.dump(profile,f,indent=2,sort_keys=True,allow_nan=False)
            f.write('\n');f.flush();os.fsync(f.fileno())
        os.replace(tempname,path)
    finally:
        if tempname and os.path.exists(tempname):os.unlink(tempname)
    return path
