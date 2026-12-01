"""PSRAM-only FIFO protocol-v4 wire contract and durable Mac receiver core.

Everything is byte-offset-based; BLE notifications are not durable ACKs.
No accelerometer interpretation, resampling or estimated time synthesis.
"""
from __future__ import annotations
import json
import os
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

SERVICE = "137a4b00-42a6-44d6-987e-b310174d0001"
DATA = "137a4b00-42a6-44d6-987e-b310174d0002"
CONTROL = "137a4b00-42a6-44d6-987e-b310174d0003"
STATUS = "137a4b00-42a6-44d6-987e-b310174d0004"
CAL_CAPS = "137a4b00-42a6-44d6-987e-b310174d0005"
TEMPERATURE = "137a4b00-42a6-44d6-987e-b310174d0006"
DATA_HEADER = struct.Struct("<QQQIIIIH") # 42 bytes, no v3 reinterpretation
STATUS_HEADER = struct.Struct("<BBHQQQQIIIIIIHH") # 64 bytes
CONTROL_HEADER = struct.Struct("<cQQ") # 17 bytes
TEMPERATURE_HEADER = struct.Struct("<BBHQhh") # metadata only, 16 bytes
assert DATA_HEADER.size == 42 and STATUS_HEADER.size == 64
assert CONTROL_HEADER.size == 17

STATUS_FIELDS = ("version","mode","odr_hz","session","oldest","produced",
                 "acknowledged","crc32","dropped_bytes","bus_errors",
                 "notify_errors","replay_bytes","command_errors",
                 "peer_mtu","retained_records")


@dataclass(frozen=True)
class Fragment:
    session: int
    offset: int
    block_start: int
    fifo_end_us: int
    tick24: int
    clock_start_us: int
    clock_end_us: int
    data: bytes

    def pack(self):
        return DATA_HEADER.pack(
            self.session,self.offset,self.block_start,self.fifo_end_us,
            self.tick24,self.clock_start_us,self.clock_end_us,len(self.data)
        ) + self.data

    def anchor_record(self):
        return {"start":self.block_start,"fifo_end_us":self.fifo_end_us,
                "tick24":self.tick24,"clock_start_us":self.clock_start_us,
                "clock_end_us":self.clock_end_us}


def unpack_fragment(packet: bytes) -> Fragment:
    if len(packet) < DATA_HEADER.size:
        raise ValueError("short v4 packet")
    sid,offset,block_start,fifo_end,tick,start,end,n = DATA_HEADER.unpack_from(packet)
    if (sid == 0 or n == 0 or n != len(packet)-DATA_HEADER.size or
            tick > 0xffffff or block_start > offset or
            offset+n > (1<<64)-1 or offset-block_start > 0xffff):
        raise ValueError("invalid v4 FIFO fragment")
    return Fragment(sid,offset,block_start,fifo_end,tick,start,end,
                    bytes(packet[DATA_HEADER.size:]))


def unpack_status(value: bytes) -> dict:
    if len(value) != STATUS_HEADER.size:
        raise ValueError("incorrect v4 STATUS length")
    data=dict(zip(STATUS_FIELDS,STATUS_HEADER.unpack(value)))
    if data["version"] != 4 or data["session"] == 0 and data["mode"] not in (0,3):
        raise ValueError("incorrect v4 protocol/session status")
    if not (data["oldest"] <= data["produced"] and
            data["acknowledged"] <= data["produced"]):
        raise ValueError("invalid v4 counters")
    return data


def unpack_temperature(value: bytes, expected_session: int) -> dict:
    """Decode optional start/stop BMI270 die temperatures from own BLE UUID.

    Bosch's raw 16-bit two's complement temperature conversion is 23°C +
    raw/512; 0x8000 is explicitly invalid and never interpreted as a number.
    The values are diagnostic sidecar metadata, NOT a software correction.
    """
    if len(value) != TEMPERATURE_HEADER.size:
        raise ValueError('incorrect optional temperature length')
    version,flags,reserved,session,start,end=TEMPERATURE_HEADER.unpack(value)
    if version != 1 or reserved or flags & ~3 or session != expected_session:
        raise ValueError('temperature metadata version/flags/session mismatch')
    if (flags & 1 and start==-32768) or (flags & 2 and end==-32768):
        raise ValueError('invalid temperature raw value marked valid')
    def celsius(raw, enabled):
        return round(23.0 + raw/512.0,4) if enabled else None
    return {'kind':'BMI270 die temperature','version':version,
            'start_c':celsius(start, bool(flags&1)),
            'end_c':celsius(end,bool(flags&2)),
            'start_raw':start if flags&1 else None,
            'end_raw':end if flags&2 else None,
            'timing':'start=recent idle sample (<=5s), end=first post-STOP read',
            'correction':'none'}


def control(command: str, session: int | None = None, offset: int | None = None):
    if command in ("S","X") and session is None and offset is None:
        return command.encode("ascii")
    if command not in ("A","R") or session is None or offset is None:
        raise ValueError("invalid v4 control command")
    if not (0 < session < (1<<64) and 0 <= offset < (1<<64)):
        raise ValueError("out of range v4 control")
    return CONTROL_HEADER.pack(command.encode("ascii"),session,offset)


