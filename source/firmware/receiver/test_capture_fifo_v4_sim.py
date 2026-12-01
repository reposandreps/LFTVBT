"""Deterministic in-memory BLE device: one missing packet, then RESUME replay."""
import asyncio
import struct
import sys
import tempfile
import types
import zlib
from pathlib import Path

# DreamBook fixture must not require installed BLE hardware or Bleak.
bleak=types.ModuleType("bleak")
bleak.BleakClient=None
bleak.BleakScanner=None
sys.modules.setdefault("bleak",bleak)
exc=types.ModuleType("bleak.exc")
exc.BleakError=type("BleakError",(Exception,),{})
sys.modules.setdefault("bleak.exc",exc)

from v4_recovery import (STATUS_HEADER,CONTROL_HEADER,Fragment,DATA,STATUS,CAL_CAPS,
                         TEMPERATURE,TEMPERATURE_HEADER)
import capture_fifo_v4 as host

SID=0x1234567890123456
RAW=b"abcdefghi"
class Device:
    def __init__(self):
        self.mode=0
        self.acked=0
        self.bus_errors=0
        self.callback=None
        self.resumes=[]
        self.skipped_first=True
        self.writes=[]
        self.disconnect_on_first_fragment=False
        self.drop_final_once=False
        self.active_client=None
        self.subscribed=False
        self.active_stream=False
        self.ack_settle_reads=0
        self.delayed_ack_exercised=False
        self.supports_calibration=True
        self.supports_temperature=True
        self.last_start_code=None
    def status(self):
        if self.ack_settle_reads:
            self.delayed_ack_exercised=True
            self.ack_settle_reads-=1
            if not self.ack_settle_reads:
                self.mode=5
        return STATUS_HEADER.pack(4,self.mode,800,SID if self.mode else 0,
          0,len(RAW) if self.mode else 0,self.acked,zlib.crc32(RAW) if self.mode else 0,
          0,self.bus_errors,0,3,0,517,3)
    def send(self,off):
        f=Fragment(SID,off,off,111+off,0x55+off,333+off,400+off,RAW[off:off+3])
        assert self.callback
        self.callback(None,f.pack())
        if self.disconnect_on_first_fragment:
            self.disconnect_on_first_fragment=False
            self.active_client.is_connected=False
    def write(self,packet):
        self.writes.append(packet)
        if packet in (b"S",b"C"):
            assert self.mode==0
            self.last_start_code=packet
            self.mode=1
        elif packet==b"X":
            assert self.mode in (1,2)
            self.mode=2
            if self.acked==len(RAW):self.mode=5
        else:
            cmd,sid,offset=CONTROL_HEADER.unpack(packet)
            assert sid==SID
            if cmd==b"A":
                assert 0<=offset<=len(RAW)
                self.acked=max(self.acked,offset)
                if self.mode==2 and self.acked==len(RAW):
                    # Firmware publishes terminal status after processing ACK.
                    self.ack_settle_reads=3
            elif cmd==b"R":
                self.resumes.append(offset)
                self.active_stream=True
                if offset==0 and self.drop_final_once:
                    self.drop_final_once=False
                    self.send(0)
                    self.send(3)  # silently lose last three bytes
                elif offset==0 and self.skipped_first:
                    self.skipped_first=False
                    self.send(0)
                    if self.active_client.is_connected:
                        self.send(6)  # drop 3..6 despite local notification acceptance
                elif offset==3:
                    self.send(3)
                    self.send(6)
                else:
                    for i in range(offset,len(RAW),3):
                        self.send(i)
            else:raise AssertionError(cmd)

