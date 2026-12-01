"""Headless operator-flow regression: no misleading Next trial action or false saved claim."""
import io
import tempfile
import tkinter as tk
import time
from pathlib import Path
import capture_gui_v4 as gui
from trial_metadata_v4 import blank_details

class Running:
    def __init__(self):
        self.stdin=io.StringIO()
    def poll(self):
        return None

with tempfile.TemporaryDirectory() as scratch:
    root=tk.Tk()
    root.withdraw()
    app=gui.Gui(root)
    app.output_dir.set(scratch)
    app.connected=True
    app.busy_ble=False
    app.refresh_buttons()
    assert app.brand_lft_label.cget('text')=='LFT' and app.brand_lft_label.cget('fg')==gui.CYAN
    assert app.brand_vbt_label.cget('text')=='VBT' and app.brand_vbt_label.cget('fg')==gui.YELLOW
    assert app.brand_lft_label.master is app.brand_vbt_label.master
    assert app.b_start.enabled
    assert not app.b_stop.enabled
    assert app.b_start.winfo_manager()=='grid'
    assert app.b_stop.winfo_manager()=='grid'
    assert app.b_start.cget('text')=='Start recording'
    assert app.b_stop.cget('text')=='Stop recording'
    assert not app.b_next_details.winfo_manager(), 'No-op setup button must not show in setup mode'
    assert app.capture_banner_head.get()=='CONNECT DEVICE TO RECORD'
    app._populate_editor(blank_details(),'saved')
    assert app.b_next_details.winfo_manager()=='pack'
    assert app.b_next_details.enabled
    app.edit_next_trial()
    assert app.setup_mode=='next'
    assert not app.b_next_details.winfo_manager()
    proc=Running()
    app.process=proc
    app.process_started=time.monotonic()
    app.capture_kind='trial'
    app._on_log('VBT_EVENT STARTED')
    assert app.b_stop.enabled and not app.b_start.enabled
    assert app.capture_banner_head.get()=='RECORDING · IN PROGRESS'
    app.stop()
    assert proc.stdin.getvalue()=='X\n'
    assert app.capture_banner_head.get()=='SAVING RECORDING…'
    assert not app.b_stop.enabled
    app.stop()
    assert proc.stdin.getvalue()=='X\n', 'Stop+verify can only be sent once'
    valid={'integrity':'PASS','error':None,'last_status':{'mode':5,'produced':11,'acknowledged':11}}
    assert app._verified_terminal_result(valid)
    for bad in (
        None,{},dict(valid,integrity='FAIL'),
        dict(valid,error='stale'),dict(valid,last_status={'mode':5,'produced':11,'acknowledged':9}),
        dict(valid,last_status={'mode':0,'produced':11,'acknowledged':11}),
    ):
        assert not app._verified_terminal_result(bad)
    # This dry-run does not touch private capture folders or a live receiver.
    app.process=None
    app.loop.call_soon_threadsafe(app.loop.stop)
    root.destroy()
print('PASS: visible controls, setup context, state transitions, stop once, terminal-verification gate')
