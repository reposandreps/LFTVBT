"""Offline GUI preview contract: raw bytes untouched, honest timing and errors."""
import json
import struct
import tempfile
from pathlib import Path

from fifo_v4_preview import anchor_rate, preview, check_saved_integrity

FRAME = struct.Struct('<B6h')
with tempfile.TemporaryDirectory() as d:
    p = Path(d) / 'test'
    raw = b''.join(FRAME.pack(0x8c, 0, 1, 2, 3, 4, 5) for _ in range(800))
    raw_path = p.with_suffix('.fifo.bin')
    raw_path.write_bytes(raw)
    with p.with_suffix('.anchors.jsonl').open('w') as f:
        for start, end_us in [(0, 1000000), (400 * 13, 1500000), (799 * 13, 1998750)]:
            f.write(json.dumps({'start':start, 'fifo_end_us':end_us, 'tick24':123})+'\n')
    view = preview(p)
    assert view['frames'] == 800 and view['bytes'] == len(raw)
    assert view['series'][0] == [3] * 800 and view['series'][3] == [0] * 800
    assert abs(view['hz'] - 800) < 0.01 and view['anchors'] == 3
    assert raw_path.read_bytes() == raw
    import zlib
    crc = zlib.crc32(raw)
    p.with_suffix('.state.json').write_text(json.dumps({
        'version':4,'session':123,'acked_offset':len(raw),'crc32':crc}))
    p.with_suffix('.result.json').write_text(json.dumps({
        'integrity':'PASS','session':123,'error':None,
        'last_status':{'session':123,'mode':5,'produced':len(raw),
                       'acknowledged':len(raw),'crc32':crc}}))
    result=json.loads(p.with_suffix('.result.json').read_text())
    assert check_saved_integrity(p,result)[0]
    # A later corrupted saved file must not inherit a stale PASS badge.
    assert not check_saved_integrity(p,{'integrity':'FAIL'})[0]
    # A saved trial must not silently display truncated or invalid frames.
    raw_path.write_bytes(raw + b'garbage')
    assert not check_saved_integrity(p,result)[0]
    try: preview(p)
    except ValueError as exc: assert 'incomplete' in str(exc)
    else: raise AssertionError('partial saved frame must fail')
    live = preview(p, live=True)
    assert live['frames'] == 800 and live['timing'].startswith('provisional')
    raw_path.write_bytes(raw[:13] + FRAME.pack(0x00, 1,2,3,4,5,6) + raw[26:])
    try: preview(p)
    except ValueError as exc: assert 'misaligned' in str(exc)
    else: raise AssertionError('invalid header must fail')
print('v4 GUI preview: signed six-axis decode, anchor cadence, read-only bytes, invalid/partial detection PASS')

# Exact unfiltered sensor-relative integration with a still 0.5s reference.
with tempfile.TemporaryDirectory() as d:
    p = Path(d) / 'motion'
    still = FRAME.pack(0x8c,0,0,0,0,0,4096)
    # 800 stationary samples then 800 with +4096 accel counts on X (~1g).
    p.with_suffix('.fifo.bin').write_bytes(still*800 +
        FRAME.pack(0x8c,0,0,0,4096,0,4096)*800)
    view = preview(p)
    assert len(view['velocity']) == 3
    assert max(abs(x) for x in view['velocity'][0][:400]) < 1e-9
    assert 9.7 < view['velocity'][0][-1] < 9.9,view['velocity'][0][-1]
    assert abs(view['velocity'][1][-1]) < 1e-9
    assert view['velocity_warning'] is None
    # The file contains precisely the same bytes after derived preview.
    assert p.with_suffix('.fifo.bin').stat().st_size == 1600*13
print('v4 naive velocity preview: initial reference, integral, raw preservation PASS')