device=Device()
class Client:
    def __init__(self,*args,**kwargs):
        self.is_connected=True
    async def __aenter__(self):
        device.active_client=self
        return self
    async def __aexit__(self,*args):
        self.is_connected=False
        device.subscribed=False
        device.active_stream=False
    async def read_gatt_char(self,uuid):
        if device.subscribed and device.active_stream:
            raise exc.BleakError("CBATT Code 17: resources insufficient during notification stream")
        if uuid==CAL_CAPS:
            if not device.supports_calibration:
                raise exc.BleakError('Missing optional calibration capability')
            return b'\x01'
        if uuid==TEMPERATURE:
            if not device.supports_temperature:
                raise exc.BleakError('optional temperature service absent')
            assert device.mode==5
            return TEMPERATURE_HEADER.pack(1,3,0,SID,1024,1280)
        assert uuid==STATUS
        return device.status()
    async def start_notify(self,uuid,callback):
        assert uuid==DATA
        device.callback=callback
        device.subscribed=True
    async def stop_notify(self,uuid):
        assert uuid==DATA
        device.subscribed=False
        device.active_stream=False
    async def write_gatt_char(self,uuid,packet,response=True):
        if device.subscribed and device.active_stream:
            raise exc.BleakError("CBATT Code 17: resources insufficient during notification stream")
        device.write(packet)

async def fake_lookup():return object()
host.BleakClient=Client
host.lookup=fake_lookup

async def exercise():
    with tempfile.TemporaryDirectory() as d:
        prefix=Path(d)/"raw"
        run=host.Run(prefix,seconds=0.2,reconnect_seconds=5,resume=False)
        assert await run.run() is True
        assert run.outcome=="PASS"
        assert device.delayed_ack_exercised, "test must exercise delayed terminal ACK"
        assert run.missing_events>=1 and 3 in device.resumes
        assert prefix.with_suffix(".fifo.bin").read_bytes()==RAW
        assert run.latest_status["crc32"]==zlib.crc32(RAW)
        assert run.sensor_temperature['start_c']==25.0
        assert run.sensor_temperature['end_c']==25.5
        assert run.temperature_warning is None
        print("v4 simulated BLE: missing notification -> RESUME -> durable ACK -> CRC32 final PASS")
asyncio.run(exercise())

# Disconnect immediately after first notification; new BLE connection must
# identify the original volatile session and replay from durable offset 0.
device=Device()
device.disconnect_on_first_fragment=True
async def reconnect():
    with tempfile.TemporaryDirectory() as d:
        prefix=Path(d)/"reconnected"
        run=host.Run(prefix,seconds=0.2,reconnect_seconds=5,resume=False)
        assert await run.run() is True
        assert run.reconnections>=1,run.reconnections
        assert run.outcome=="PASS"
        assert prefix.with_suffix(".fifo.bin").read_bytes()==RAW
        assert device.resumes.count(0)>=2
        print("v4 simulated BLE: mid-record disconnect -> same-session reconnect -> replay -> CRC32 final PASS")
asyncio.run(reconnect())



# Last notification never arrives, and there is no later packet to show a
# sequence gap. The receiver must use post-stop produced/received mismatch.
device=Device()
device.drop_final_once=True
async def lost_final():
    with tempfile.TemporaryDirectory() as d:
        prefix=Path(d)/"last-packet-lost"
        run=host.Run(prefix,seconds=0.2,reconnect_seconds=5,resume=False)
        await asyncio.wait_for(run.run(),timeout=5)
        assert run.outcome=="PASS" and run.received_packets>0
        assert prefix.with_suffix(".fifo.bin").read_bytes()==RAW
        assert 6 in device.resumes,device.resumes
        print("v4 simulated BLE: lost trailing notification -> post-STOP tail RESUME -> CRC32 final PASS")
asyncio.run(lost_final())

# Any sensor-side bus error is an immediate receiver failure, not a
# possibly-successful end-of-session status.
device=Device()
device.bus_errors=1
device.mode=1
async def bus_fault():
    run=host.Run(Path("/tmp/never-write-v4-fault-test"),seconds=0.2,
                 reconnect_seconds=3,resume=False)
    async with Client() as client:
        try:
            await run.status(client)
        except RuntimeError as exc:
            assert "I2C fault" in str(exc)
        else:
            raise AssertionError("failed to flag sensor I2C fault")
    print("v4 simulated BLE: status bus/I2C fault -> immediate failure PASS")
asyncio.run(bus_fault())


