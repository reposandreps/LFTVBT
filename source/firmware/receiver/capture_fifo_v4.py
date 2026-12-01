#!/usr/bin/env python3
"""Experimental protocol-v4 raw FIFO capture with durable ACK + reconnect.

Only the Mac-side receiver writes to disk. The StickS3 caches unacknowledged
raw FIFO data in PSRAM; it NEVER writes the capture to onboard flash.
No UI integration or physical-velocity interpretation.
"""
import argparse
import asyncio
import datetime as dt
import json
import math
import os
import signal
import sys
import threading
import time
from pathlib import Path

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError
from v4_recovery import (SERVICE,DATA,CONTROL,STATUS,DurableRawCapture,
                         control,unpack_fragment,unpack_status,CAL_CAPS,
                         TEMPERATURE,unpack_temperature)


async def lookup(device_id=None):
    return await BleakScanner.find_device_by_filter(
        lambda dev,adv: (SERVICE in [x.lower() for x in (adv.service_uuids or [])]
                         and (device_id is None or dev.address == device_id)),
        timeout=15)


def watch_stdin_stop(stop_requested, fd, stop_on_eof=False):
    """Read the STOP pipe without Python buffered-I/O locks.

    A daemon blocked in a buffered stdin readline can make CPython abort
    during Py_FinalizeEx while it closes sys.stdin. Raw os.read releases the
    GIL and has no Python buffered stream lock to conflict with shutdown.
    Bounded legacy captures require explicit X. Open-ended GUI children
    opt into cooperative STOP on parent pipe closure to avoid orphan capture.
    """
    pending=bytearray()
    oversized=False
    while True:
        try:
            char=os.read(fd,1)
        except OSError:
            if stop_on_eof: stop_requested.set()
            return
        if not char:
            if stop_on_eof: stop_requested.set()
            return
        if char==b"\n":
            if not oversized and pending.rstrip(b"\r")==b"X":
                stop_requested.set()
                return
            pending.clear()
            oversized=False
        elif not oversized:
            if len(pending)>=64:
                oversized=True
            else:
                pending.extend(char)


