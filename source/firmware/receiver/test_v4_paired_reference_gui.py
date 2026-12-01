"""Offline coordinated lifecycle; no BLE, no live capture directories."""
import io
import json
import subprocess
import tempfile
import time
import tkinter as tk
from pathlib import Path
from unittest.mock import patch
import zlib

import capture_gui_v4 as gui
from reference_devices import read_link
from repone_reference import source_files
from repone_packets import decode_summary
from trial_metadata_v4 import read_metadata
import struct

class Process:
    def __init__(self, command):
        self.command = command
        self.stdin = io.StringIO()
        self.stdout = io.StringIO()
        self.code = None
    def poll(self): return self.code
    def wait(self, timeout=None): return self.code


def primary_result(prefix):
    data=(b'\x8c'+b'\0'*12)*75
    crc=zlib.crc32(data)
    prefix.with_suffix('.fifo.bin').write_bytes(data)
    prefix.with_suffix('.anchors.jsonl').write_text('')
    prefix.with_suffix('.state.json').write_text(json.dumps({'version':4,'session':1,'acked_offset':len(data),'crc32':crc}))
    prefix.with_suffix('.result.json').write_text(json.dumps({'integrity':'PASS','session':1,
        'last_status':{'mode':5,'session':1,'produced':len(data),'acknowledged':len(data),'crc32':crc},'error':None}))


def reference_result(prefix):
    packet=struct.pack('<11H',7,4,500,200,800,125,400,290,65535,65535,200)
    summary=decode_summary(packet)
    summary['host_time_monotonic_ns']=time.monotonic_ns()
    raw, report=source_files(prefix)
    raw.write_text(json.dumps({'event':'notification','hex':packet.hex()})+'\n')
    report.write_text(json.dumps({'capture_mode':'summary','integrity':'SUMMARIES_CAPTURED',
        'raw_file':raw.name,'error':None,'analysis':{'reps':[{'summary':summary}]}}))
    return summary


def setup(root, directory):
    app=gui.Gui(root)
    app.output_dir.set(directory)
    app.connected=True
    app.device_id='m5'
    app.editor_vars['exercise'].set('Squat')
    app.editor_vars['repetitions'].set('2')
    calls=[]
    def fake_async(coro,label):
        calls.append(label); coro.close()
    app._async=app._reference_async=fake_async
    app._read_reference_log=lambda _proc:None
    app._read_receiver_log=lambda _proc:None
    app.reference_selection.set('RepOne Tether');app._reference_selected()
    assert not app.b_start.enabled
    assert not app._begin_capture(kind='trial')
    app._handle_event(('reference_ok','connect',{'id':'ref','name':'RepOne'}))
    assert app.b_start.enabled and app.reference_connected
    assert app.reference_summary_frame.winfo_manager()=='pack'
    assert str(app.reference_menu.cget('state'))=='disabled'
    return app,calls


def begin(app,calls,procs):
    assert app._begin_capture(kind='trial')
    assert calls[-1]=='start_disconnect'
    app._handle_event(('ble_ok','start_disconnect',True))
    assert app.pending_start and calls[-1]=='paired_disconnect'
    assert app.process is None
    app._handle_event(('reference_ok','paired_disconnect',True))
    assert len(procs)==1 and app.reference_process is procs[0]
    assert '--repone-receiver' in procs[0].command or any(x.endswith('repone_reference.py') for x in procs[0].command)
    assert procs[0].command[procs[0].command.index('--mode')+1]=='summary'
    prefix=app.prefix
    assert read_metadata(prefix)['details']['reference_device']=='RepOne Tether'
    assert read_link(prefix)['reference_type']=='repone'
    return prefix