# The fake link refuses GATT read/write after streaming starts until
# notifications are paused, reproducing the observed macOS ATT Code 17.
device=Device()
async def pressure_guard():
    async with Client() as client:
        await client.start_notify(DATA,lambda *_:None)
        await client.write_gatt_char(host.CONTROL,b"S")
        await client.write_gatt_char(host.CONTROL,host.control("R",SID,0))
        try:
            await client.read_gatt_char(STATUS)
        except exc.BleakError:
            pass
        else:
            raise AssertionError("fake failed to reproduce control/notification contention")
        await client.stop_notify(DATA)
        assert (await client.read_gatt_char(STATUS))[0]==4
    print("v4 simulated BLE: control-quiet window under ATT resource pressure PASS")
asyncio.run(pressure_guard())

# GUI's signal handler merely sets a thread-safe flag. The receiver must
# leave via its normal STOP / checkpoint / ACK / replay / CRC validation path.
device=Device()
async def early_stop():
    with tempfile.TemporaryDirectory() as d:
        prefix=Path(d)/'early-stopped'
        run=host.Run(prefix,seconds=60,reconnect_seconds=5,resume=False)
        async def request():
            await asyncio.sleep(0.15)
            run.stop_requested.set()
        await asyncio.wait_for(asyncio.gather(run.run(),request()),timeout=8)
        assert run.stop_sent and run.finished and run.outcome=='PASS'
        assert prefix.with_suffix('.fifo.bin').read_bytes()==RAW
        assert prefix.with_suffix('.result.json').exists()
        print('v4 simulated GUI early Stop -> normal STOP/ACK/CRC final PASS')
asyncio.run(early_stop())

# Dedicated C uses unchanged recording/ACK/CRC; old v4 transparently falls
# back to S, so a Mac-only calibration remains possible before flashing.
for support,expected in ((True,b'C'),(False,b'S')):
    device=Device()
    device.supports_calibration=support
    async def calibration_capture():
        with tempfile.TemporaryDirectory() as d:
            run=host.Run(Path(d)/'calibration',seconds=0.15,
                         reconnect_seconds=5,resume=False,calibration=True)
            await asyncio.wait_for(run.run(),timeout=6)
            assert run.outcome=='PASS' and device.last_start_code==expected
            assert (Path(d)/'calibration.fifo.bin').read_bytes()==RAW
    asyncio.run(calibration_capture())
    print('v4 simulated calibration command', expected, 'CRC/ACK PASS')

# Legacy firmware without an optional temperature characteristic still
# qualifies raw CRC/ACK. Temperature is explicitly unavailable.
device=Device()
device.supports_temperature=False
async def legacy_no_temperature():
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/'legacy'
        run=host.Run(p,seconds=.2,reconnect_seconds=5,resume=False)
        assert await run.run()
        assert run.outcome=='PASS' and run.sensor_temperature is None
        assert run.temperature_warning is not None
        assert p.with_suffix('.fifo.bin').read_bytes()==RAW
        print('v4 simulated legacy temperature absent: raw CRC PASS')
asyncio.run(legacy_no_temperature())

# Host-triggered loss: optional test hook drops the actual BLE link once,
# retains the live device session/PSRAM, then recovers and finalizes CRC.
async def fake_disconnect(self):
    self.is_connected=False
    device.subscribed=False
    device.active_stream=False
Client.disconnect=fake_disconnect
device=Device()
async def test_forced_host_dropout():
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/'test-host-drop'
        run=host.Run(p,seconds=0.5,reconnect_seconds=4,resume=False,
                     test_disconnect_at_s=0.14)
        await asyncio.wait_for(run.run(),timeout=6)
        assert run.test_disconnect_injected is True
        assert run.reconnections==1
        assert run.outcome=='PASS' and run.finished
        result=__import__('json').loads(p.with_suffix('.result.json').read_text())
        assert result['test_disconnect_injected'] and result['test_disconnect_at_s']==0.14
        assert result['reconnections']==1 and result['integrity']=='PASS'
        assert p.with_suffix('.fifo.bin').read_bytes()==RAW
        print('v4 induced host disconnect: same-session PSRAM resume and final CRC PASS')
asyncio.run(test_forced_host_dropout())
