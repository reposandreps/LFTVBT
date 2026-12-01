"""Headless Tk checks for guided calibration timing and operator controls."""
import time
import tkinter as tk
from pathlib import Path
from tempfile import TemporaryDirectory
import capture_gui_v4 as ui


def make_gui(mode, folder):
    root=tk.Tk()
    root.withdraw()
    app=ui.Gui(root)
    app.output_dir.set(folder)
    app.connected=True
    app.busy_ble=False
    app.calibration_mode.set(next(label for label,code in ui.TEST_MODES.items() if code==mode))
    app.refresh_buttons()
    return root,app


with TemporaryDirectory() as d:
    root,app=make_gui('basic',d)
    assert app.b_calibrate.enabled
    assert app.calibration_mode.get()=='Basic Cal'
    assert '1 stationary pose' in app.test_description.get()
    calls=[]
    app._async=lambda coro,label: (calls.append(label),coro.close())
    app.calibrate()
    root.update_idletasks()
    assert app.calibration_plan==('back',)
    assert app.calibration_phase=='reposition' and calls==[]
    assert app.calibration_guide.step_text.get()=='Position 1 of 1'
    assert app.calibration_guide.instruction_text.get().startswith('SCREEN UP')
    assert len(app.calibration_guide.canvas.find_all())>3
    assert not app.b_calibrate.enabled and app.cal_mode_menu.cget('state')=='disabled'
    # Moving the physical device must never start an acquisition. Nor does
    # the two-second settling window. Only the elapsed deadlines release it.
    app.calibration_deadline=time.monotonic()-1
    app._pose_clock()
    assert app.calibration_phase=='settle' and calls==[]
    app.calibration_deadline=time.monotonic()-1
    app._pose_clock()
    assert app.calibration_phase=='starting' and calls==['start_disconnect']
    assert app.pending_start and app.capture_seconds==5
    app._on_log('VBT_EVENT STARTED 1')
    assert app.calibration_phase=='recording'
    app._on_log('VBT_EVENT STOPPING')
    assert app.calibration_phase=='verifying'
    app.pending_start=False
    app._clear_calibration_plan()
    assert app.calibration_guide is None
    app.loop.call_soon_threadsafe(app.loop.stop)
    root.destroy()
print('PASS: visual basic calibration / no recording before 5+2s / five-second session')

# Mode changes update the button; each pose has a distinct visual instruction.
for mode,count in [('standard',3),('extended',6)]:
    with TemporaryDirectory() as d:
        root,app=make_gui(mode,d)
        assert mode.title()+' Cal' == app.calibration_mode.get()
        app.calibrate()
        assert len(app.calibration_plan)==count
        assert app.calibration_guide.winfo_exists()
        for expected_pose in ui.POSES[mode]:
            app.calibration_guide.draw_orientation(expected_pose)
            target=ui.POSE_CONTACTS[expected_pose]
            tag='contact_'+target
            assert app.calibration_guide.canvas.find_withtag(tag), (expected_pose,tag)
            if expected_pose!='opposite_back':
                assert app.calibration_guide.canvas.find_withtag('front_button')
            assert app.calibration_guide.canvas.find_withtag('usb_end')
        # Pausing a countdown must not silently advance to capture.
        app._pause_calibration()
        assert app.calibration_phase=='paused'
        app.calibration_deadline=time.monotonic()-1
        app._pose_clock()
        assert app.calibration_phase=='paused'
        app._pause_calibration()
        assert app.calibration_phase=='reposition'
        # A passed CRC/stationary pose advances to the next visual prompt
        # without BLE record commands during physical reorientation.
        original=(ui.analyze_stationary,ui.save_calibration,ui.build_profile,ui.save_profile)
        vector_by_pose_index=((0,0,1),(0,-1,0),(1,0,0),
                              (0,0,-1),(0,1,0),(-1,0,0))
        ui.analyze_stationary=lambda path: {
            'stationary_qc':'PASS','gyro_noise_rms_dps_nominal':0.2,
            'initial_gravity_direction_sensor_xyz':
                vector_by_pose_index[int(Path(path).name.split('-')[-1])],
            'qc_warnings':[]}
        ui.save_calibration=lambda *_: None
        ui.build_profile=lambda *_: {'stationary_qc':'PASS','qc_warnings':[]}
        ui.save_profile=lambda *_: None
        try:
            app.capture_kind='calibration'
            for i in range(count):
                app.prefix=Path(d)/f'pose-{i}'
                app._finalize_calibration({'integrity':'PASS'})
                if i<count-1:
                    assert app.calibration_index==i+1
                    assert app.calibration_phase=='reposition'
                    assert app.calibration_guide.step_text.get()==f'Position {i+2} of {count}'
                    assert app.calibration_guide.instruction_text.get()==ui.POSE_MOVES[ui.POSES[mode][i+1]]
                else:
                    assert app.calibration_plan==() and app.calibration_guide is None
        finally:
            ui.analyze_stationary,ui.save_calibration,ui.build_profile,ui.save_profile=original
        app.loop.call_soon_threadsafe(app.loop.stop)
        root.destroy()
print('PASS: dynamic 3/6-pose labels, pause/resume, auto-next only after QC PASS')

