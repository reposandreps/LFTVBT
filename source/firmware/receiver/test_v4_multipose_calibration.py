"""Three modes from fully CRC-qualified raw capture files, no hardware."""
import json
import math
import struct
import tempfile
import zlib
from pathlib import Path

from v4_multipose_calibration import POSES,build_profile,save_profile

FRAME=struct.Struct('<B6h')
BASE={'back':(0,0,1),'long_edge':(1,0,0),'short_edge':(0,1,0),
      'opposite_back':(0,0,-1),'opposite_long_edge':(-1,0,0),
      'opposite_short_edge':(0,-1,0)}
BIAS=(17,-23,12)
SCALE=(4030,4140,4070)

def fixture(root,pose,*,vector=None,session=4,temperature=29.5):
    direction=vector or BASE[pose]
    p=root/pose
    samples=[]
    for i in range(4000):
        g=[4+i%5-2,-3+i%3-1,2+i%7-3]
        accel=[round(BIAS[j]+direction[j]*SCALE[j]+(i%9-4)) for j in range(3)]
        samples.append(FRAME.pack(0x8c,*g,*accel))
    raw=b''.join(samples)
    crc=zlib.crc32(raw)
    p.with_suffix('.fifo.bin').write_bytes(raw)
    with p.with_suffix('.anchors.jsonl').open('w') as f:
        for i in range(0,4000,100):
            f.write(json.dumps({'start':i*13,'fifo_end_us':1_000_000+i*1250})+'\n')
    p.with_suffix('.state.json').write_text(json.dumps({'version':4,'session':session,'acked_offset':len(raw),'crc32':crc}))
    report={'integrity':'PASS','error':None,'session':session,
            'last_status':{'session':session,'mode':5,'produced':len(raw),'acknowledged':len(raw),
                           'crc32':crc,'odr_hz':800},
            'sensor_temperature':{'start_c':temperature,'end_c':temperature+0.2}}
    p.with_suffix('.result.json').write_text(json.dumps(report))
    return p

with tempfile.TemporaryDirectory() as d:
    root=Path(d)
    data={p:fixture(root,p,session=i+1) for i,p in enumerate(POSES['extended'])}
    for mode,number in [('basic',1),('standard',3),('extended',6)]:
        readings={p:data[p] for p in POSES[mode]}
        result=build_profile(mode,readings)
        assert result['stationary_qc']=='PASS',result['qc_warnings']
        assert len(result['pose_order'])==number
        assert len(result['temperature_by_pose'])==number
        if mode=='extended':
            assert result['accelerometer_fit'] is not None
            fit=result['accelerometer_fit']
            assert all(abs(v-b)<1 for v,b in zip(fit['bias_counts_xyz'],BIAS)),fit
            assert all(abs(v-s)<1 for v,s in zip(fit['counts_per_g_xyz'],SCALE)),fit
        else:
            assert result['accelerometer_fit'] is None
        location=save_profile(root/f'{mode}.profile.json',result)
        assert location.exists()
        assert json.loads(location.read_text())['mode']==mode
    duplicate=fixture(root,'duplicate',vector=(0,0,1),session=10)
    bad=build_profile('standard',{'back':data['back'],'long_edge':duplicate,'short_edge':data['short_edge']})
    assert bad['stationary_qc']=='REVIEW' and bad['accelerometer_fit'] is None
    data['back'].with_suffix('.fifo.bin').write_bytes(b'BAD'+data['back'].with_suffix('.fifo.bin').read_bytes()[3:])
    try:build_profile('basic',{'back':data['back']})
    except ValueError:pass
    else:raise AssertionError('corrupted raw must fail before profile')
print('PASS: 1/3/6 pose modes, diagonal bias/scale, orientation QC, temperature metadata, CRC gating, source preservation')
