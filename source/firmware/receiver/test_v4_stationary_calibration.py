"""Stationary per-session QA: accept clean, reject moving, refuse invalid CRC."""
import json
import struct
import tempfile
import zlib
from pathlib import Path

from v4_stationary_calibration import analyze_stationary, save_calibration

FRAME = struct.Struct('<B6h')


def fixture(folder, name, *, moving=False):
    p = folder / name
    chunks = []
    # Five seconds nominal at 800 Hz. 0.5–3.5 s is the analysis window.
    for i in range(4000):
        gx = 2 + i%5-2
        gy = -3 + i%3-1
        gz = 1 + i%7-3
        ax = (i%9-4)*2
        ay = (i%11-5)*2
        az = 4096 + (i%7-3)*3
        if moving and 1000 < i < 2000:
            gx += 1500
            ax += 2200
        chunks.append(FRAME.pack(0x8c,gx,gy,gz,ax,ay,az))
    raw = b''.join(chunks)
    crc = zlib.crc32(raw)
    p.with_suffix('.fifo.bin').write_bytes(raw)
    with p.with_suffix('.anchors.jsonl').open('w') as f:
        for i in range(0,4000,100):
            f.write(json.dumps({'start':i*13,'fifo_end_us':1_000_000+i*1250})+'\n')
    p.with_suffix('.state.json').write_text(json.dumps({
        'version':4,'session':123,'acked_offset':len(raw),'crc32':crc}))
    result={'integrity':'PASS','error':None,'session':123,
            'last_status':{'session':123,'mode':5,'produced':len(raw),
                           'acknowledged':len(raw),'crc32':crc,'odr_hz':800}}
    p.with_suffix('.result.json').write_text(json.dumps(result))
    return p, raw

with tempfile.TemporaryDirectory() as directory:
    d = Path(directory)
    good, raw = fixture(d, 'still')
    report = analyze_stationary(good)
    assert report['capture_integrity'] == 'PASS'
    assert report['stationary_qc'] == 'PASS', report['qc_warnings']
    assert abs(report['gravity_magnitude_g_nominal']-1) < .02
    assert len(report['gyro_bias_dps_xyz_nominal']) == 3
    path = save_calibration(good, report)
    assert path.exists() and json.loads(path.read_text())['stationary_qc'] == 'PASS'
    assert good.with_suffix('.fifo.bin').read_bytes() == raw
    moving, _ = fixture(d, 'moving', moving=True)
    assert analyze_stationary(moving)['stationary_qc'] == 'REVIEW'
    moving.with_suffix('.fifo.bin').write_bytes(b'BAD' + moving.with_suffix('.fifo.bin').read_bytes()[3:])
    try:
        analyze_stationary(moving)
    except ValueError as exc:
        assert 'integrity' in str(exc)
    else:
        raise AssertionError('corrupt capture must not qualify')
    try:
        analyze_stationary(good, start_s=3, duration_s=3)
    except ValueError as exc:
        assert 'Not enough' in str(exc)
    else:
        raise AssertionError('short calibration must not be accepted')
print('PASS: stationary/calibration QC, motion rejection, CRC gating, sidecar isolation')
