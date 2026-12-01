"""Offline-only RepOne reference collector safeguards and preserved raw bytes."""
import asyncio
import json
import struct
import tempfile
import threading
from pathlib import Path

from repone_packets import BULK_UUID, SUMMARY_UUID, REPONE_SERVICE_UUID
from repone_reference import capture_reference, source_files

SUMMARY = struct.pack('<11H', 7, 2, 500, 200, 800, 125, 400, 2, 65535, 65535, 200)
BULK = [struct.pack('<HHIhhh', 7, i, 100000 + i * 10000, 0, 0, i * 1000)
        for i in range(2)]


class Char:
    def __init__(self, uuid):
        self.uuid = uuid
        self.properties = ['read', 'notify']


class Service:
    def __init__(self, uuids):
        self.uuid = REPONE_SERVICE_UUID
        self.characteristics = [Char(uuid) for uuid in uuids]


class FakeRepOne:
    def __init__(self, device_id, timeout, *, uuids=(SUMMARY_UUID, BULK_UUID),
                 fail_on=None, emit_bad=False, drop_link=False, emit_none=False,
                 partial_bulk=False):
        self.device_id = device_id
        self.is_connected = True
        self.services = [Service(uuids)]
        self.fail_on = fail_on
        self.emit_bad = emit_bad
        self.drop_link = drop_link
        self.emit_none = emit_none
        self.partial_bulk = partial_bulk
        self.calls = []

    async def __aenter__(self):
        self.calls.append('connect')
        return self

    async def __aexit__(self, *_):
        self.calls.append('disconnect')
        self.is_connected = False

    async def start_notify(self, uuid, callback):
        self.calls.append(('start_notify', uuid))
        if uuid == self.fail_on:
            raise RuntimeError('simulated subscription failure')
        characteristic = Char(uuid)
        if not self.emit_none:
            if uuid == SUMMARY_UUID:
                callback(characteristic, SUMMARY if not self.emit_bad else b'broken')
            if uuid == BULK_UUID:
                for payload in (BULK[:1] if self.partial_bulk else BULK):
                    callback(characteristic, payload)
        if (uuid == BULK_UUID or len(self.services[0].characteristics) == 1) and self.drop_link:
            self.is_connected = False

    async def stop_notify(self, uuid):
        self.calls.append(('stop_notify', uuid))


async def run_one(directory, *, fail_on=None, emit_bad=False, uuids=None,
                  drop_link=False, emit_none=False, stop_immediately=True,
                  partial_bulk=False, mode="bulk", seconds=1.0):
    clients = []

    def factory(device_id, timeout):
        client = FakeRepOne(device_id, timeout, fail_on=fail_on, emit_bad=emit_bad,
                           drop_link=drop_link, emit_none=emit_none,
                           partial_bulk=partial_bulk,
                           uuids=uuids if uuids is not None else (SUMMARY_UUID, BULK_UUID))
        clients.append(client)
        return client

    prefix = directory / 'v4-gui-test'
    stopped = threading.Event()
    if stop_immediately:
        stopped.set()  # Early stop after subscriptions; no BLE devices involved.
    try:
        result = await capture_reference('fake-repone', prefix, seconds, stopped,
                                         client_factory=factory, mode=mode)
    except Exception as exc:
        return clients, None, exc
    return clients, result, None


with tempfile.TemporaryDirectory() as tmp:
    directory = Path(tmp)
    clients, result, error = asyncio.run(run_one(directory))
    assert error is None, error
    assert result['integrity'] == 'CAPTURED_UNVERIFIED'
    assert result['notification_count'] == 3
    assert result['analysis']['parse_errors'] == []
    rep = result['analysis']['reps'][0]
    assert rep['device_rep_id'] == 7
    assert rep['summary']['mean_velocity_m_s'] == 0.5
    assert rep['sample_count_match'] is True
    assert rep['bulk']['sample_id_contiguous_in_arrival_order'] is True
    c = clients[0]
    assert c.calls == ['connect', ('start_notify', SUMMARY_UUID),
                       ('start_notify', BULK_UUID), ('stop_notify', BULK_UUID),
                       ('stop_notify', SUMMARY_UUID), 'disconnect']
    # FakeRepOne provides no write_gatt_char method: an attempt to ACK or
    # configure the physical vendor characteristics would fail this test.
    raw, report_file = source_files(directory / 'v4-gui-test')
    data = [json.loads(line) for line in raw.read_text().splitlines()]
    assert [line['event'] for line in data] == [
        'session_start', 'notification', 'notification', 'notification', 'session_end']
    assert [line['hex'] for line in data[1:4]] == [SUMMARY.hex(), *[b.hex() for b in BULK]]
    assert all('time_monotonic_ns' in line and 'time_unix_ns' in line for line in data)
    assert json.loads(report_file.read_text()) == result
    try:
        awaitable = capture_reference('fake-repone', directory / 'v4-gui-test', 1, threading.Event(),
                                      client_factory=lambda *a, **kw: c)
        asyncio.run(awaitable)
    except FileExistsError:
        pass
    else:
        raise AssertionError('must not overwrite original reference')

