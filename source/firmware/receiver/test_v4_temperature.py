import struct
from v4_recovery import TEMPERATURE_HEADER,unpack_temperature

def pack(flags=3,session=42,a=1024,b=1280):
    return TEMPERATURE_HEADER.pack(1,flags,0,session,a,b)
assert TEMPERATURE_HEADER.size==16
v=unpack_temperature(pack(),42)
assert v['start_c']==25.0 and v['end_c']==25.5 and v['correction']=='none'
v=unpack_temperature(pack(flags=1,b=-32768),42)
assert v['end_c'] is None and v['start_c']==25.0
v=unpack_temperature(pack(flags=0,a=-32768,b=-32768),42)
assert v['start_c'] is None and v['end_c'] is None
for bad,session in [(pack(session=44),42),(pack(flags=7),42),
                    (pack(a=-32768),42),(pack()[:-1],42)]:
    try:unpack_temperature(bad,session)
    except ValueError:pass
    else:raise AssertionError('accepted invalid temp metadata')
print('PASS: BMI270 temperature conversion, missing values, CRC-independent metadata parsing, session gating')
