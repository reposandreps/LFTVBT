"""Headless native Tk tests: two collapsible sidebars, labelled trials and CRC."""
import json
import subprocess
import tempfile
import time
import tkinter as tk
import zlib
from pathlib import Path

import capture_gui_v4 as gui
from trial_metadata_v4 import read_metadata, metadata_path

class RunningProcess:
    stdout=[]
    def poll(self):return None

class FinishedProcess:
    stdout=[]
    def poll(self):return 0

with tempfile.TemporaryDirectory() as directory:
    root=tk.Tk();root.withdraw()
    app=gui.Gui(root)
    app.connected=True;app.busy_ble=False;app.device_id='fake-device'
    app.output_dir.set(directory)
    app._async=lambda coroutine,label:coroutine.close()
    assert app.left_visible and not app.right_visible
    assert app.left_panel.winfo_manager()=='grid'
    assert not app.right_panel.winfo_manager()
    assert app.workspace_mode=='normal'
    assert not app.b_edit_details.enabled
    assert not app.b_next_details.enabled
    assert not app.b_next_details.winfo_manager(), 'Do not show inert setup action in next-recording form'
    assert app.b_start.winfo_manager()=='grid' and app.b_stop.winfo_manager()=='grid'
    assert app.b_start.master.master is app.capture_banner_title.master
    assert app.editor_heading.get()=='NEXT RECORDING · DETAILS'
    # Sidebar controls are real inline Tk widgets, not a modal Toplevel.
    app.editor_vars['exercise'].set('Squat')
    app.editor_vars['load_kg'].set('20')
    app.editor_vars['mount_position'].set('Bar shaft near left collar')
    app.editor_vars['reference_device'].set('None')
    app.editor_notes.insert('1.0','First unloaded bar test')
    assert app.show_workspace('recordings')
    assert app.left_visible and app.right_visible
    assert app.right_panel.winfo_manager()=='grid'
    assert app.show_workspace('normal')
    assert app.left_visible and not app.right_visible
    assert app.editor_vars['exercise'].get()=='Squat'
    assert app.editor_notes.get('1.0','end-1c')=='First unloaded bar test'
    assert len([w for w in root.winfo_children() if isinstance(w,tk.Toplevel)])==0

    # Freeze annotations before disconnecting preflight BLE.
    app.duration_mode.set('timed')
    app.seconds.set('25')
    assert app._begin_capture(kind='trial')
    app.refresh_buttons()  # fake _async omits normal immediate refresh
    assert app.capture_trial_details['notes']=='First unloaded bar test'
    assert app.capture_banner_head.get()=='PREPARING RECORDING'
    assert not app.b_next_details.enabled
    app.pending_start=False;app.connected=False
    real_popen=subprocess.Popen
    commands=[]
    subprocess.Popen=lambda command,**kw:(commands.append(command),RunningProcess())[1]
    try:app._launch_capture()
    finally:subprocess.Popen=real_popen
    assert len(commands)==1
    assert '--test-disconnect-at' not in commands[0]
    assert commands[0][commands[0].index('--seconds')+1]=='25.0'
    prefix=Path(app.prefix)
    assert prefix.name.startswith('v4-gui-')
    assert metadata_path(prefix).is_file()
    record=read_metadata(prefix)
    assert record['details']['exercise']=='Squat'
    assert record['details']['notes']=='First unloaded bar test'
    assert app.next_trial_details['notes']==''
    assert app.next_trial_details['exercise']=='Squat'
    assert not app.b_edit_details.enabled
    assert app.capture_banner_head.get()=='STARTING RECEIVER'
    app._on_log('VBT_EVENT STARTED')
    assert app.capture_banner_head.get()=='RECORDING · IN PROGRESS'
    assert app.b_stop.enabled and not app.b_start.enabled
    # Synthetic immutable source and terminal result fixture.
    data=(b'\x8c'+b'\0'*12)*75
    crc=zlib.crc32(data)
    session=123456789
    source={'mode':5,'session':session,'produced':len(data),
            'acknowledged':len(data),'crc32':crc,'dropped_bytes':0,
            'bus_errors':0,'notify_errors':0}
    result={'integrity':'PASS','session':session,'last_status':source,
            'error':None,'reconnections':0,'gap_events':0}
    raw=prefix.with_suffix('.fifo.bin')
    raw.write_bytes(data)
    prefix.with_suffix('.anchors.jsonl').write_text('')
    prefix.with_suffix('.state.json').write_text(json.dumps({
        'version':4,'session':session,'acked_offset':len(data),'crc32':crc}))
    res=prefix.with_suffix('.result.json')
    res.write_text(json.dumps(result))
    evidence=(raw.read_bytes(),res.read_bytes())
    # Earlier ordinary PASS was accidentally overwritten by FAIL after exit.
    app.process=FinishedProcess();app.process_started=time.monotonic()
    app.tick()
    assert app.process is None
    assert app.integrity_text.get().startswith('PASS'),app.integrity_text.get()
    assert app.record_text.get()=='Capture finished'
    assert app.capture_banner_head.get()=='TRIAL SAVED'
    assert 'CRC + ACK integrity PASS' in app.capture_banner_detail.get()
    assert app.b_edit_details.enabled
    assert (raw.read_bytes(),res.read_bytes())==evidence

    # In-app browser loads a saved trial in one list selection, no Cocoa picker.
    app._refresh_recent_trials()
    assert prefix in app.recent_prefixes
    # The toolbar action must never call native askopenfilename again.
    original_file_dialog=gui.filedialog.askopenfilename
    gui.filedialog.askopenfilename=lambda **kw:(_ for _ in ()).throw(AssertionError('native crash path'))
    try:app.b_open._activate(None)
    finally:gui.filedialog.askopenfilename=original_file_dialog
    assert app.right_visible
    assert '11/' in app._trial_label(prefix) or 'trial' in app._trial_label(prefix).lower()
    assert app.recent_list.winfo_exists()
    app.recent_list.selection_clear(0,'end')
    app.recent_list.selection_set(app.recent_prefixes.index(prefix))
    app._on_recent_selection()
    assert app.display_prefix==prefix
    assert app.integrity_text.get().startswith('PASS')
    assert app.setup_mode=='saved'
    assert app.b_next_details.enabled and app.b_next_details.winfo_manager()=='pack'
    assert app.editor_vars['exercise'].get()=='Squat'
    assert app.editor_notes.get('1.0','end-1c')=='First unloaded bar test'

    # Saved annotations edit in sidebar, no popup; raw and terminal CRC untouched.
    app.editor_vars['repetitions'].set('5')
    app.editor_notes.delete('1.0','end')
    app.editor_notes.insert('1.0','Actually completed 5 repetitions')
    app.save_saved_details()
    assert read_metadata(prefix)['details']['repetitions']==5
    assert read_metadata(prefix)['details']['notes'].startswith('Actually')
    assert (raw.read_bytes(),res.read_bytes())==evidence
    app.show_trial(prefix)
    assert '5 reps' in app.calibration_text.get()
    assert app.integrity_text.get().startswith('PASS')
    app.edit_next_trial()
    assert app.setup_mode=='next'
    assert not app.b_next_details.winfo_manager()
    assert app.editor_vars['exercise'].get()=='Squat'
    assert app.editor_vars['repetitions'].get()==''
    assert app.editor_notes.get('1.0','end-1c')==''

    # Invalid input fails closed without starting a receiver.
    app.editor_vars['load_kg'].set('not-a-number')
    assert app._begin_capture(kind='trial') is False
    app.editor_vars['load_kg'].set('20')
    # Source CRC failure is NOT converted to a PASS by annotations.
    result['integrity']='FAIL'
    res.write_text(json.dumps(result))
    app.show_trial(prefix)
    assert app.integrity_text.get()=='FAIL / UNQUALIFIED SAVED FILE'
    assert read_metadata(prefix)['details']['exercise']=='Squat'

    # Missing terminal result isn't a PASS on ordinary process exit.
    res.unlink()
    app.process=FinishedProcess();app.process_started=time.monotonic()
    app.tick()
    assert app.integrity_text.get()=='FAIL / NO TERMINAL RESULT'
    assert app.capture_banner_head.get()=='TRIAL NOT VERIFIED'

    # Annotation storage failure prevents receiver launch.
    app.connected=True;app.busy_ble=False;app.process=None
    app.edit_next_trial()
    assert app._begin_capture(kind='trial')
    saved=gui.write_metadata
    gui.write_metadata=lambda *_a,**_kw:(_ for _ in ()).throw(PermissionError('denied'))
    try:app._launch_capture()
    finally:gui.write_metadata=saved
    assert app.process is None
    assert app.integrity_text.get()=='NOT VERIFIED'
    assert 'metadata save failed' in app.record_text.get().lower()

    # Unlabelled capture requires owner choice; no accidental record.
    app.editor_vars['exercise'].set('')
    called=[]
    original=app._begin_capture
    app._begin_capture=lambda **kw:called.append(kw)
    ask=gui.messagebox.askyesno
    gui.messagebox.askyesno=lambda *_a,**_kw:False
    try:app.start()
    finally:
        gui.messagebox.askyesno=ask
        app._begin_capture=original
    assert not called

    # Layout within default desktop size and no unexpected modal dialogs.
    root.update_idletasks()
    assert root.winfo_reqwidth()<=1360,root.winfo_reqwidth()
    assert root.winfo_reqheight()<=825,root.winfo_reqheight()
    assert root.bind('<Command-o>') and root.bind('<Command-1>') and root.bind('<Command-2>')
    app.loop.call_soon_threadsafe(app.loop.stop)
    root.destroy()
print('PASS: native split panes, inline setup and saved edits, in-app trial browser, true CRC UI')