with tempfile.TemporaryDirectory() as tmp:
    clients, result, error = asyncio.run(run_one(Path(tmp), fail_on=BULK_UUID))
    assert error is None
    assert result['integrity'] == 'INCOMPLETE'
    assert 'subscription failure' in result['error']
    assert ('stop_notify', SUMMARY_UUID) in clients[0].calls

with tempfile.TemporaryDirectory() as tmp:
    clients, result, error = asyncio.run(run_one(Path(tmp), emit_bad=True))
    assert error is None
    assert result['integrity'] == 'INCOMPLETE'
    assert len(result['analysis']['parse_errors']) == 1

with tempfile.TemporaryDirectory() as tmp:
    clients, result, error = asyncio.run(run_one(Path(tmp), uuids=(SUMMARY_UUID,)))
    assert result is None and isinstance(error, RuntimeError)
    assert 'missing notify' in str(error)
    assert not list(Path(tmp).iterdir())

with tempfile.TemporaryDirectory() as tmp:
    clients, result, error = asyncio.run(run_one(Path(tmp)))
    assert error is None
    try:
        asyncio.run(capture_reference('', Path(tmp) / 'nope', 1, threading.Event(),
                                      client_factory=lambda *a, **kw: clients[0]))
    except ValueError:
        pass
    else:
        raise AssertionError('missing selected device must fail')

with tempfile.TemporaryDirectory() as tmp:
    clients, result, error = asyncio.run(run_one(Path(tmp), drop_link=True, stop_immediately=False))
    assert error is None
    assert result['integrity'] == 'INCOMPLETE'
    assert 'link dropped' in result['error']
    assert clients[0].calls[-1] == 'disconnect'

with tempfile.TemporaryDirectory() as tmp:
    clients, result, error = asyncio.run(run_one(Path(tmp), emit_none=True))
    assert error is None
    assert result['integrity'] == 'INCOMPLETE'
    assert result['notification_count'] == 0

with tempfile.TemporaryDirectory() as tmp:
    clients, result, error = asyncio.run(run_one(Path(tmp), partial_bulk=True))
    assert error is None
    assert result['integrity'] == 'INCOMPLETE'
    assert result['analysis']['reps'][0]['sample_count_match'] is False

print('RepOne notification-only offline capture, no-write, STOP, raw and report PASS')

# Stock summary mode must not require or subscribe to 0274, nor mark a
# summary as failed just because its advertised trajectory wasn't requested.
with tempfile.TemporaryDirectory() as tmp:
    clients, result, error = asyncio.run(run_one(Path(tmp), uuids=(SUMMARY_UUID,), mode='summary'))
    assert error is None, error
    assert result['integrity'] == 'SUMMARIES_CAPTURED'
    assert result['capture_mode'] == 'summary' and result['trajectory_status'] == 'NOT_REQUESTED'
    assert result['notification_count'] == 1
    assert clients[0].calls == ['connect', ('start_notify', SUMMARY_UUID), ('stop_notify', SUMMARY_UUID), 'disconnect']
    row = result['analysis']['reps'][0]['summary']
    assert row['host_time_monotonic_ns'] and row['time_to_peak_velocity_ms'] == 200
    assert result['analysis']['reps'][0]['sample_count_match'] is None

for options in ({'emit_none':True}, {'emit_bad':True}, {'drop_link':True, 'stop_immediately':False}, {'stop_immediately':False}):
    with tempfile.TemporaryDirectory() as tmp:
        clients, result, error = asyncio.run(run_one(Path(tmp), uuids=(SUMMARY_UUID,), mode='summary', **options))
        assert error is None, error
        assert result['integrity'] == 'INCOMPLETE', result
        assert all(call != ('start_notify', BULK_UUID) for call in clients[0].calls)
print('Summary-only capture, no bulk subscription, preserved timing, loss/timeout/empty/bad detection PASS')

with tempfile.TemporaryDirectory() as tmp:
    clients, result, error = asyncio.run(run_one(Path(tmp), uuids=(SUMMARY_UUID,), mode='summary', seconds=None))
    assert error is None and result['integrity']=='SUMMARIES_CAPTURED'
    assert all(call != ('start_notify', BULK_UUID) for call in clients[0].calls)
print('Open-ended summary reference supports explicit STOP PASS')
