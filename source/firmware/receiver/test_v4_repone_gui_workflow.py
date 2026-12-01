"""RepOne GUI control lifecycle and frozen child dispatch, without any live BLE."""
import io
import json
import subprocess
import sys
import tempfile
import tkinter as tk
from pathlib import Path

import capture_gui_v4 as gui
from repone_reference import source_files
from reference_devices import REPONE

with tempfile.TemporaryDirectory() as temp:
    root = tk.Tk(); root.withdraw()
    app = gui.Gui(root)
    app.output_dir.set(temp)
    assert app.workspace_mode == 'normal'
    assert app.reference_client is None
    assert app.reference_device_id is None
    assert app.reference_process is None
    assert not app.reference_connected
    assert app.b_start.enabled is False
    assert app.reference_selection.get() == 'None'
    assert 'repone' not in app.nav_buttons
    assert not app.b_reference_connect.winfo_manager()
    assert app.show_workspace('diagnostics')
    assert app.b_reference_diagnostic.enabled
    assert app.show_workspace('repone')
    assert app.nav_buttons['diagnostics'].accent
    app.reference_selection.set('RepOne Tether'); app._reference_selected()
    assert app.reference_card.winfo_manager() == 'pack'
    assert app.graph_stack.winfo_manager() == ''
    assert app.right_sections['repone'].winfo_manager() == 'pack'
    assert not app.b_reference_start.enabled
    assert app.b_reference_connect.enabled
    assert app.capture_card.winfo_manager() == ''
    assert 'Connect RepOne' in app.reference_log.get('1.0', 'end')

    labels = []
    def fake_reference_async(coro, label):
        labels.append(label)
        coro.close()
    app._reference_async = fake_reference_async
    app.reference_connect()
    assert labels == ['connect']
    app._handle_event(('reference_ok', 'connect', {'id':'fake-repone','name':'RepOne fake'}))
    assert app.reference_connected
    assert app.reference_device_id == 'fake-repone'
    assert app.b_reference_start.enabled
    assert not app.b_start.enabled

    app.reference_start()
    assert labels[-1] == 'start_disconnect'
    launched=[]
    app._launch_reference=lambda:launched.append(True)
    app._handle_event(('reference_ok', 'start_disconnect', True))
    assert launched == [True]
    assert not app.reference_connected

    app._reference_log_event('REPONE_EVENT READY')
    assert app.reference_started
    assert 'PULL THE TETHER NOW' in app.reference_capture_state.get()
    app._reference_log_event('REPONE_EVENT BULK 7 20')
    assert app.reference_bulk_counts[7] == 20
    info={'device_rep_id':7,'rep_number':8,'mean_velocity_m_s':0.9,
          'peak_velocity_m_s':1.8,'rom_m':0.45,'duration_s':0.5,'expected_bulk':188}
    app._reference_log_event('REPONE_EVENT SUMMARY '+json.dumps(info))
    assert app.reference_counts.get() == 'Summaries: 1  ·  Bulk samples: 20'
    assert 'Rep 8' in app.reference_log.get('1.0','end')

    class FakeProcess:
        def __init__(self):
            self.stdin=io.StringIO()
        def poll(self): return None
    app.reference_process=FakeProcess()
    app.reference_stop()
    assert app.reference_process.stdin.getvalue() == 'X\n'
    assert app.reference_stopping
    app.reference_stop()
    assert app.reference_process.stdin.getvalue() == 'X\n'
    assert not app.show_workspace('normal')

    prefix=Path(temp)/'repone-diagnostic-fake'
    app.reference_prefix=prefix
    _, report_file=source_files(prefix)
    sample_report={'integrity':'INCOMPLETE','error':None,'analysis':{'reps':[], 'parse_errors':[], 'notes':[]}}
    report_file.write_text(json.dumps(sample_report))
    app._reference_completed(0)
    assert app.reference_process is None
    assert app.reference_last_prefix==prefix
    assert 'INCOMPLETE' in app.reference_capture_state.get()
    app.show_reference_report()
    assert 'No RepOne' in app.reference_log.get('1.0','end')
    assert app.show_workspace('normal')
    assert app.reference_card.winfo_manager()==''
    assert app.graph_stack.winfo_manager()=='pack'
    assert app.capture_card.winfo_manager()=='pack'
    assert app.b_reference_start.cget('text')=='Start RepOne test'
    assert REPONE.command(prefix, 'fake-repone', diagnostic=True)[:3] == [sys.executable, '-u', str(gui.HERE/'repone_reference.py')]
    old_frozen=getattr(sys,'frozen',None)
    sys.frozen=True
    try:
        assert REPONE.command(prefix, 'fake-repone', diagnostic=True)[:2]==[sys.executable, '--repone-receiver']
    finally:
        if old_frozen is None:del sys.frozen
        else:sys.frozen=old_frozen
    app.loop.call_soon_threadsafe(app.loop.stop)
    root.destroy()

child=subprocess.run([sys.executable,str(Path(gui.__file__).resolve()),
                      '--repone-receiver','--help'],capture_output=True,text=True,timeout=10)
assert child.returncode==0,child.stderr
assert '--stdin-stop' in child.stdout and '--device-id' in child.stdout
print('RepOne separate GUI lifecycle, READY/results, stop, normal M5, frozen dispatch PASS')
