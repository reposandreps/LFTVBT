"""Protocol-v2/v3 FIFO packet and timing-anchor fixture tests."""
import csv
import io
import struct
from capture_fifo_raw import (
    FifoDecoder, HEADER_V2, HEADER_V3, STAT, DIAG,
    SensorAnchorTracker, unpack_packet, integrity_failures,
    diagnostic_qualification_failures
)

assert HEADER_V2.size == 10 and HEADER_V3.size == 22 and STAT.size == 40 and DIAG.size == 32
assert DIAG.unpack(DIAG.pack(1,4,0,7,2,845,0,12452,123456,2)) == (1,4,0,7,2,845,0,12452,123456,2)

# Combined axes gyro(-1,2,-3), accel(200,-400,1024).
raw=bytes([0x8C,0xFF,0xFF,0x02,0x00,0xFD,0xFF,0xC8,0x00,0x70,0xFE,0x00,0x04])
meta=bytes([0x44,0x40,0x50,0x60,0x40,0x03])
packet1=HEADER_V3.pack(0,123450,0x00ABCD,123460,123500,4)+raw[:4]
packet2=HEADER_V3.pack(1,123450,0x00ABCD,123460,123500,len(raw[4:]+meta))+raw[4:]+meta
decoder=FifoDecoder(csv.writer(out:=io.StringIO()))
tracker=SensorAnchorTracker()
for packet in (packet1,packet2):
    seq,read_us,payload,anchor=unpack_packet(packet,3)
    assert anchor==(0xABCD,123460,123500) and read_us==123450
    tracker.observe(*anchor,read_us)
    decoder.feed(payload,"2026-11-15T00:00:00Z",read_us)
rows=list(csv.reader(io.StringIO(out.getvalue())))
assert len(rows)==3
assert rows[0][3:9]==["200","-400","1024","-1","2","-3"]
assert rows[1][9]==str(0x605040) and rows[2][10]=="3"
assert decoder.malformed==0 and decoder.skipped==3
assert tracker.summary()["anchors"]==1  # chunks from the same sensor read

# Legacy v2 packets must remain decodable.
seq,read_us,payload,anchor=unpack_packet(HEADER_V2.pack(4,123400,3)+b"abc",2)
assert seq==4 and payload==b"abc" and anchor is None
for payload in (b"x",HEADER_V3.pack(0,1,2,3,4,10)+b"x"):
    try:unpack_packet(payload,3)
    except ValueError:pass
    else:raise AssertionError("invalid packet was accepted")

# 24-bit sensor clock wraps after ~655s, 32-bit host micros() after ~71.6min.
t=SensorAnchorTracker()
a=t.observe(0xFFFFE0,0xFFFFFF40,0xFFFFFF80,0xFFFFFF20)
b=t.observe(0x000000,0x00000422,0x00000462,0x00000400)
assert a is not None and b is not None
assert b["sensor_ticks_since_first"]==32
assert b["host_us_since_first"]==(0x422-0xFFFFFF40)&0xffffffff
assert t.summary()["anchors"]==2 and t.summary()["invalid_anchors"]==0

# A missing BLE notification must not fuse the tails of two FIFO frames.
decoder2=FifoDecoder(csv.writer(io.StringIO()))
decoder2.feed(raw[:4],"t",1)
decoder2.discontinuity()
assert not decoder2.rest
print("FIFO v2/v3 decode, timing-anchor wrap and frame continuity fixtures passed")
# A raw capture is not accepted solely because its subscription completed.
from types import SimpleNamespace
def status(**overrides):
    d=dict(mode=0,queued_blocks=0,failed_notify=0,queue_drops=0,
           bus_errors=0,captured_bytes=26,sent_bytes=26,packets_attempted=2)
    d.update(overrides)
    return d
clean_decoder=SimpleNamespace(skipped=0,malformed=0,rest=b"")
clean_anchors=SimpleNamespace(bad=0)
def check(**overrides):
    kw=dict(packet_count=2,byte_count=26,gaps=0,bad=0,
            decoder=clean_decoder,anchor_tracker=clean_anchors,
            final_status=status())
    kw.update(overrides)
    return integrity_failures(**kw)
assert check()==[]
assert check(gaps=1)
assert check(final_status=status(failed_notify=2))
assert check(final_status=status(captured_bytes=39))
assert check(final_status=status(packets_attempted=3))
assert check(final_status=None)
assert check(decoder=SimpleNamespace(skipped=0,malformed=0,rest=b"\x8c"))
print("Capture end-of-session integrity checks passed")


# Recovered BLE congestion is not proof of data loss but fails strict
# qualification; absent diagnostics is valid for legacy protocol-v3 firmware.
diag=dict(version=1,retry_attempts=0,skipped_packets=0,skipped_bytes=0,
          async_tx_errors=0,terminal_failures=0)
assert diagnostic_qualification_failures(None)==[]
assert diagnostic_qualification_failures(diag)==[]
for change in ("retry_attempts","skipped_packets","skipped_bytes",
               "async_tx_errors","terminal_failures"):
    got=diagnostic_qualification_failures({**diag,change:1})
    assert got and change in got[0],(change,got)
assert diagnostic_qualification_failures(diag,read_error="timeout")
assert diagnostic_qualification_failures({**diag,"version":2})
print("Diagnostic BLE transport qualification fixtures passed")