class Run:
    # 1 MiB holds about 100 s at 800 Hz x 13 bytes; leave ample replay headroom.
    CHECKPOINT_INTERVAL = 8.0
    def __init__(self,prefix,seconds,reconnect_seconds,resume,device_id=None,calibration=False,
                 test_disconnect_at_s=None):
        self.prefix=Path(prefix)
        self.seconds=seconds
        self.periodic_ack = seconds is None or seconds > 60
        self.live_checkpoints = 0
        self.max_observed_unacked_bytes = 0
        self.next_checkpoint = None
        self.started_at = None
        self.reconnect_seconds=reconnect_seconds
        self.resume=resume
        self.device_id=device_id
        self.calibration=calibration
        # Opt-in physical recovery test: disconnect ONLY host BLE, once.
        # Firmware/PSRAM and the durable capture source remain unchanged.
        self.test_disconnect_at_s=test_disconnect_at_s
        self.test_disconnect_injected=False
        self.stop_requested=threading.Event()
        self.capture=None
        self.session=None
        self.until=None
        self.finished=False
        self.received_packets=0
        self.replayed_packets=0
        self.missing_events=0
        self.reconnections=0
        self.latest_status=None
        self.error=None
        self.outcome="UNQUALIFIED"
        self.queue_overflow=False
        self.stop_sent=False
        self.ble_sessions=0
        self.reconnect_started=None
        self.sensor_temperature=None
        self.temperature_warning=None

    async def write(self,client,packet):
        await client.write_gatt_char(CONTROL,packet,response=True)

    async def status(self,client):
        status=unpack_status(bytes(await client.read_gatt_char(STATUS)))
        self.latest_status=status
        if self.session is not None and status["session"]!=self.session:
            raise RuntimeError("device rebooted or started another capture: PSRAM session lost")
        if status["mode"]==3:
            raise RuntimeError("sensor driver reported failure")
        if status["mode"]==4 or status["dropped_bytes"] or status["bus_errors"]:
            raise RuntimeError(f"unrecoverable source/I2C fault: {status}")
        return status

    async def new_session(self,client):
        status=await self.status(client)
        if status["version"]!=4:
            raise RuntimeError("protocol-v4 firmware required")
        if status["mode"] not in (0,5):
            raise RuntimeError("device has an existing active/pending capture; refuse to overwrite")
        previous=status["session"]
        start_code=b"S"
        if self.calibration:
            # Probe once *before* first data. Old firmware lacks this optional
            # read-only capability and transparently uses normal v4 START.
            try:
                caps=bytes(await client.read_gatt_char(CAL_CAPS))
                if len(caps)==1 and caps[0]&1:
                    start_code=b"C"
            except (BleakError,ValueError,KeyError):
                pass
            print('VBT_EVENT CALIBRATION_DEVICE' if start_code==b"C"
                  else 'VBT_EVENT CALIBRATION_LEGACY',flush=True)
        await self.write(client,start_code)
        limit=time.monotonic()+7
        while time.monotonic()<limit:
            status=await self.status(client)
            if status["mode"]==1 and status["session"]!=previous:
                self.session=status["session"]
                self.capture=DurableRawCapture(self.prefix,self.session)
                self.started_at = time.monotonic()
                self.until = None if self.seconds is None else self.started_at + self.seconds
                print('VBT_EVENT STARTED',self.session,flush=True)
                return
            await asyncio.sleep(0.2)
        raise RuntimeError("device did not start a new v4 session")

    async def attach(self,client):
        status=await self.status(client)
        if self.session is None:
            if self.resume:
                checkpoint=json.loads(self.prefix.with_suffix(".state.json").read_text())
                self.session=checkpoint["session"]
                if status["session"]!=self.session:
                    raise RuntimeError("stored session lost on device reboot")
                self.capture=DurableRawCapture(self.prefix,self.session,resume=True)
                self.started_at = time.monotonic()
                self.until = None if self.seconds is None else self.started_at + self.seconds
                print('VBT_EVENT RESUMED',self.session,flush=True)
            else:
                await self.new_session(client)
        else:
            if status["session"]!=self.session:
                raise RuntimeError("PSRAM session was not retained after reconnect")
            self.reconnections+=1
            print('VBT_EVENT RESUMED',self.session,flush=True)
        # Only ACK fsynced+checkpointed data, never merely buffered BLE data.
        await self.write(client,control("A",self.session,self.capture.acked))
        await self.write(client,control("R",self.session,self.capture.acked))
        self.reconnect_started=None  # actual successful attachment, not mere scan
        self.next_checkpoint = time.monotonic() + self.CHECKPOINT_INTERVAL

    async def one_connection(self):
        device=await (lookup(self.device_id) if self.device_id else lookup())
        if device is None:
            raise ConnectionError("OpenVBT FIFO service not found")
        async with BleakClient(device,timeout=20) as client:
            self.ble_sessions+=1
            print('VBT_EVENT CONNECTED',getattr(device,'address','unknown'),flush=True)
            queue=asyncio.Queue(maxsize=512)
            loop=asyncio.get_running_loop()
            overflow=[False]
            subscribed=False

            def enqueue(payload):
                try:queue.put_nowait(bytes(payload))
                except asyncio.QueueFull:overflow[0]=True

            def receive(_sender,packet):
                loop.call_soon_threadsafe(enqueue,bytes(packet))

            def ingest(value):
                if overflow[0]:
                    raise RuntimeError("host BLE notification queue overflow; capture not qualified")
                fragment=unpack_fragment(value)
                self.received_packets+=1
                if fragment.session!=self.session:
                    raise RuntimeError("wrong-session BLE packet")
                verdict=self.capture.accept(fragment)
                if verdict=="duplicate":
                    self.replayed_packets+=1
                elif verdict=="gap":
                    # Do not write RESUME during an unrestricted notify stream.
                    # The PSRAM cache holds the complete unacknowledged source.
                    self.missing_events+=1

            async def pause_and_checkpoint():
                nonlocal subscribed
                if subscribed:
                    await client.stop_notify(DATA)
                    subscribed=False
                # Drain notifications already delivered to the event loop.
                await asyncio.sleep(0)
                while not queue.empty():
                    ingest(queue.get_nowait())
                if overflow[0]:
                    raise RuntimeError("host BLE notification queue overflow; capture not qualified")
                return self.capture.checkpoint()

            async def live_checkpoint():
                # CCCD unsubscribe stops the send cursor, not sensor acquisition.
                # Preserve the original session; ACK only durable contiguous data.
                nonlocal subscribed
                ack = await pause_and_checkpoint()
                state = await self.status(client)
                if state['mode'] != 1 or not state['acknowledged'] <= ack <= state['produced']:
                    raise RuntimeError('unexpected live checkpoint state')
                self.max_observed_unacked_bytes = max(self.max_observed_unacked_bytes,
                    state['produced'] - state['acknowledged'])
                await self.write(client,control('A',self.session,ack))
                deadline = time.monotonic()+3
                while True:
                    state = await self.status(client)
                    if state['acknowledged'] == ack:
                        break
                    if state['acknowledged'] > ack or state['mode'] != 1:
                        raise RuntimeError('live ACK state disagrees with durable offset')
                    if time.monotonic() >= deadline:
                        raise ConnectionError('live ACK did not settle; reattach same session')
                    await asyncio.sleep(0.1)
                self.live_checkpoints += 1
                print('VBT_EVENT CHECKPOINT',ack,flush=True)
                if self.stop_requested.is_set() or (self.until is not None and time.monotonic()>=self.until):
                    return
                await client.start_notify(DATA,receive)
                subscribed=True
                await self.write(client,control('R',self.session,ack))
                self.next_checkpoint = time.monotonic()+self.CHECKPOINT_INTERVAL

            before=await self.status(client)
            if before["version"]!=4:
                raise RuntimeError("protocol-v4 firmware required; no changes made")
            await client.start_notify(DATA,receive)
            subscribed=True
            try:
                await self.attach(client)
                # Control only in quiet windows; CoreBluetooth ATT Code 17
                # was observed when polling during active notifications.
                while (client.is_connected and (self.until is None or time.monotonic()<self.until)
                       and not self.stop_requested.is_set()):
                    if self.periodic_ack and time.monotonic() >= self.next_checkpoint:
                        await live_checkpoint()
                        continue
                    if (self.test_disconnect_at_s is not None
                            and not self.test_disconnect_injected
                            and time.monotonic() >= self.started_at+self.test_disconnect_at_s):
                        # Normal disconnect, not process kill/power cycle.
                        # The next connection must reattach to the SAME session
                        # and recover any unacknowledged FIFO tail from PSRAM.
                        self.test_disconnect_injected=True
                        print('VBT_EVENT TEST_DISCONNECT',flush=True)
                        await client.disconnect()
                        self.capture.checkpoint()
                        return
                    if overflow[0]:
                        raise RuntimeError("host BLE notification queue overflow; capture not qualified")
                    try:
                        value=await asyncio.wait_for(queue.get(),timeout=0.2)
                    except asyncio.TimeoutError:
                        continue
                    ingest(value)
                if not client.is_connected:
                    self.capture.checkpoint()
                    return

                ack=await pause_and_checkpoint()
                if not self.stop_sent:
                    await self.write(client,b"X")
                    self.stop_sent=True
                    print('VBT_EVENT STOPPING',flush=True)
                # STOP is processed after the current sensor FIFO transaction.
                deadline=time.monotonic()+4
                while True:
                    status=await self.status(client)
                    if status["mode"]!=1:
                        break
                    if time.monotonic()>=deadline:
                        raise RuntimeError("device did not stop after X")
                    await asyncio.sleep(0.1)
                await self.write(client,control("A",self.session,ack))
                status=await self.status(client)
                target=status["produced"]
                if target<self.capture.acked:
                    raise RuntimeError("device source tail moved behind durable ACK")

                # Bounded stop-and-replay tail recovery. Each ACK/STATUS
                # happens with notifications disabled; never erase or restart
                # the session to make a failed capture appear successful.
                for _ in range(5):
                    if self.capture.acked==target:
                        # Device control handling is asynchronous; ACK can
                        # be durable before firmware publishes mode 5.
                        if status["mode"]!=5:
                            await self.write(client,control("A",self.session,self.capture.acked))
                        for _settle in range(12):
                            status=await self.status(client)
                            if status["mode"]==5:
                                break
                            await asyncio.sleep(0.15)
                        if status["mode"]==5:
                            self.capture.validate_final(status)
                            self.outcome="PASS"
                            self.finished=True
                            # Optional read-only characteristic after final
                            # v4 CRC: never ATT-poll while streaming or alter
                            # raw/ACK integrity if the old firmware lacks it.
                            try:
                                raw=bytes(await client.read_gatt_char(TEMPERATURE))
                                self.sensor_temperature=unpack_temperature(raw,self.session)
                            except (BleakError,OSError,ValueError) as exc:
                                self.temperature_warning=str(exc)
                            break
                    if self.finished:
                        break
                    if self.capture.acked>=target:
                        raise RuntimeError("final ACK/status did not settle")
                    await client.start_notify(DATA,receive)
                    subscribed=True
                    await self.write(client,control("R",self.session,self.capture.acked))
                    replay_deadline=time.monotonic()+25
                    while client.is_connected and self.capture.received<target:
                        if overflow[0]:
                            raise RuntimeError("host BLE notification queue overflow; capture not qualified")
                        if time.monotonic()>=replay_deadline:
                            break
                        try:
                            value=await asyncio.wait_for(queue.get(),timeout=1.5)
                        except asyncio.TimeoutError:
                            break
                        ingest(value)
                    if not client.is_connected:
                        self.capture.checkpoint()
                        return
                    ack=await pause_and_checkpoint()
                    await self.write(client,control("A",self.session,ack))
                    status=await self.status(client)
                    if status["produced"]!=target:
                        raise RuntimeError("source changed after STOP")
                if not self.finished:
                    raise RuntimeError("v4 stopped tail did not fully replay/ACK")
            finally:
                if client.is_connected and subscribed:
                    try:await client.stop_notify(DATA)
                    except Exception:pass

    async def run(self):
        if self.resume and not self.prefix.with_suffix(".state.json").exists():
            raise FileNotFoundError("cannot resume: no durable capture checkpoint")
        if not self.resume and any(self.prefix.with_suffix(ext).exists()
            for ext in (".fifo.bin",".anchors.jsonl",".state.json")):
            raise FileExistsError("capture already exists; choose another prefix or --resume")
        try:
            while not self.finished:
                if self.reconnect_started is not None and (
                    time.monotonic()-self.reconnect_started>self.reconnect_seconds):
                    raise TimeoutError("reconnect window exceeded; buffer may have overflowed")
                try:
                    await self.one_connection()
                    if self.finished:break
                    if self.reconnect_started is None:
                        self.reconnect_started=time.monotonic()
                    print('VBT_EVENT LINK_LOST',flush=True)
                except (RuntimeError,ValueError,FileNotFoundError):
                    raise
                except (BleakError,OSError,ConnectionError,asyncio.TimeoutError) as exc:
                    if self.session is None:raise
                    print('VBT_EVENT LINK_LOST',flush=True)
                    print("BLE connection interrupted:",exc)
                    if self.reconnect_started is None:
                        self.reconnect_started=time.monotonic()
                await asyncio.sleep(0.4)
            return True
        except Exception as exc:
            self.error=str(exc)
            self.outcome="FAIL"
            raise
        finally:
            if self.capture is not None:
                # Failure is explicit; an earlier per-offset ACK is not
                # retracted when later BLE data is missing.
                self.capture.close()
            report={"integrity":self.outcome,"session":self.session,
                    "received_packets":self.received_packets,
                    "duplicate_packets":self.replayed_packets,
                    "gap_events":self.missing_events,
                    "reconnections":self.reconnections,
                    "live_checkpoints":self.live_checkpoints,
                    "max_observed_unacked_bytes":self.max_observed_unacked_bytes,
                    "test_disconnect_injected":self.test_disconnect_injected,
                    "test_disconnect_at_s":self.test_disconnect_at_s,
                    "last_status":self.latest_status,
                    "sensor_temperature":self.sensor_temperature,
                    "temperature_warning":self.temperature_warning,
                    "error":self.error,
                    "finished_utc":dt.datetime.now(dt.timezone.utc).isoformat()}
            path=self.prefix.with_suffix(".result.json")
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(json.dumps(report,indent=2)+"\n")
            print("RESULT",path,report["integrity"],report["error"])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    duration = parser.add_mutually_exclusive_group()
    duration.add_argument("--seconds",type=float,default=60,
                        help="capture duration, including disconnects")
    duration.add_argument("--until-stop",action="store_true",
                          help="open-ended recording with periodic durable ACK; stop cooperatively")
    parser.add_argument("--prefix",type=Path,required=True)
    parser.add_argument("--reconnect-seconds",type=float,default=65)
    parser.add_argument("--device-id",default=None,
                        help="require this discovered BLE device identifier")
    parser.add_argument("--signal-stop",action="store_true",
                        help="legacy Unix SIGUSR1 orderly stop (not Windows)")
    parser.add_argument("--stdin-stop",action="store_true",
                        help="accept a line containing X on standard input for orderly STOP/ACK/CRC")
    parser.add_argument("--calibration",action="store_true",
                        help="5-second still session; use optional C when supported, else normal S")
    parser.add_argument("--test-disconnect-at",type=float,default=None,
                        help="optional ONE host-side BLE disconnect at N seconds from capture start; "+
                             "device remains powered; same-session PSRAM replay is required")
    parser.add_argument("--resume",action="store_true",
                        help="resume an existing durable same-session checkpoint")
    a=parser.parse_args()
    if not math.isfinite(a.seconds) or a.seconds<=0 or not math.isfinite(a.reconnect_seconds) or a.reconnect_seconds<=0:
        parser.error("seconds and reconnect-seconds must be finite and positive")
    if a.until_stop and (not (a.stdin_stop or a.signal_stop) or a.calibration or a.test_disconnect_at is not None):
        parser.error("open-ended capture requires an explicit stop control and normal recording mode")
    if a.test_disconnect_at is not None and (a.resume or a.calibration or
            not 5 <= a.test_disconnect_at <= a.seconds-20):
        parser.error("test disconnect requires new non-calibration capture, at least 5s in and 20s before stop")
    runner=Run(a.prefix,None if a.until_stop else a.seconds,a.reconnect_seconds,a.resume,a.device_id,
               calibration=a.calibration,test_disconnect_at_s=a.test_disconnect_at)
    if a.signal_stop:
        if not hasattr(signal,"SIGUSR1"):
            parser.error("--signal-stop is supported only on Unix; use --stdin-stop")
        # Keep legacy CLI compatibility; the capture loop still owns BLE.
        signal.signal(signal.SIGUSR1,lambda _sig,_frame: runner.stop_requested.set())
    if a.stdin_stop:
        # The daemon reads the raw OS fd, not sys.stdin.buffer: avoid Python's
        # buffered-I/O lock during interpreter teardown after a terminal RESULT.
        # Long-lived GUI children stop cooperatively on parent pipe closure.
        threading.Thread(target=watch_stdin_stop,
                         args=(runner.stop_requested,sys.stdin.fileno(),runner.periodic_ack),
                         daemon=True).start()
    asyncio.run(runner.run())


if __name__=="__main__":
    main()
