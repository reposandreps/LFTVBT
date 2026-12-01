"""Offline Tk integration for selected/folder ZIP export without native save panel."""
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import time
import tkinter as tk
import zlib
import zipfile

import capture_gui_v4 as gui
from export_bundle_v1 import verify_bundle


def capture(root, name, session, *, integrity="PASS"):
    p=root/name
    raw=b"".join(struct.pack("<B6h", 0x8c, i, 0, 0, i+50, 0, 0) for i in range(12))
    p.with_suffix(".fifo.bin").write_bytes(raw)
    p.with_suffix(".anchors.jsonl").write_text(json.dumps({
        "start":0,"clock_start_us":100,"clock_end_us":110,
        "fifo_end_us":120,"tick24":123})+"\n")
    crc=zlib.crc32(raw)
    p.with_suffix(".state.json").write_text(json.dumps({
        "version":4,"session":session,"acked_offset":len(raw),"crc32":crc}))
    p.with_suffix(".result.json").write_text(json.dumps({
        "integrity":integrity,"session":session,
        "error":None if integrity=="PASS" else "known test failure",
        "finished_utc":"2026-11-18T20:00:00+00:00",
        "last_status":{"version":4,"mode":5,"session":session,
                       "produced":len(raw),"acknowledged":len(raw),
                       "crc32":crc,"dropped_bytes":0,"bus_errors":0}}))
    Path(str(p)+".trial.json").write_text(json.dumps({
        "schema_version":1,"capture_prefix":name,"capture_kind":"trial",
        "created_utc":"2026-11-18T20:00:00+00:00",
        "updated_utc":"2026-11-18T20:00:00+00:00",
        "details":{"exercise":"squat","notes":"synthetic only"}}))
    return p


def finished(app):
    for _ in range(100):
        app.tick()
        if not app.export_busy:
            return
        time.sleep(.02)
    raise AssertionError("export worker did not finish")


with tempfile.TemporaryDirectory(prefix="vbt-export-gui-test-") as directory:
    folder=Path(directory)
    root=tk.Tk()
    root.withdraw()
    app=gui.Gui(root)
    app.output_dir.set(directory)
    app._refresh_recent_trials()
    assert not app.b_export_selected.enabled
    assert not app.b_export_folder.enabled
    a=capture(folder,"v4-test-one",101)
    b=capture(folder,"v4-test-two",102)
    original={x:hashlib.sha256(x.read_bytes()).hexdigest()
              for x in folder.iterdir() if x.is_file()}
    app._refresh_recent_trials()
    assert len(app.recent_prefixes)==2
    assert app.b_export_folder.enabled
    assert app.recent_list.cget('selectmode')=='extended'
    app.recent_list.selection_set(0,1)
    app._on_recent_selection()
    assert app.b_export_selected.enabled

    # Never silently export an unsaved revision of the visible annotations.
    app.show_trial(a)
    app.editor_vars['exercise'].set('unsaved edit')
    app._start_export([a])
    assert not app.export_busy
    assert 'Unsaved annotations' in app.export_text.get()
    app.editor_vars['exercise'].set('squat')

    original_panel=gui.filedialog.asksaveasfilename
    gui.filedialog.asksaveasfilename=lambda **kw:(_ for _ in ()).throw(
        AssertionError("native macOS file dialog must not be opened"))
    try:
        app.b_export_selected._activate(None)
        assert app.export_busy
        assert not app.b_export_selected.enabled
        assert not app.b_export_folder.enabled
        finished(app)
        assert app.export_text.get().startswith("Saved 2 verified")
        archives=list((folder/"exports").glob("*.zip"))
        assert len(archives)==1
        bundle=verify_bundle(archives[0])
        assert len(bundle['trials'])==2
        assert all(t['integrity']=='PASS' for t in bundle['trials'])
        assert any("annotations" in [a['role'] for a in t['artifacts']] for t in bundle['trials'])

        app.process=object()
        app._start_export([a,b])
        assert not app.export_busy
        app.process=None

        agree=gui.messagebox.askyesno
        gui.messagebox.askyesno=lambda *args,**kwargs:True
        try:
            app.export_folder()
            finished(app)
            assert len(list((folder/"exports").glob("*.zip")))==2
            capture(folder,"v4-test-failure",103,integrity="FAIL")
            app._refresh_recent_trials()
            app.export_folder()
            finished(app)
            assert app.export_text.get().startswith("Export stopped")
            assert len(list((folder/"exports").glob("*.zip")))==2
        finally:
            gui.messagebox.askyesno=agree
    finally:
        gui.filedialog.asksaveasfilename=original_panel
        if app.loop.is_running():
            app.loop.call_soon_threadsafe(app.loop.stop)
        root.destroy()
    for f,hash_ in original.items():
        assert hashlib.sha256(f.read_bytes()).hexdigest()==hash_
print("GUI export selected/folder, corruption handling, no picker and source immutability PASS")

