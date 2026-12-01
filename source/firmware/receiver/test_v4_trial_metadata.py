"""Offline source-preserving test for private barbell-trial annotations."""
import json
import tempfile
from pathlib import Path
from trial_metadata_v4 import (blank_details, normalize_details, read_metadata,
                               write_metadata, metadata_path, summary)

with tempfile.TemporaryDirectory() as d:
    root=Path(d)
    p=root/'v4-gui-test-20261118'
    # Immutable existing artifacts must be byte-for-byte identical afterwards.
    raw=p.with_suffix('.fifo.bin');result=p.with_suffix('.result.json')
    raw.write_bytes(b'\x8c'*130)
    result.write_bytes(b'{"integrity":"PASS","proof":"untouched"}\n')
    before=(raw.read_bytes(),result.read_bytes())
    v=blank_details()
    v.update(exercise='Squat',load_kg='20.0',repetitions='',mount_position='Bar shaft / left',
             notes='No plates; controlled reps',calibration_profile='v4-calibration-profile-test.json')
    meta=write_metadata(p,v)
    assert meta==metadata_path(p)
    r=read_metadata(p)
    assert r['schema_version']==1 and r['capture_prefix']==p.name
    assert r['capture_kind']=='trial' and r['details']['load_kg']==20.0
    assert r['details']['repetitions'] is None and 'Squat' in summary(r['details'])
    original_creation=r['created_utc']
    edited=r['details'].copy()
    edited.update(repetitions='5',notes='Five reps, no observed slip')
    write_metadata(p,edited,kind='different')
    r2=read_metadata(p)
    assert r2['created_utc']==original_creation and r2['capture_kind']=='trial'
    assert r2['details']['repetitions']==5
    assert '5 reps' in summary(r2['details'])
    assert (raw.read_bytes(),result.read_bytes())==before
    gym = r2['details'].copy()
    gym.update(set_number=4, rpe=8.5)
    write_metadata(p, gym)
    assert read_metadata(p)['details']['set_number'] == 4
    assert read_metadata(p)['details']['rpe'] == 8.5
    write_metadata(p, r2['details']) # legacy desktop editor preserves new fields
    assert read_metadata(p)['details']['rpe'] == 8.5
    assert (raw.read_bytes(),result.read_bytes())==before
    assert list(root.glob('*.tmp'))==[]
    for wrong in ({'load_kg':True}, {'load_kg':float('nan')}, {'load_kg':'-10'},
                  {'load_kg':'1e999'}, {'repetitions':'2.5'},
                  {'repetitions':'201'}, {'exercise':'x'*101},
                  {'unrecognized':'x'}, {'notes':0}, {'set_number':0}, {'rpe':11}, {'rpe':True}):
        try:
            normalize_details(wrong)
        except ValueError:
            pass
        else:
            raise AssertionError('Invalid metadata accepted: '+str(wrong))
    assert (raw.read_bytes(),result.read_bytes())==before
    assert read_metadata(root/'unannotated') is None
    # Never accidentally load a metadata sidecar renamed to a different source.
    relocated=root/'v4-gui-different.trial.json'
    relocated.write_bytes(meta.read_bytes())
    try:
        read_metadata(root/'v4-gui-different')
    except ValueError:
        pass
    else:
        raise AssertionError('Wrong source prefix accepted')
print('PASS: validation, atomic annotations, edit, source mismatch, raw/result unchanged')