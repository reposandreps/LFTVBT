"""Tk smoke tests for named guide choices and opt-in receiver test flags."""
import subprocess
import tempfile
import tkinter as tk
from pathlib import Path
import capture_gui_v4 as gui

class DummyProcess:
    stdout=[]
    def poll(self):return None

with tempfile.TemporaryDirectory() as d:
    root=tk.Tk();root.withdraw()
    app=gui.Gui(root)
    app.connected=True;app.busy_ble=False;app.device_id='test-device'
    app.output_dir.set(d)
    app._async=lambda coro,label:coro.close()
    assert list(gui.TEST_MODES)==[
        'Basic Cal','Standard Cal','Extended Cal',
        'Desk Test','Wall Test','BLE Replay Test']
    assert app.b_calibrate.cget('text')=='Start selected calibration'
    for label,mode in gui.TEST_MODES.items():
        app.calibration_mode.set(label)
        assert app.calibration_mode.get()==label
        assert app.test_description.get()==gui.TEST_DESCRIPTIONS[mode]
        if mode in gui.POSES:
            continue
        app.select_test()
        assert app.test_guide is not None and app.test_guide.mode==mode
        assert not app.b_calibrate.enabled
        assert not app.b_start.enabled, 'Generic capture cannot race a guided test'
        assert app.cal_mode_menu.cget('state')=='disabled'
        guide=app.test_guide
        if mode in gui.MOTION_CUES:
            assert guide.motion_canvas is not None
            canvas=guide.motion_canvas
            for tag in ('device_body','front_screen','front_button','usb_end',
                        'side_power_button','movement_arrows','top_view'):
                assert canvas.find_withtag(tag),(mode,tag)
            assert bool(canvas.find_withtag('desk_surface'))==(mode=='desk')
            assert bool(canvas.find_withtag('wall_contact'))==(mode=='wall')
            bounds=canvas.bbox('all')
            assert bounds and bounds[0]>=0 and bounds[1]>=0 and bounds[2]<=445 and bounds[3]<=166,(mode,bounds)
        else:
            assert guide.motion_canvas is None
        guide._start()
        assert guide.running and app.pending_start
        assert app.capture_kind==mode
        assert app.capture_seconds==gui.TEST_SECONDS[mode]
        # CLI runs unchanged for desk/wall and with exactly one opt-in host
        # disconnect for BLE recovery; never power-cycle source or delete file.
        real=subprocess.Popen
        commands=[]
        subprocess.Popen=lambda cmd,**kw:(commands.append(cmd),DummyProcess())[1]
        try:app._launch_capture()
        finally:subprocess.Popen=real
        assert len(commands)==1
        assert '--stdin-stop' in commands[0]
        assert '--calibration' not in commands[0]
        assert commands[0][commands[0].index('--seconds')+1]==str(gui.TEST_SECONDS[mode])
        assert Path(app.prefix).parent==Path(d)
        if mode=='ble_replay':
            assert '--test-disconnect-at' in commands[0]
            assert commands[0][commands[0].index('--test-disconnect-at')+1]=='12'
            assert app.prefix.name.startswith('v4-ble-replay')
        else:
            assert '--test-disconnect-at' not in commands[0]
            assert app.prefix.name.startswith('v4-'+mode+'-test')
        app._on_log('VBT_EVENT STARTED 12345')
        assert guide.started_at is not None
        assert app.has_started
        if mode in gui.MOTION_CUES:
            cues=gui.MOTION_CUES[mode]
            # Both tests begin already positioned: no rushed desk→wall transition.
            assert [t for t,_ in cues]==[0,3,15]
            expected=(gui.DESK_ORIENTATION if mode=='desk' else gui.WALL_ORIENTATION)
            for seconds in (0,2,3,14,15,19):
                guide.started_at=__import__('time').monotonic()-seconds
                guide.update_progress()
                assert guide.orientation.get()==expected,(mode,seconds)
                assert guide.cue.get()==next(text for t,text in reversed(cues) if seconds>=t)
            assert 'SCREEN UP' in guide.orientation.get()
            assert ('back resting on desk' if mode=='desk' else
                    'long edge without side power button against wall') in guide.orientation.get()
        else:
            assert 'ANY STABLE ORIENTATION' in guide.orientation.get()
        if mode=='ble_replay':
            app._on_log('VBT_EVENT TEST_DISCONNECT')
            app._on_log('VBT_EVENT LINK_LOST')
            app._on_log('VBT_EVENT RESUMED 12345')
            assert 'reconnected' in guide.heading.get().lower()
            result={'integrity':'PASS','test_disconnect_injected':True,
                    'reconnections':1,'last_status':{'mode':5,'produced':100,
                                                    'acknowledged':100,'dropped_bytes':0}}
            app._finalize_guided_test(result)
            assert 'BLE replay PASS' in guide.heading.get()
            guide.done=False
            app.test_disconnect_seen=False
            app._finalize_guided_test(result)
            assert 'NOT QUALIFIED' in guide.heading.get(), 'No event means no proven intervention'
        else:
            assert guide.cue.get().startswith('STILL')
            app._finalize_guided_test({'integrity':'PASS'})
            assert 'integrity PASS' in guide.heading.get()
        assert guide.done
        app.process=None
        app.pending_start=False
        guide._close()
        assert app.test_guide is None
        app.connected=True;app.busy_ble=False
        app.refresh_buttons()
        assert app.b_calibrate.enabled
    app.loop.call_soon_threadsafe(app.loop.stop)
    root.destroy()
print('PASS: six named modes, independent desk/wall captures, strict BLE replay verdict')

with tempfile.TemporaryDirectory() as d:
    root=tk.Tk();root.withdraw();app=gui.Gui(root)
    app.connected=True;app.busy_ble=False;app.output_dir.set(d)
    app._async=lambda coro,label:coro.close()
    app.calibration_mode.set('BLE Replay Test')
    app.select_test();g=app.test_guide;g._start()
    app._handle_event(('ble_error','start_disconnect','BLE not available'))
    assert g.done and 'did not start' in g.heading.get()
    g._close()
    app.loop.call_soon_threadsafe(app.loop.stop)
    root.destroy()
print('PASS: preflight failed start cannot trap test guide in active state')

with tempfile.TemporaryDirectory() as d:
    root=tk.Tk();root.withdraw();app=gui.Gui(root)
    root.update_idletasks()
    assert root.winfo_reqheight()<=805,(root.winfo_reqheight(),'height exceeds baseline GUI')
    app.calibration_mode.set('Wall Test')
    app.connected=True;app.busy_ble=False
    app.select_test()
    app.test_guide.cue.set('WALL — slide vertically, screen stays UP')
    root.update_idletasks()
    assert app.test_guide.winfo_reqheight()<=575,app.test_guide.winfo_reqheight()
    app.test_guide._close()
    app.loop.call_soon_threadsafe(app.loop.stop)
    root.destroy()
print('PASS: GUI and movement guide fit existing Mac geometry')