class DurableRawCapture:
    """Single-source strictly ordered raw FIFO stream and checkpoint.

    Files: .fifo.bin + .anchors.jsonl + .state.json. Every ACK requires
    both raw/anchor fsync AND durable atomic state checkpoint first.
    Crash recovery discards bytes written beyond the last checkpoint.
    Caller serializes application of fragments and controls BLE callbacks.
    """
    def __init__(self,prefix: str | Path,session: int, resume=False):
        self.prefix=Path(prefix)
        self.prefix.parent.mkdir(parents=True,exist_ok=True)
        self.raw_path=self.prefix.with_suffix(".fifo.bin")
        self.anchors_path=self.prefix.with_suffix(".anchors.jsonl")
        self.state_path=self.prefix.with_suffix(".state.json")
        self.session=session
        self.received=0
        self.acked=0
        self.crc32=0
        self.anchors={}
        self.missing=None
        if not (0<session<(1<<64)):
            raise ValueError("invalid session")
        if resume:
            self._restore()
        else:
            if any(x.exists() for x in (self.raw_path,self.anchors_path,self.state_path)):
                raise FileExistsError("capture already exists; resume by session instead")
            self.raw=open(self.raw_path,"w+b",buffering=0)
            self.anchor_file=open(self.anchors_path,"a+",encoding="utf-8")
            self.checkpoint()

    def _restore(self):
        state=json.loads(self.state_path.read_text())
        if state.get("session")!=self.session or state.get("version")!=4:
            raise ValueError("stored session does not match current device")
        offset=int(state["acked_offset"])
        if offset<0:
            raise ValueError("invalid stored offset")
        self.raw=open(self.raw_path,"r+b",buffering=0)
        if os.fstat(self.raw.fileno()).st_size<offset:
            raise ValueError("raw file shorter than acknowledged checkpoint")
        self.raw.truncate(offset)
        self.raw.seek(0)
        crc=0
        while True:
            data=self.raw.read(min(65536,offset-self.raw.tell()))
            if not data:break
            crc=zlib.crc32(data,crc)
        if crc != state.get("crc32"):
            raise ValueError("on-disk FIFO checksum disagrees with checkpoint")
        self.received=self.acked=offset
        self.crc32=crc
        # Remove any unfinished anchor lines after the committed offset.
        saved={}
        if self.anchors_path.exists():
            for line in self.anchors_path.read_text().splitlines():
                if not line.strip():continue
                a=json.loads(line)
                if a["start"]<offset:saved[a["start"]]=a
        self.anchors=saved
        with open(self.anchors_path,"w",encoding="utf-8") as out:
            for key in sorted(saved):
                out.write(json.dumps(saved[key],sort_keys=True)+"\n")
            out.flush()
            os.fsync(out.fileno())
        self.anchor_file=open(self.anchors_path,"a+",encoding="utf-8")
        self.raw.seek(offset)

    def accept(self, fragment: Fragment):
        """Returns 'append', 'duplicate' or 'gap'. Never fills a missing span."""
        if fragment.session != self.session:
            raise ValueError("fragment belongs to different capture session")
        if fragment.offset > self.received:
            self.missing=self.received
            return "gap"
        end=fragment.offset+len(fragment.data)
        overlap=min(end,self.received)-fragment.offset
        if overlap:
            self.raw.seek(fragment.offset)
            if self.raw.read(overlap)!=fragment.data[:overlap]:
                raise ValueError("replayed FIFO bytes differ from committed stream")
        anchor=fragment.anchor_record()
        existing=self.anchors.get(fragment.block_start)
        if existing is not None and existing!=anchor:
            raise ValueError("conflicting FIFO-read anchor for same block")
        if end <= self.received:
            self.raw.seek(self.received)
            return "duplicate"
        if fragment.offset < self.received:
            remaining=fragment.data[overlap:]
        else:
            remaining=fragment.data
        self.raw.seek(self.received)
        self.raw.write(remaining)
        self.crc32=zlib.crc32(remaining,self.crc32)
        self.received+=len(remaining)
        if existing is None:
            self.anchors[fragment.block_start]=anchor
            self.anchor_file.write(json.dumps(anchor,sort_keys=True)+"\n")
        if self.missing is not None and self.received>self.missing:
            self.missing=None
        return "append"

    def checkpoint(self):
        """Flush all raw bytes/anchors and a restart-safe checkpoint BEFORE ACK."""
        self.raw.flush()
        os.fsync(self.raw.fileno())
        self.anchor_file.flush()
        os.fsync(self.anchor_file.fileno())
        checkpoint={"version":4,"session":self.session,
                    "acked_offset":self.received,"crc32":self.crc32}
        temporary=self.state_path.with_name(self.state_path.name+".tmp")
        with open(temporary,"w",encoding="utf-8") as f:
            json.dump(checkpoint,f,sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary,self.state_path)
        # Sync directory so an acknowledged state rename survives a crash.
        directory=os.open(self.state_path.parent,os.O_RDONLY)
        try:os.fsync(directory)
        finally:os.close(directory)
        self.acked=self.received
        return self.acked

    def validate_final(self,device_status:dict):
        if device_status.get("session")!=self.session:
            raise ValueError("final session mismatch")
        if device_status.get("mode")!=5:
            raise ValueError("recording not fully stopped and acknowledged")
        if device_status.get("dropped_bytes") or device_status.get("bus_errors"):
            raise ValueError("device source reported unrecoverable data error")
        if device_status["produced"]!=self.acked or device_status["acknowledged"]!=self.acked:
            raise ValueError("receiver and device final offsets disagree")
        if device_status["crc32"]!=self.crc32:
            raise ValueError("device and persisted FIFO CRC32 differ")
        return True

    def close(self):
        self.anchor_file.close()
        self.raw.close()