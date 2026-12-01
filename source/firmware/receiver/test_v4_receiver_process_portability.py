"""Offline cross-platform GUI/receiver process and cooperative STOP contract.

No BLE hardware is involved. A frozen executable must dispatch to the
existing receiver rather than launching the GUI or an external .py script.
"""
import io
import os
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from pathlib import Path

import capture_fifo_v4 as receiver
import capture_gui_v4 as gui

STOP=receiver.watch_stdin_stop

# Actual OS-pipe STOP parser, including EOF and a bare incomplete line.
# Never use io.BytesIO: the production thread must not lock buffered Python stdin.
for payload,should_stop in ((b"X\n",True),(b"X\r\n",True),(b"ignored\nX\n",True),
                            (b"",False),(b"ignored\n",False),(b"x\n",False),
                            (b"X",False),(b"ignored\n" + b"t"*200 + b"\nX\n",True)):
    e=threading.Event()
    read_fd,write_fd=os.pipe()
    try:
        if payload: os.write(write_fd,payload)
        os.close(write_fd)
        write_fd=None
        STOP(e,read_fd)
        assert e.is_set()==should_stop,(payload,e.is_set())
    finally:
        os.close(read_fd)
        if write_fd is not None: os.close(write_fd)

with tempfile.TemporaryDirectory() as directory:
    # Real spawned Python child + real PIPE transport. Never touches BLE.
    probe="""import sys,threading
from capture_fifo_v4 import watch_stdin_stop
e=threading.Event()
threading.Thread(target=watch_stdin_stop,
  args=(e,sys.stdin.fileno()),daemon=True).start()
print('STOP' if e.wait(1.5) else 'NO_STOP',flush=True)
"""
    for payload,expected in (("X\n","STOP"),("unknown\n","NO_STOP"),("","NO_STOP")):
        child=subprocess.Popen([sys.executable,"-u","-c",probe],
                cwd=Path(__file__).resolve().parent,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,text=True)
        out,err=child.communicate(payload,timeout=5)
        assert child.returncode==0,err
        assert out.strip()==expected,(payload,out,err)

    # Regression for macOS crash 2026-11-23: a receiver can finalize while
    # its parent GUI keeps the STOP stdin pipe open. No buffered stdin lock
    # may be held by a daemon during Py_FinalizeEx.
    exit_probe="""import sys,threading,time
from capture_fifo_v4 import watch_stdin_stop
threading.Thread(target=watch_stdin_stop,
  args=(threading.Event(),sys.stdin.fileno()),daemon=True).start()
print('READY',flush=True)
time.sleep(0.1)
"""
    for _ in range(3):
        child=subprocess.Popen([sys.executable,"-u","-c",exit_probe],
                cwd=Path(__file__).resolve().parent,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,text=True)
        try:
            assert child.stdout.readline().strip()=='READY'
            assert child.wait(timeout=5)==0,child.stderr.read()
            assert not child.stderr.read(), 'Unexpected receiver shutdown stderr'
        finally:
            child.stdin.close()
            child.stdout.close()
            child.stderr.close()

    # This is the entrypoint invoked by a frozen executable's child mode.
    child=subprocess.run([sys.executable,str(Path(gui.__file__).resolve()),
                          "--capture-receiver","--help"],
                         text=True,capture_output=True,timeout=10)
    assert child.returncode==0,child.stderr
    assert "--stdin-stop" in child.stdout and "--prefix" in child.stdout
    assert "--open" not in child.stdout

    # A source checkout still runs the original standalone receiver module.
    source=gui.receiver_launch_command()
    assert source==[sys.executable,'-u',str(gui.HERE/'capture_fifo_v4.py')]
    # Simulate PyInstaller's sys.frozen without building a real package.
    had_frozen=hasattr(sys,'frozen')
    frozen_before=getattr(sys,'frozen',None)
    sys.frozen=True
    try:
        assert gui.receiver_launch_command()==[sys.executable,'--capture-receiver']
    finally:
        if had_frozen:sys.frozen=frozen_before
        else:del sys.frozen

    class FakeProcess:
        def __init__(self):
            self.stdin=io.StringIO()
        def poll(self):return None

    root=tk.Tk()
    root.withdraw()
    try:
        app=gui.Gui(root)
        app.has_started=True
        app.process=FakeProcess()
        app.stop()
        assert app.stop_requested
        assert app.process.stdin.getvalue()=="X\n"
        assert "saving and checking raw data" in app.record_text.get()
        # Duplicate Stop must not send duplicate X.
        app.stop()
        assert app.process.stdin.getvalue()=="X\n"
        # A closed pipe is a visible failure, not falsely acknowledged STOP.
        app.stop_requested=False
        app.process.stdin.close()
        app.stop()
        assert not app.stop_requested
        assert "not delivered" in app.health_text.get()
        if app.loop.is_running():
            app.loop.call_soon_threadsafe(app.loop.stop)
    finally:
        root.destroy()
print("Portable stdin STOP, EOF behavior, frozen dispatch and GUI IPC PASS")
