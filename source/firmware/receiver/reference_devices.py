"""One optional reference slot. Adapter owns source-specific protocol/files.

The primary receiver remains independent. No adapter discovers devices until
selected by the operator; no multi-reference registry or external plugins.
"""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sys
import tempfile
import time

from repone_packets import REPONE_SERVICE_UUID
from repone_reference import validate_reference_characteristics, source_files


@dataclass(frozen=True)
class RepOneReference:
    name: str = 'RepOne Tether'
    key: str = 'repone'
    service_uuid: str = REPONE_SERVICE_UUID

    def validate(self, client, *, diagnostic=False):
        validate_reference_characteristics(client, 'bulk' if diagnostic else 'summary')

    def command(self, prefix, device_id, *, diagnostic=False):
        base = ([sys.executable, '--repone-receiver'] if getattr(sys, 'frozen', False)
                else [sys.executable, '-u', str(Path(__file__).with_name('repone_reference.py'))])
        return base + ['--device-id', device_id, '--prefix', str(prefix),
                       '--mode', 'bulk' if diagnostic else 'summary',
                       '--stdin-stop'] + (['--seconds', '60'] if diagnostic else ['--until-stop'])

    def files(self, prefix):
        return source_files(prefix)

    def read_report(self, prefix):
        _, report = self.files(prefix)
        return json.loads(report.read_text(encoding='utf-8'))

    def summary_rows(self, report):
        return sorted((r['summary'] for r in report['analysis']['reps'] if r['summary']),
                      key=lambda r: r.get('host_time_monotonic_ns') or 0)


REPONE = RepOneReference()
REFERENCES = {REPONE.name: REPONE}


def link_path(prefix):
    return Path(str(prefix) + '.reference-link.json')


def observation():
    # Same host's monotonic time is comparable across receiver subprocesses;
    # GUI log reception anchors are not device sample timestamps.
    return {'host_monotonic_ns': time.monotonic_ns(), 'host_unix_ns': time.time_ns()}


def save_link(prefix, state):
    """Atomic, separate association metadata; never changes primary evidence."""
    path = link_path(prefix)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix='.' + path.name + '-', suffix='.tmp', dir=path.parent)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(state, f, indent=2, allow_nan=False)
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp is not None:
            os.unlink(tmp)


def read_link(prefix):
    path = link_path(prefix)
    if not path.is_file():
        return None
    state = json.loads(path.read_text(encoding='utf-8'))
    if (state.get('schema_version') != 1 or state.get('trial_prefix') != Path(prefix).name
            or state.get('reference_type') not in {a.key for a in REFERENCES.values()}):
        raise ValueError('Reference link does not match this trial')
    return state
