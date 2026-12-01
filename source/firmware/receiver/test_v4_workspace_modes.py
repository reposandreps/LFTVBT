"""Native Tk user-workflow regression, no physical BLE or private capture access."""
import tempfile
import tkinter as tk
import capture_gui_v4 as gui

with tempfile.TemporaryDirectory() as temp:
    root=tk.Tk();root.withdraw()
    app=gui.Gui(root)
    app.output_dir.set(temp)
    assert app.workspace_mode=='normal'
    assert app.left_visible and not app.right_visible
    assert app.capture_card.winfo_manager()=='pack'
    assert app.b_start.cget('text')=='Start recording'
    assert app.b_stop.cget('text')=='Stop recording'
    assert app.duration_mode.get()=='manual'
    assert app.duration_spin.cget('state')=='disabled'
    assert not app.duration_fields.winfo_manager()
    assert app.duration_buttons['manual'].accent and not app.duration_buttons['timed'].accent
    assert app.nav_buttons['normal'].accent

    assert app.show_workspace('recordings')
    assert app.left_visible and app.right_visible
    assert app.right_sections['recordings'].winfo_manager()=='pack'
    assert app.right_sections['calibration'].winfo_manager()==''
    assert app.capture_card.winfo_manager()==''
    assert 'Click a recording' in ''.join(str(x.cget('text')) for x in app.right_sections['recordings'].winfo_children()
                         if isinstance(x,tk.Label))
    assert app.recent_list.cget('font')=='Menlo 11'
    assert not app.b_start.enabled
    assert app.show_workspace('calibration')
    assert not app.left_visible and app.right_visible
    assert app.right_sections['calibration'].winfo_manager()=='pack'
    assert app.right_sections['recordings'].winfo_manager()==''
    assert app.show_workspace('diagnostics')
    assert app.right_sections['diagnostics'].winfo_manager()=='pack'
    assert app.diagnostic_mode.get()=='Desk Test'
    assert app.right_sections['technical'].winfo_manager()=='pack'
    assert app.technical_body.winfo_manager()==''
    app.toggle_technical()
    assert app.technical_body.winfo_manager()=='pack'
    assert app.show_workspace('normal')
    assert app.capture_card.winfo_manager()=='pack'
    assert not app.right_visible

    app.duration_mode.set('timed')
    app._update_duration_entry()
    assert app.duration_spin.cget('state')=='normal'
    assert app.duration_fields.winfo_manager()=='pack'
    assert app.duration_buttons['timed'].accent and not app.duration_buttons['manual'].accent
    app.seconds.set('27')
    app.connected=True;app.busy_ble=False
    app._async=lambda coro,label:coro.close()
    assert app._begin_capture(kind='trial') and app.capture_seconds==27.
    app.pending_start=False
    app.seconds.set('180')
    assert app._begin_capture(kind='trial') and app.capture_seconds==180.
    app.pending_start=False
    app.duration_mode.set('manual')
    app._update_duration_entry()
    assert app._begin_capture(kind='trial') and app.capture_seconds is None
    # Manual capture is open ended; timed mode remains finite.
    assert not app.show_workspace('recordings'), 'Cannot navigate while a session is pending'
    app.pending_start=False

    root.update_idletasks()
    assert root.winfo_reqheight()<=805,root.winfo_reqheight()
    assert root.winfo_reqwidth()<=1360,root.winfo_reqwidth()
    app.loop.call_soon_threadsafe(app.loop.stop)
    root.destroy()
print('PASS: recording-first workspaces, tab visibility, 11pt browser, timed/manual gate, open-ended selection')
