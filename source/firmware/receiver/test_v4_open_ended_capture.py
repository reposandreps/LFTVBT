"""Scaled finite-cache simulation: more source bytes than the cache can hold.

No BLE device is used. Time and cache size are scaled down to exercise the
same paused-notify, durable-ACK, same-session replay and final CRC contract.
"""
import asyncio
import json
import os
import tempfile
import threading
import time
import zlib
from pathlib import Path

import capture_fifo_v4 as host
from v4_recovery import STATUS_HEADER, CONTROL_HEADER, Fragment, DATA, STATUS, TEMPERATURE

SID = 987654321
CHUNK = 256
CAPACITY = 128 * 1024

class Device:
    def __init__(self, prefix):
        self.prefix = prefix
        self.raw = bytearray()
        self.acked = 0
        self.cursor = 0
        self.mode = 0
        self.callback = None
        self.subscribed = False
        self.active = False
        self.client = None
        self.dropped = 0
        self.peak = 0
        self.live_acks = []
        self.resumes = []
        self.did_gap = False
        self.did_disconnect = False
        self.start_count = 0

    def send_available(self):
        if not (self.subscribed and self.active and self.client and self.client.is_connected):
            return
        while self.cursor < len(self.raw):
            off = self.cursor
            self.cursor += CHUNK
            if not self.did_gap and off == CHUNK*3:
                self.did_gap = True
                continue  # notification lost, original bytes retained
            payload = bytes(self.raw[off:off+CHUNK])
            self.callback(None, Fragment(SID,off,off,off+1,off%0xffffff,off,off+1,payload).pack())

    async def produce(self):
        while True:
            if self.mode == 1:
                for _ in range(5):
                    if len(self.raw)-self.acked+CHUNK > CAPACITY:
                        self.dropped += CHUNK
                        self.mode = 4
                        break
                    n = len(self.raw)//CHUNK
                    self.raw.extend(bytes([n%251])*CHUNK)
                    self.peak = max(self.peak, len(self.raw)-self.acked)
                self.send_available()
                # Disconnect only after one confirmed live reclaim window.
                if self.live_acks and not self.did_disconnect and len(self.raw)>CAPACITY//3:
                    self.did_disconnect = True
                    self.client.is_connected = False
                    self.active = False
            await asyncio.sleep(.008)

    def status(self):
        produced = len(self.raw)
        return STATUS_HEADER.pack(4,self.mode,800,SID if self.mode else 0,
            self.acked,produced,self.acked,zlib.crc32(self.raw),self.dropped,0,0,0,0,517,
            (produced-self.acked)//CHUNK)

    def control(self, packet):
        if packet == b'S':
            assert self.mode == 0
            self.start_count += 1
            self.mode = 1
        elif packet == b'X':
            assert self.mode == 1
            self.mode = 5 if self.acked==len(self.raw) else 2
        else:
            code, sid, offset = CONTROL_HEADER.unpack(packet)
            assert sid==SID and self.acked<=offset<=len(self.raw)
            if code == b'A':
                # Check persisted bytes and the atomically written checkpoint
                # *at the moment* the receiver asks us to release source data.
                saved=json.loads(self.prefix.with_suffix('.state.json').read_text())
                assert saved['acked_offset']==offset
                assert saved['crc32']==zlib.crc32(self.raw[:offset])
                assert self.prefix.with_suffix('.fifo.bin').read_bytes()[:offset]==self.raw[:offset]
                if self.mode==1 and offset>self.acked:
                    self.live_acks.append(offset)
                self.acked=offset
                if self.mode==2 and offset==len(self.raw):self.mode=5
            elif code==b'R':
                self.resumes.append(offset)
                self.cursor=offset
                self.active=True
                self.send_available()
            else:raise AssertionError(code)

async def exercise():
    with tempfile.TemporaryDirectory() as d:
        prefix=Path(d)/'long'
        device=Device(prefix)
        class Client:
            def __init__(self,*a,**kw):self.is_connected=True
            async def __aenter__(self):device.client=self;return self
            async def __aexit__(self,*a):
                self.is_connected=False;device.active=False;device.subscribed=False
            async def start_notify(self,uuid,cb):
                assert uuid==DATA;device.callback=cb;device.subscribed=True
            async def stop_notify(self,uuid):
                assert uuid==DATA;device.subscribed=False;device.active=False
            async def read_gatt_char(self,uuid):
                assert not (device.active and device.subscribed), 'ATT control while stream active'
                if uuid==TEMPERATURE:raise host.BleakError('optional temperature unavailable')
                assert uuid==STATUS;return device.status()
            async def write_gatt_char(self,uuid,packet,response=True):
                assert not (device.active and device.subscribed), 'ATT control while stream active'
                device.control(packet)
        async def lookup(*a):return object()
        host.BleakClient=Client;host.lookup=lookup
        runner=host.Run(prefix,seconds=None,reconnect_seconds=5,resume=False)
        runner.CHECKPOINT_INTERVAL=.08
        producer=asyncio.create_task(device.produce())
        async def stop_when_more_than_cache():
            deadline=time.monotonic()+8
            while len(device.raw)<CAPACITY*2 or not device.did_disconnect or len(device.live_acks)<3:
                assert time.monotonic()<deadline and device.mode!=4, (len(device.raw),device.acked,device.mode)
                await asyncio.sleep(.01)
            runner.stop_requested.set()
        try:
            await asyncio.wait_for(asyncio.gather(runner.run(),stop_when_more_than_cache()),timeout=10)
        finally:
            producer.cancel()
            try:await producer
            except asyncio.CancelledError:pass
        assert len(device.raw)>=CAPACITY*2 and device.peak<CAPACITY
        assert runner.live_checkpoints>=3 and runner.reconnections>=1 and runner.missing_events>=1
        assert device.start_count==1 and device.acked==len(device.raw) and device.dropped==0
        assert runner.outcome=='PASS' and runner.until is None
        assert prefix.with_suffix('.fifo.bin').read_bytes()==device.raw
        assert len(device.live_acks)>=3
        print(f'Open-ended scaled cache PASS: {len(device.raw)} bytes > {CAPACITY} cache; peak {device.peak}; {runner.live_checkpoints} live checkpoints; reconnect + missing notification; final CRC PASS')

asyncio.run(exercise())
# Parent closure is an explicit opt-in for open-ended children; legacy pipe
# parser behavior is covered separately by test_v4_receiver_process_portability.
r,w=os.pipe(); e=threading.Event();os.close(w)
try:host.watch_stdin_stop(e,r,True);assert e.is_set()
finally:os.close(r)
print('Open-ended parent EOF requests cooperative STOP PASS')
