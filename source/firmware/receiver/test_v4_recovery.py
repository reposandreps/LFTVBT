import json
import tempfile
from pathlib import Path
from v4_recovery import (DATA_HEADER,STATUS_HEADER,CONTROL_HEADER,
                         DurableRawCapture,Fragment,control,
                         unpack_fragment,unpack_status)

SID=0x88aabbccddee0123
def fragment(offset,payload,block=0,tick=0xfffffe):
    f=Fragment(SID,offset,block,1000,tick,1010,1020,payload)
    return unpack_fragment(f.pack())
with tempfile.TemporaryDirectory() as temp:
    prefix=Path(temp)/"test"
    c=DurableRawCapture(prefix,SID)
    f1=fragment(0,b"ab",0)
    f2=fragment(2,b"cde",0)
    f3=fragment(5,b"fgh",5,0x000002)
    assert c.accept(f1)=="append"
    assert c.checkpoint()==2
    assert c.accept(f3)=="gap" and c.missing==2
    assert c.accept(f2)=="append" and c.missing is None
    assert c.accept(f1)=="duplicate"
    assert c.accept(f3)=="append"
    assert c.checkpoint()==8
    assert c.acked==8
    assert c.raw_path.read_bytes()==b"abcdefgh"
    assert len(c.anchors)==2
    try:c.accept(fragment(0,b"XX"))
    except ValueError as e: assert "differ" in str(e)
    else:raise AssertionError("corrupt replay was accepted")
    try:c.accept(fragment(0,b"ab",0,tick=12345))
    except ValueError as e: assert "anchor" in str(e)
    else:raise AssertionError("corrupt replay anchor was accepted")
    try:c.accept(Fragment(SID+1,8,8,1,2,3,4,b"z"))
    except ValueError:pass
    else:raise AssertionError("other session packet accepted")
    c.close()
    # Reopen with durable checkpoint and adapt to different BLE fragment size.
    c=DurableRawCapture(prefix,SID,resume=True)
    assert c.received==8 and c.crc32==json.loads(c.state_path.read_text())["crc32"]
    assert c.accept(fragment(8,b"ijkl",8))=="append"
    assert c.checkpoint()==12
    status=dict(session=SID,mode=5,produced=12,acknowledged=12,
                crc32=c.crc32,dropped_bytes=0,bus_errors=0)
    assert c.validate_final(status)
    for field,value in (("mode",2),("produced",13),("crc32",42),("dropped_bytes",1)):
        other={**status,field:value}
        try:c.validate_final(other)
        except ValueError:pass
        else:raise AssertionError("invalid final accepted "+field)
    c.close()
    assert c.raw_path.read_bytes()==b"abcdefghijkl"
    # Separate disk prefix must never silently overwrite prior output.
    try:DurableRawCapture(prefix,SID)
    except FileExistsError:pass
    else:raise AssertionError("overwrote capture")
for cmd in ("S","X"):
    assert control(cmd)==cmd.encode()
assert len(control("A",SID,12))==17
assert len(control("R",SID,8))==17
for candidate in ("F","A"):
    try:control(candidate)
    except ValueError:pass
    else:raise AssertionError("invalid command accepted")
for packet in (b"x",fragment(0,b"a").pack()[:-1],
               Fragment(SID,0,0,5,0x1000000,5,5,b"a").pack()):
    try:unpack_fragment(packet)
    except ValueError:pass
    else:raise AssertionError("invalid packet accepted")
v=STATUS_HEADER.pack(4,5,800,SID,12,12,12,0x21,0,0,0,3,0,517,0)
assert unpack_status(v)["replay_bytes"]==3
assert DATA_HEADER.size==42 and STATUS_HEADER.size==64 and CONTROL_HEADER.size==17
print("v4 host recovery: byte reassembly, missing-fragment replay, checkpoint, crash-resume, CRC32, status and command framing PASS")