with tempfile.TemporaryDirectory() as directory:
    root=tk.Tk();root.withdraw();app,calls=setup(root,directory);procs=[]
    with patch.object(subprocess,'Popen',side_effect=lambda cmd,**kw:(procs.append(Process(cmd)),procs[-1])[1]):
        prefix=begin(app,calls,procs)
        app._reference_log_event('REFERENCE_EVENT READY')
        assert len(procs)==2 and app.process is procs[1]
        assert all(p.command[p.command.index('--prefix')+1]==str(prefix) for p in procs)
        assert not app.b_start.enabled and not app.b_stop.enabled
        assert 'reference_ready' in read_link(prefix)['events']
        app._on_log('VBT_EVENT STARTED 1')
        assert app.b_stop.enabled and 'primary_started' in read_link(prefix)['events']
        summary=reference_result(prefix)
        app._reference_log_event('REFERENCE_EVENT SUMMARY '+json.dumps({**summary,'expected_bulk':290}))
        assert '0.500' in app.reference_summary_text.get('1.0','end')
        app.stop()
        assert procs[1].stdin.getvalue()=='X\n' and not app.b_stop.enabled
        assert procs[0].stdin.getvalue()==''
        app._on_log('VBT_EVENT STOPPING')
        assert app.reference_stop_deadline is not None
        app.reference_stop_deadline=time.monotonic()-1
        app.tick()
        assert procs[0].stdin.getvalue()=='X\n'
        primary_result(prefix);procs[1].code=0;app.tick()
        assert app.process is None and app.reference_process is not None
        assert app.integrity_text.get().startswith('PASS')
        assert 'FINISHING REFERENCE' in app.capture_banner_head.get()
        assert not app.show_workspace('recordings')
        procs[0].code=0;app._handle_event(('reference_eof',procs[0]))
        link=read_link(prefix)
        assert link['primary_integrity']=='PASS' and link['reference_integrity']=='SUMMARIES_CAPTURED'
        assert app.capture_banner_head.get()=='TRIAL SAVED'
        assert 'REVIEW: labelled 2 reps' in app.reference_display_state.get()
        assert not app.reference_paired
        assert app.show_workspace('recordings');app.show_trial(prefix)
        assert app.reference_summary_frame.winfo_manager()=='pack'
        assert '0.500' in app.reference_summary_text.get('1.0','end')
        assert '200' in app.reference_summary_text.get('1.0','end')
        app.show_workspace('normal')
        app.reference_selection.set('None');app._reference_selected()
        assert not app.reference_summary_frame.winfo_manager()
    root.update_idletasks()
    assert root.winfo_reqwidth()<=1360 and root.winfo_reqheight()<=825
    app.loop.call_soon_threadsafe(app.loop.stop);root.destroy()

# Failure before READY must not start primary at all.
with tempfile.TemporaryDirectory() as directory:
    root=tk.Tk();root.withdraw();app,calls=setup(root,directory);procs=[]
    with patch.object(subprocess,'Popen',side_effect=lambda cmd,**kw:(procs.append(Process(cmd)),procs[-1])[1]):
        prefix=begin(app,calls,procs)
        procs[0].code=1;app._handle_event(('reference_eof',procs[0]))
        assert len(procs)==1 and app.process is None and not app.pending_start
        assert app.capture_banner_head.get()=='RECORDING NOT STARTED'
        assert 'start_aborted' in read_link(prefix)['events']
    app.loop.call_soon_threadsafe(app.loop.stop);root.destroy()

# Loss after READY cannot invalidate or stop an otherwise valid primary capture.
with tempfile.TemporaryDirectory() as directory:
    root=tk.Tk();root.withdraw();app,calls=setup(root,directory);procs=[]
    with patch.object(subprocess,'Popen',side_effect=lambda cmd,**kw:(procs.append(Process(cmd)),procs[-1])[1]):
        prefix=begin(app,calls,procs);app._reference_log_event('REFERENCE_EVENT READY');app._on_log('VBT_EVENT STARTED 1')
        procs[0].code=1;app._handle_event(('reference_eof',procs[0]))
        assert app.process is procs[1] and app.b_stop.enabled and procs[1].stdin.getvalue()==''
        assert read_link(prefix)['reference_integrity']=='NO_REPORT'
        app.stop();primary_result(prefix);procs[1].code=0;app.tick()
        assert app.integrity_text.get().startswith('PASS')
        assert read_link(prefix)['primary_integrity']=='PASS'
        assert app.capture_banner_head.get()=='TRIAL SAVED' and 'NO REPORT' in app.capture_banner_detail.get()
    app.loop.call_soon_threadsafe(app.loop.stop);root.destroy()
print('Paired GUI: shared prefix/readiness/STOP grace/reopen/mismatch, no-reference and failure isolation PASS')