# Unexpected BLE errors must stop automatic recording and offer a retry.
with TemporaryDirectory() as d:
    root,app=make_gui('standard',d)
    app.calibrate()
    app.calibration_phase='waiting_connection'
    app._handle_event(('ble_error','connect','device missing'))
    assert app.calibration_phase=='retry'
    app._pause_calibration()
    assert app.calibration_phase=='reposition'
    app._cancel_calibration()
    assert app.calibration_plan==() and app.calibration_guide is None
    app.loop.call_soon_threadsafe(app.loop.stop)
    root.destroy()
print('PASS: failed BLE preflight requires explicit retry / cancellation preserves captures')

with TemporaryDirectory() as d:
    root,app=make_gui('standard',d)
    app.calibrate()
    app.capture_kind='calibration'
    app.prefix=Path(d)/'failed-stationarity'
    original=(ui.analyze_stationary,ui.save_calibration)
    ui.analyze_stationary=lambda _: {'stationary_qc':'REVIEW','gyro_noise_rms_dps_nominal':4.4,
                                       'qc_warnings':['device moved']}
    ui.save_calibration=lambda *_: None
    try:
        app._finalize_calibration({'integrity':'PASS'})
        assert app.calibration_index==0
        assert app.calibration_phase=='retry'
        assert app.calibration_captures=={}
    finally:
        ui.analyze_stationary,ui.save_calibration=original
    app._cancel_calibration()
    app.loop.call_soon_threadsafe(app.loop.stop)
    root.destroy()
print('PASS: stationary REVIEW does not auto-advance or silently retry')

# If BLE preflight runs longer than the countdown, capture waits for the
# qualified connection. A later preflight result triggers exactly one start.
with TemporaryDirectory() as d:
    root,app=make_gui('standard',d)
    app.calibrate()
    app.calibration_phase='waiting_connection'
    app.connected=False
    reconnect=[]
    app.connect=lambda:reconnect.append('connect')
    app._start_prepared_pose()
    assert reconnect==['connect']
    starts=[]
    app._begin_capture=lambda *,kind:starts.append(kind) or True
    app._handle_event(('ble_ok','connect',{'id':'dummy','name':'OpenVBT',
                      'status':{'version':4,'odr_hz':800,'mode':0},'battery':95}))
    assert starts==['calibration'] and app.calibration_phase=='starting'
    app._start_prepared_pose()
    assert starts==['calibration'], 'No duplicate start after successful preflight'
    app._cancel_calibration()
    app.loop.call_soon_threadsafe(app.loop.stop)
    root.destroy()
print('PASS: delayed BLE preflight starts one capture only after connection')

# The actual owner run repeated the same short edge: stillness/CRC PASS
# must NOT advance to a valid six-pose profile with identical opposite.
with TemporaryDirectory() as d:
    root,app=make_gui('extended',d)
    app.calibrate()
    app.capture_kind='calibration'
    basis={
        'back': (0,0,1), 'long_edge':(0,-1,0), 'short_edge':(1,0,0),
        'opposite_back':(0,0,-1), 'opposite_long_edge':(0,1,0),
        'opposite_short_edge':(1,0,0),  # deliberate same-side repeat
    }
    original=(ui.analyze_stationary,ui.save_calibration,ui.build_profile,ui.save_profile)
    ui.analyze_stationary=lambda path: {
        'stationary_qc':'PASS','gyro_noise_rms_dps_nominal':0.25,
        'initial_gravity_direction_sensor_xyz':basis[Path(path).name],
        'qc_warnings':[]}
    ui.save_calibration=lambda *_:None
    ui.build_profile=lambda *_: (_ for _ in ()).throw(AssertionError('Invalid fit attempted'))
    ui.save_profile=lambda *_:None
    try:
        for i,pose in enumerate(ui.POSES['extended']):
            app.prefix=Path(d)/pose
            app._finalize_calibration({'integrity':'PASS'})
            if i<5:
                assert app.calibration_index==i+1
            else:
                assert app.calibration_index==5
                assert app.calibration_phase=='retry'
                assert 'opposite' in app.calibration_text.get().lower()
                assert '0.0°' in app.calibration_text.get()
                assert 'opposite_short_edge' not in app.calibration_captures
                assert app.calibration_guide.canvas.find_withtag('contact_usb')
                app._update_pose_status()  # clock must not hide the reason
                assert 'WRONG SIDE: 0.0°' in app.calibration_guide.phase_text.get()
        # Correcting only that position resumes and completes the profile.
        basis['opposite_short_edge']=(-1,0,0)
        app.calibration_phase='reposition'
        app._pause_calibration()
        assert app.calibration_phase=='paused'
        ui.build_profile=lambda *_:{'stationary_qc':'PASS','qc_warnings':[]}
        app.prefix=Path(d)/'opposite_short_edge'
        app._finalize_calibration({'integrity':'PASS'})
        assert app.calibration_plan==() and app.calibration_guide is None
    finally:
        ui.analyze_stationary,ui.save_calibration,ui.build_profile,ui.save_profile=original
    app.loop.call_soon_threadsafe(app.loop.stop)
    root.destroy()
print('PASS: repeated short edge detected immediately; retry just last pose')
