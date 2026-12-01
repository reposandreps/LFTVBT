"""Optional Battery Level read must not gate existing v4 BLE capture."""
import asyncio
import queue
from types import SimpleNamespace
from bleak.exc import BleakError
import capture_gui_v4 as gui
from v4_recovery import STATUS, STATUS_HEADER

class FakeClient:
    support=True
    level=b'\x14'
    def __init__(self, dev,timeout,disconnected_callback):
        self.is_connected=False
        self.disconnected_callback=disconnected_callback
    async def connect(self):
        self.is_connected=True
    async def disconnect(self):
        self.is_connected=False
    async def read_gatt_char(self,uuid):
        if uuid==STATUS:
            return STATUS_HEADER.pack(4,0,800,0,0,0,0,0,0,0,0,0,0,517,0)
        assert uuid==gui.BATTERY_LEVEL_UUID
        if not self.support:
            raise BleakError('standard Battery Service absent in current v4')
        return self.level

async def fake_lookup():
    return SimpleNamespace(address='FAKE',name='SIMULATED V4')

gui.lookup=fake_lookup
gui.BleakClient=FakeClient

async def check():
    for supported,level,expected in ((True,b'\x14',20),(False,b'',None),
                                     (True,b'',None),(True,b'\xff',None)):
        FakeClient.support=supported
        FakeClient.level=level
        app=SimpleNamespace(events=queue.SimpleQueue(),client=None)
        result=await gui.Gui._connect(app)
        assert result['battery']==expected
        assert result['status']['version']==4
        await gui.Gui._disconnect(app)

asyncio.run(check())
print('PASS: battery 20%, absent service, empty and invalid BLE value')
