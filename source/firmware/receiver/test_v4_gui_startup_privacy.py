"""Startup must map a Tk window without synchronous Documents directory access."""
import threading
import time
import tkinter as tk
from pathlib import Path
import capture_gui_v4 as gui

wait=threading.Event()
entered=threading.Event()
original_scan=gui.Gui._scan_recent_prefixes
original_mkdir=Path.mkdir

def blocked_scan(directory):
    entered.set()
    if not wait.wait(4):
        raise AssertionError('test scan release timed out')
    return []

def no_mkdir(self,*args,**kwargs):
    if threading.current_thread() is threading.main_thread():
        raise AssertionError('Tk startup must not create a Documents directory')
    # No privacy or filesystem changes are made during this synthetic test.
    return None

try:
    gui.Gui._scan_recent_prefixes=staticmethod(blocked_scan)
    Path.mkdir=no_mkdir
    root=tk.Tk()
    begin=time.monotonic()
    app=gui.Gui(root)
    assert time.monotonic()-begin<1.0,'GUI constructor synchronously blocked'
    assert app.recent_prefixes==[]
    root.update()
    assert entered.wait(1),'initial scan was not dispatched in a worker'
    assert root.winfo_ismapped(),'Tk root did not map while a filesystem scan waited'
    assert app.recent_count.get()=='Loading recent recordings…'
    # A later manual refresh must supersede any stale background result.
    gui.Gui._scan_recent_prefixes=staticmethod(lambda directory:[])
    app._refresh_recent_trials()
    app.events.put(('initial_recent',Path(app.output_dir.get()),0,[],[],'OLD'))
    app.tick()
    assert 'OLD' not in app.recent_count.get()
    print('privacy-gated first-run startup: mapped root while directory worker blocked; stale-result protection PASS')
finally:
    wait.set()
    gui.Gui._scan_recent_prefixes=original_scan
    Path.mkdir=original_mkdir
    if 'app' in locals() and app.loop.is_running():
        app.loop.call_soon_threadsafe(app.loop.stop)
    if 'root' in locals():root.destroy()
