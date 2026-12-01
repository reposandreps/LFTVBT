"""Host-side wire-format assertions (no device required)."""
import struct

SAMPLE = struct.Struct("<II6h")
STATUS_V1 = struct.Struct("<BBHIIII")
STATUS_V2 = struct.Struct("<BBHIIIIHBBII")
CAL = struct.Struct("<BB6h")
assert SAMPLE.size == 20
assert STATUS_V1.size == 20
assert STATUS_V2.size == 32
assert CAL.size == 14

packet = SAMPLE.pack(4294967295, 4294967200, -3, 4, 5, -6, 7, 8)
assert SAMPLE.unpack(packet) == (4294967295, 4294967200, -3, 4, 5, -6, 7, 8)
batch = b"".join(SAMPLE.pack(i, 1000 + i*5000, -i, i, 1, 2, 3, 4)
                 for i in range(8))
assert len(batch) == 160
parsed = list(SAMPLE.iter_unpack(batch))
assert len(parsed) == 8 and [r[0] for r in parsed] == list(range(8))

status = STATUS_V2.pack(2, 0, 200, 100, 0, 0, 20000, 185, 2, ord("C"), 1, 128)
assert STATUS_V2.unpack(status)[7:] == (185, 2, ord("C"), 1, 128)
print("Raw packet, BLE batch, v2 status, and signed axis tests OK")
