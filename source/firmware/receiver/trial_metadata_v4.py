"""Private, editable trial annotations separate from verified v4 FIFO records.

The receiver/firmware never reads this sidecar. A label is not proof of capture
integrity; .result.json + device CRC/ACK validation remain authoritative.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import tempfile
from pathlib import Path

SCHEMA = 1
FIELDS = ('exercise', 'load_kg', 'repetitions', 'mount_position',
          'device_orientation', 'reference_device', 'calibration_profile', 'notes',
          'set_number', 'rpe')


def blank_details():
    return dict(exercise='', load_kg=None, repetitions=None, mount_position='',
                device_orientation='Screen up', reference_device='None',
                calibration_profile='', notes='')


def normalize_details(values):
    """Validate user inputs; reject malformed values rather than silently guessing."""
    if not isinstance(values, dict) or set(values) - set(FIELDS):
        raise ValueError('Unexpected trial details')
    data = blank_details()
    for field, limit in (('exercise', 100), ('mount_position', 100),
                         ('device_orientation', 100), ('reference_device', 100),
                         ('calibration_profile', 500), ('notes', 1500)):
        v = values.get(field, data[field])
        if not isinstance(v, str):
            raise ValueError(f'{field} must be text')
        v = v.replace('\r\n', '\n').strip()
        if len(v) > limit or '\x00' in v:
            raise ValueError(f'{field} exceeds the supported text limit')
        data[field] = v
    val = values.get('load_kg')
    if isinstance(val, bool):
        raise ValueError('Load must be a number in kilograms')
    if val is not None and str(val).strip() != '':
        try:
            f = float(val)
        except (ValueError, TypeError, OverflowError) as e:
            raise ValueError('Load must be a number in kilograms') from e
        if not math.isfinite(f) or not 0 <= f <= 1000:
            raise ValueError('Load must be between 0 and 1000 kg')
        data['load_kg'] = f
    val = values.get('repetitions')
    if val is not None and str(val).strip() != '':
        if isinstance(val, bool):
            raise ValueError('Repetitions must be a whole number')
        try:
            i = int(str(val).strip())
        except (ValueError, TypeError, OverflowError) as e:
            raise ValueError('Repetitions must be a whole number') from e
        if str(val).strip() != str(i) or not 0 <= i <= 200:
            raise ValueError('Repetitions must be between 0 and 200')
        data['repetitions'] = i
    if 'set_number' in values and values['set_number'] is not None:
        number = values['set_number']
        if isinstance(number, bool) or not isinstance(number, int) or not 1 <= number <= 9999:
            raise ValueError('Set number must be a whole number between 1 and 9999')
        data['set_number'] = number
    if 'rpe' in values and values['rpe'] is not None:
        if isinstance(values['rpe'], bool):
            raise ValueError('RPE must be between 1 and 10')
        try:
            rpe = float(values['rpe'])
        except (TypeError, ValueError, OverflowError) as e:
            raise ValueError('RPE must be between 1 and 10') from e
        if not math.isfinite(rpe) or not 1 <= rpe <= 10:
            raise ValueError('RPE must be between 1 and 10')
        data['rpe'] = rpe
    return data


def metadata_path(prefix):
    return Path(str(Path(prefix)) + '.trial.json')


def read_metadata(prefix):
    path = metadata_path(prefix)
    if not path.is_file():
        return None
    value = json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(value, dict) or value.get('schema_version') != SCHEMA
            or value.get('capture_prefix') != Path(prefix).name
            or not isinstance(value.get('capture_kind'), str)
            or not isinstance(value.get('created_utc'), str)
            or not isinstance(value.get('updated_utc'), str)):
        raise ValueError('Trial metadata format or source prefix does not match')
    value['details'] = normalize_details(value.get('details'))
    return value


def write_metadata(prefix, details, *, kind='trial'):
    """Create/update only the annotation sidecar; atomic write in same folder.

    Existing records keep their original creation timestamp and capture kind.
    The raw FIFO, timing anchors, receiver STATUS and .result.json are untouched.
    """
    prefix = Path(prefix)
    path = metadata_path(prefix)
    old = read_metadata(prefix)
    # Existing desktop editors do not expose optional Android set number/RPE.
    # Preserve those annotations unless the caller explicitly supplies them.
    merged = dict(details)
    if old:
        for field in ('set_number', 'rpe'):
            if field in old['details'] and field not in merged:
                merged[field] = old['details'][field]
    clean = normalize_details(merged)
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    value = {
        'schema_version': SCHEMA,
        'capture_prefix': prefix.name,
        'capture_kind': old['capture_kind'] if old else kind,
        'created_utc': old['created_utc'] if old else now,
        'updated_utc': now,
        'details': clean,
    }
    if not path.parent.is_dir():
        raise FileNotFoundError('Trial output folder does not exist')
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix='.' + path.name + '-', suffix='.tmp', dir=path.parent)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(value, f, indent=2, ensure_ascii=False, allow_nan=False)
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp is not None:
            os.unlink(tmp)
    return path


def summary(details):
    d = normalize_details(details)
    fields = [d['exercise'] or 'UNLABELLED',
              str(d['load_kg']).rstrip('0').rstrip('.') + ' kg' if d['load_kg'] is not None else 'load unknown']
    if d['repetitions'] is not None:
        fields.append(f'{d["repetitions"]} reps')
    return ' · '.join(fields)