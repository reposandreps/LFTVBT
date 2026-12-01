#!/usr/bin/env python3
"""Local Mac operator UI for the existing lossless protocol-v4 BLE receiver.

Tkinter stays in its main thread. BLE discovery/preflight runs on a separate
asyncio loop, while the *unchanged acquisition/ACK pipeline* runs in its own
CLI subprocess; plots only read its local output file. No GUI callback touches
an acquisition socket or changes raw files.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
import uuid
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

from bleak import BleakClient, BleakScanner
from capture_fifo_v4 import lookup
from fifo_v4_preview import preview, read_result, check_saved_integrity
from v4_recovery import STATUS, unpack_status
from v4_stationary_calibration import analyze_stationary, save_calibration
from v4_multipose_calibration import POSES, POSE_LABELS, build_profile, save_profile
from trial_metadata_v4 import (blank_details, normalize_details, read_metadata,
                               write_metadata, metadata_path, summary as trial_summary)
from export_bundle_v1 import pack_bundle
from repone_packets import format_report
from repone_reference import source_files
from reference_devices import REFERENCES, REPONE, observation, link_path, save_link, read_link

HERE = Path(__file__).resolve().parent
DEFAULT_OUTPUT = Path.home() / 'Documents' / 'VBT-device-captures'
BATTERY_LEVEL_UUID = '00002a19-0000-1000-8000-00805f9b34fb'
# Brand tokens follow reposandreps/LFTVBT's interactive device UI :root.
# Supporting surfaces retain contrast on desktop; measurement traces stay distinct.
BG = '#001c35'
PANEL = '#082b49'
HEADER = '#062640'
EDGE = '#285776'
TEXT = '#f0f8ff'
MUTED = '#9dbbcf'
CYAN = '#00b9f4'
YELLOW = '#ffdf5a'
INPUT_BG = '#123954'
INPUT_SELECT = '#19658b'
BUTTON_SECONDARY = '#145075'
BUTTON_DISABLED = '#1a3449'
BUTTON_DISABLED_TEXT = '#a0aec0'
AXIS_COLORS = ('#e98f83', '#7caef5', '#edc979')
# The operator sees the transition instruction as well as the final resting pose.
POSE_MOVES = {
    'back': 'SCREEN UP — blue front button visible',
    'long_edge': 'LEFT LONG EDGE DOWN — screen-facing view',
    'short_edge': 'TOP SHORT END DOWN — away from USB-C',
    'opposite_back': 'SCREEN DOWN — blue front button faces desk',
    'opposite_long_edge': 'RIGHT LONG EDGE DOWN — opposite step 2',
    'opposite_short_edge': 'USB-C SHORT END DOWN — opposite step 3',
}
# Physical references: M5StickS3 front screen above a blue front button;
# USB-C and Grove at the button end. Keep the screen/USB convention fixed.
POSE_CONTACTS = {
    'back': 'back', 'long_edge': 'left', 'short_edge': 'top',
    'opposite_back': 'front', 'opposite_long_edge': 'right',
    'opposite_short_edge': 'usb',
}
# Display labels are distinct from protocol/calibration mode identifiers.
TEST_MODES = {
    'Basic Cal': 'basic',
    'Standard Cal': 'standard',
    'Extended Cal': 'extended',
    'Desk Test': 'desk',
    'Wall Test': 'wall',
    'BLE Replay Test': 'ble_replay',
}
TEST_DESCRIPTIONS = {
    'basic': '1 stationary pose · 5s capture (5s to place + 2s to settle)',
    'standard': '3 stationary poses · 5s each · guided orientation',
    'extended': '6 stationary poses · opposite-face alignment and fit',
    'desk': '20s desk movement · screen up · start/end stillness',
    'wall': '20s vertical wall movement · screen up · long edge on wall',
    'ble_replay': '60s test · receiver disconnects host BLE once at 12s · PSRAM replay',
}
TEST_SECONDS = {'desk': 20.0, 'wall': 20.0, 'ble_replay': 60.0}
# The host STARTED event is the zero point, not the UI button press.
# Both independent motion trials have 3 s still, 12 s movement, 5 s still.
MOTION_CUES = {
    'desk': (
        (0, 'STILL — rest back on desk, screen UP'),
        (3, 'DESK — slide horizontally back and forth'),
        (15, 'STILL — stop on desk, keep screen UP'),
    ),
    'wall': (
        (0, 'STILL — long edge at wall, screen UP'),
        (3, 'WALL — slide vertically, screen stays UP'),
        (15, 'STILL — stop, keep long edge against wall'),
    ),
}
# Barbell-representative reference: the screen stays upward in both movement
# planes. For wall motion one long case edge touches the wall, not the back.
# Prefer the edge without the side power button, so it cannot be pressed.
DESK_ORIENTATION = 'SCREEN UP · back resting on desk · blue button visible'
WALL_ORIENTATION = ('SCREEN UP · back facing DOWN · long edge without side '
                    'power button against wall (NOT device back)')



class ActionButton(tk.Label):
    """Mac Tk Aqua ignores Button color styling; a focusable label doesn't.

    State is explicit and used for mouse and keyboard invocation. No disabled
    control is clickable even though its text remains legible.
    """
    def __init__(self, parent, text, action, accent=False):
        super().__init__(parent, text=text, font=('Helvetica', 11, 'bold'),
                         padx=13, pady=9, takefocus=1, relief='flat', bd=1)
        self.action = action
        self.accent = accent
        self.enabled = True
        self.hover = False
        self._repaint()
        self.bind('<ButtonRelease-1>', self._activate)
        self.bind('<Return>', self._activate)
        self.bind('<space>', self._activate)
        self.bind('<Enter>', self._enter)
        self.bind('<Leave>', self._leave)
        self.bind('<FocusIn>', lambda _: self._repaint())
        self.bind('<FocusOut>', lambda _: self._repaint())

    def _repaint(self):
        if not self.enabled:
            bg, fg = BUTTON_DISABLED, BUTTON_DISABLED_TEXT
        elif self.accent:
            bg, fg = ('#55d3ff' if self.hover else CYAN), BG
        else:
            bg, fg = ('#22698e' if self.hover else BUTTON_SECONDARY), TEXT
        super().configure(bg=bg, fg=fg,
                          highlightthickness=2 if self.focus_get() is self else 0,
                          highlightcolor=CYAN, highlightbackground=CYAN,
                          cursor='hand2' if self.enabled else 'arrow')

    def configure(self, cnf=None, **kw):
        if 'state' in kw:
            self.enabled = kw.pop('state') == 'normal'
            self._repaint()
        return super().configure(cnf, **kw)
    config = configure

    def _activate(self, _):
        if self.enabled:
            self.action()

    def _enter(self, _):
        self.hover = True
        self._repaint()

    def _leave(self, _):
        self.hover = False
        self._repaint()


class CalibrationGuide(tk.Toplevel):
    """Small visual operator cue; no BLE or capture control resides here."""
    def __init__(self, parent, on_pause, on_cancel):
        super().__init__(parent)
        self.title('LFTVBT | Calibration positions')
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(parent)
        self.protocol('WM_DELETE_WINDOW', on_cancel)
        self.step_text = tk.StringVar()
        self.instruction_text = tk.StringVar()
        self.final_pose_text = tk.StringVar()
        self.phase_text = tk.StringVar()
        self.timer_text = tk.StringVar()
        tk.Label(self, textvariable=self.step_text, bg=BG, fg=CYAN,
                 font=('Helvetica', 17, 'bold')).pack(pady=(14, 2))
        tk.Label(self, textvariable=self.instruction_text, bg=BG, fg=TEXT,
                 font=('Helvetica', 13, 'bold'), wraplength=480).pack(padx=15)
        self.canvas = tk.Canvas(self, width=480, height=270, bg=PANEL,
                                highlightthickness=0)
        self.canvas.pack(padx=16, pady=(8, 3))
        tk.Label(self, textvariable=self.final_pose_text, bg=BG, fg=TEXT,
                 font=('Helvetica', 10), wraplength=430).pack(padx=16)
        tk.Label(self, textvariable=self.phase_text, bg=BG, fg=MUTED,
                 font=('Helvetica', 12), wraplength=440).pack(padx=16)
        tk.Label(self, textvariable=self.timer_text, bg=BG, fg=CYAN,
                 font=('Helvetica', 32, 'bold')).pack(pady=(3, 8))
        actions=tk.Frame(self,bg=BG)
        actions.pack(pady=(0, 14))
        self.pause_button=ActionButton(actions,'Pause',on_pause)
        self.pause_button.pack(side='left',padx=7)
        self.cancel_button=ActionButton(actions,'Cancel calibration',on_cancel)
        self.cancel_button.pack(side='left',padx=7)
        self.geometry('526x560')
        self.lift()

    def draw_orientation(self, pose):
        """Fixed face-up landmark map; gold marks the face/edge touching desk.

        Each edge is labelled from one stable viewing convention: look at the
        FRONT of the StickS3, screen above its BLUE button, USB-C at the bottom.
        This avoids mirrored edge instructions in a 3-D perspective drawing.
        """
        c=self.canvas
        c.delete('all')
        contact=POSE_CONTACTS[pose]
        gold='#ffd17a'
        front=(contact!='front')
        x0,y0,x1,y1=176,32,302,238
        # Rounded grey enclosure, approximate real 24:48 front proportions.
        c.create_polygon(x0+12,y0,x1-12,y0,x1,y0+12,x1,y1-12,
                         x1-12,y1,x0+12,y1,x0,y1-12,x0,y0+12,
                         smooth=True,splinesteps=10,fill='#404850',outline='#7e8a93',width=3,
                         tags=('device_body',))
        if front:
            # M5StickS3 front: portrait screen, blue hardware button below.
            c.create_rectangle(190,47,289,172,fill='#141a25',outline='#879098',
                               width=3,tags=('front_screen',))
            c.create_rectangle(197,55,282,164,fill='#132b39',outline='#273a48',width=1)
            c.create_text(239,109,text='LFT VBT',fill=CYAN,font=('Helvetica',13,'bold'))
            c.create_rectangle(205,190,276,207,fill='#1179c7',outline='#82d9ff',
                               width=2,tags=('front_button',))
            c.create_text(240,198,text='BLUE BUTTON',fill=TEXT,font=('Helvetica',7,'bold'))
            # Side power button shown on the housing edge (not front A button).
            c.create_rectangle(300,182,309,208,fill='#3a4047',outline='#9aa6ad',
                               width=2,tags=('side_button',))
        else:
            # Rear reference; blue button and screen are facing the desk.
            c.create_rectangle(194,57,285,192,fill='#283239',outline='#a1a9ad',width=2,
                               tags=('back_label',))
            c.create_text(239,104,text='REAR OF',fill=TEXT,font=('Helvetica',11,'bold'))
            c.create_text(239,125,text='STICKS3',fill=TEXT,font=('Helvetica',12,'bold'))
            c.create_text(239,148,text='screen / blue',fill=CYAN,font=('Helvetica',9))
            c.create_text(239,162,text='button underneath',fill=CYAN,font=('Helvetica',9))
            for x,y in ((188,42),(290,42),(188,227),(290,227)):
                c.create_oval(x-3,y-3,x+3,y+3,fill='#c5a05b',outline='#f0dca3')
        # Connector is at the same SHORT end as the front blue button.
        # Even when the back faces up, its physical end remains distinctive.
        c.create_rectangle(216,231,263,240,fill='#161c26',outline='#cbd9e5',
                           width=2,tags=('usb_end',))
        c.create_text(239,260,text='USB-C / GROVE END',fill=TEXT,
                      font=('Helvetica',10,'bold'))
        # Contact highlight, not the orientation of the image itself.
        if contact=='left':
            c.create_line(x0-4,y0+13,x0-4,y1-12,fill=gold,width=7,tags=('contact_left',))
        elif contact=='right':
            c.create_line(x1+5,y0+13,x1+5,y1-12,fill=gold,width=7,tags=('contact_right',))
        elif contact=='top':
            c.create_line(x0+13,y0-5,x1-13,y0-5,fill=gold,width=7,tags=('contact_top',))
        elif contact=='usb':
            c.create_line(x0+13,y1+8,x1-13,y1+8,fill=gold,width=7,tags=('contact_usb',))
        else:
            c.create_rectangle(x0-5,y0-5,x1+5,y1+8,outline=gold,
                               width=5,tags=('contact_back' if contact=='back' else 'contact_front',))
        # Stable edge labels remain on the same screen-facing reference sketch.
        c.create_text(164,130,text='LEFT',angle=90,fill=TEXT,font=('Helvetica',11,'bold'))
        c.create_text(324,130,text='RIGHT',angle=270,fill=TEXT,font=('Helvetica',11,'bold'))
        c.create_text(239,13,text='NON-USB-C END',fill=TEXT,font=('Helvetica',10,'bold'))
        c.create_text(28,34,text='GOLD =',anchor='w',fill=gold,font=('Helvetica',11,'bold'))
        c.create_text(28,53,text='DOWN',anchor='w',fill=gold,font=('Helvetica',12,'bold'))
        c.create_text(28,81,text='Touch that',anchor='w',fill=MUTED,font=('Helvetica',9))
        c.create_text(28,98,text='edge/face to',anchor='w',fill=MUTED,font=('Helvetica',9))
        c.create_text(28,115,text='your desk',anchor='w',fill=MUTED,font=('Helvetica',9))
        c.create_text(349,196,text='Front landmarks:',anchor='w',fill=MUTED,
                      font=('Helvetica',9))
        c.create_text(349,214,text='screen ABOVE',anchor='w',fill=TEXT,font=('Helvetica',9))
        c.create_text(349,232,text='BLUE button',anchor='w',fill='#82d9ff',
                      font=('Helvetica',10,'bold'))


class GuidedTestWindow(tk.Toplevel):
    """Operator cues, not a second BLE receiver or capture pipeline."""
    def __init__(self, parent, mode, on_start, on_close):
        super().__init__(parent)
        self.mode=mode
        self.started_at=None
        self.running=False
        self.done=False
        self.on_start=on_start
        self.on_close=on_close
        self.title('LFTVBT | '+{'desk':'Desk Movement', 'wall':'Wall Movement',
                                   'ble_replay':'BLE Disconnect / PSRAM Replay'}[mode])
        self.transient(parent)
        self.configure(bg=BG)
        self.resizable(False,False)
        self.protocol('WM_DELETE_WINDOW',self._close)
        self.heading=tk.StringVar(value='Prepare the device before starting')
        self.cue=tk.StringVar(value={
            'desk':'Start stationary on desk, then slide horizontally back and forth.',
            'wall':'Start stationary at wall, then slide vertically along one long edge.',
            'ble_replay':('Keep the M5StickS3 powered and in BLE range. The Mac '
                'receiver will disconnect its own BLE link ONCE at 12 seconds, '
                'reconnect to the same device and verify PSRAM replay. '
                'Do NOT switch off the device or Mac Bluetooth.'),
        }[mode])
        self.orientation=tk.StringVar(value={
            'desk':DESK_ORIENTATION,
            'wall':WALL_ORIENTATION,
            'ble_replay':'ANY STABLE ORIENTATION · keep device powered and nearby',
        }[mode])
        self.clock=tk.StringVar(value='Ready')
        self.detail=tk.StringVar(value='Data stays on Mac · receiver owns raw FIFO/CRC')
        tk.Label(self,textvariable=self.heading,bg=BG,fg=CYAN,
                 font=('Helvetica',16,'bold')).pack(padx=18,pady=(18,8))
        tk.Label(self,textvariable=self.cue,bg=BG,fg=TEXT,
                 font=('Helvetica',13),wraplength=445,justify='center').pack(padx=18,pady=6)
        tk.Label(self,text='DEVICE ORIENTATION',bg=BG,fg=MUTED,
                 font=('Helvetica',10,'bold')).pack(padx=18,pady=(8,2))
        tk.Label(self,textvariable=self.orientation,bg=PANEL,fg=TEXT,
                 font=('Helvetica',11,'bold'),wraplength=439,justify='center',
                 padx=12,pady=9).pack(padx=18,fill='x')
        # Real device landmarks and surface-contact marker, like Cal guide.
        # Diagram is only an operator cue; it does not affect acquisition.
        self.motion_canvas=None
        if mode in MOTION_CUES:
            self.motion_canvas=tk.Canvas(self,width=445,height=166,bg=PANEL,
                                         highlightthickness=0)
            self.motion_canvas.pack(padx=18,pady=(6,0))
            self.draw_motion_orientation()
        tk.Label(self,textvariable=self.clock,bg=BG,fg=CYAN,
                 font=('Helvetica',31,'bold')).pack(pady=(10,8))
        tk.Label(self,textvariable=self.detail,bg=BG,fg=MUTED,
                 font=('Helvetica',11),wraplength=445,justify='center').pack(padx=18,pady=(0,13))
        actions=tk.Frame(self,bg=BG)
        actions.pack(pady=(0,16))
        self.start_button=ActionButton(actions,'Start test',self._start,accent=True)
        self.start_button.pack(side='left',padx=6)
        self.close_button=ActionButton(actions,'Close guide',self._close)
        self.close_button.pack(side='left',padx=6)
        self.geometry('505x575' if mode in MOTION_CUES else '505x420')
        self.lift()

    def draw_motion_orientation(self):
        """Top-view device landmarks; contact and arrows differ by test.

        The graphic shows the SCREEN face (which points to the ceiling), not
        a perspective projection or a statement that the face touches wall.
        Gold is the surface contact. Side power button stays away from wall.
        """
        if self.motion_canvas is None:
            return
        c=self.motion_canvas
        c.delete('all')
        gold='#ffd17a'
        c.create_text(222,10,text='TOP VIEW · SCREEN FACES CEILING',
                      fill=TEXT,font=('Helvetica',10,'bold'),tags=('top_view',))
        x0,y0,x1,y1=180,25,252,146
        if self.mode=='desk':
            c.create_rectangle(162,23,271,150,fill='#293541',outline=gold,
                               width=2,tags=('desk_surface',))
            c.create_text(77,77,text='BACK RESTS',fill=gold,
                          font=('Helvetica',9,'bold'))
            c.create_text(77,91,text='ON DESK',fill=gold,
                          font=('Helvetica',9,'bold'))
            c.create_line(298,84,415,84,fill=CYAN,width=3,tags=('movement_arrows',))
            c.create_line(298,84,310,78,fill=CYAN,width=3)
            c.create_line(298,84,310,90,fill=CYAN,width=3)
            c.create_line(415,84,403,78,fill=CYAN,width=3)
            c.create_line(415,84,403,90,fill=CYAN,width=3)
            c.create_text(355,111,text='SLIDE LEFT / RIGHT',fill=TEXT,
                          font=('Helvetica',9,'bold'))
        else:
            # The left edge is opposite the right-hand side POWER button.
            c.create_rectangle(158,24,169,149,fill=gold,outline=gold,
                               tags=('wall_contact',))
            c.create_text(74,75,text='WALL',fill=gold,font=('Helvetica',12,'bold'))
            c.create_text(74,91,text='LONG EDGE',fill=gold,font=('Helvetica',9))
            c.create_line(365,36,365,131,fill=CYAN,width=3,tags=('movement_arrows',))
            c.create_line(365,36,357,48,fill=CYAN,width=3)
            c.create_line(365,36,373,48,fill=CYAN,width=3)
            c.create_line(365,131,357,119,fill=CYAN,width=3)
            c.create_line(365,131,373,119,fill=CYAN,width=3)
            c.create_text(391,84,text='UP / DOWN',angle=270,fill=TEXT,
                          font=('Helvetica',10,'bold'))
        c.create_rectangle(x0,y0,x1,y1,fill='#404850',outline='#87939b',
                           width=3,tags=('device_body',))
        c.create_rectangle(x0+7,y0+8,x1-7,y0+82,fill='#132b39',outline='#7b8994',
                           width=2,tags=('front_screen',))
        c.create_text(216,74,text='LFT VBT',fill=CYAN,font=('Helvetica',8,'bold'))
        c.create_rectangle(x0+16,y0+94,x1-16,y0+105,fill='#1179c7',
                           outline='#82d9ff',width=1,tags=('front_button',))
        c.create_rectangle(x0+25,y1-1,x1-25,y1+4,fill='#161c26',
                           outline='#cbd9e5',tags=('usb_end',))
        c.create_rectangle(x1,y0+84,x1+6,y0+100,fill='#68727b',
                           outline='#b3c1c9',tags=('side_power_button',))
        c.create_text(218,157,text='USB-C / BLUE BUTTON END',fill=MUTED,
                      font=('Helvetica',8,'bold'))

    def _start(self):
        if self.running or self.done:
            return
        if self.on_start(self.mode):
            self.running=True
            self.heading.set('Connecting and starting capture…')
            self.cue.set('Wait for the receiver STARTED event before moving the device')
            self.clock.set('…')
            self.start_button.config(state='disabled')
            self.close_button.config(state='disabled')

    def started(self):
        self.started_at=time.monotonic()
        self.heading.set('Recording · provisional')
        self.detail.set('Only final STOP/ACK/CRC validates the saved raw file')
        self.update_progress()

    def update_progress(self):
        if not self.running or self.started_at is None or self.done:
            return
        elapsed=max(0.,time.monotonic()-self.started_at)
        remain=max(0,math.ceil(TEST_SECONDS[self.mode]-elapsed))
        self.clock.set(f'{remain}s left')
        if self.mode in MOTION_CUES:
            cues=MOTION_CUES[self.mode]
            for time_s,text in reversed(cues):
                if elapsed>=time_s:
                    self.cue.set(text)
                    break
            self.heading.set(self.mode.title()+' movement · '+
                str(min(len(cues),1+sum(elapsed>=t for t,_ in cues[1:])))+'/'+str(len(cues)))
        elif elapsed<12:
            self.cue.set('KEEP POWER ON · automatic host BLE disconnect at ~12s')
        elif self.heading.get().startswith('Recording'):
            self.cue.set('Waiting for disconnect/reconnect confirmation in receiver log')

    def note(self, status):
        if self.mode!='ble_replay' or not self.running:
            return
        if status=='disconnect':
            self.heading.set('Link intentionally disconnected')
            self.cue.set('Waiting for same-session reconnection — do not power-cycle')
        elif status=='lost':
            self.heading.set('BLE disconnected · recovering')
            self.cue.set('Receiver will rediscover device and replay unacknowledged FIFO')
        elif status=='resumed':
            self.heading.set('BLE reconnected · replaying')
            self.cue.set('Keep device powered until final source/host CRC verification')

    def finish(self, result, verdict):
        self.running=False
        self.done=True
        self.heading.set(verdict)
        self.cue.set('Raw capture and receiver status saved locally; no source rewritten')
        self.clock.set('Done')
        self.detail.set('Full evidence is in the saved .result.json and .fifo.bin')
        self.close_button.config(state='normal')
        self.start_button.config(state='disabled')

    def _close(self):
        if self.running:
            messagebox.showwarning('Test active',
                'Use Stop + verify in the main GUI, then close this guide after final CRC.')
            return
        self.on_close()
        self.destroy()




def receiver_launch_command():
    # A frozen executable cannot be used as "python -u capture_fifo_v4.py".
    # Its --capture-receiver mode runs the same receiver in a child process.
    if getattr(sys,'frozen',False):
        return [sys.executable,'--capture-receiver']
    return [sys.executable,'-u',str(HERE/'capture_fifo_v4.py')]



class Gui:
    def __init__(self, root):
        self.root = root
        root.title('LFTVBT | Capture v4')
        root.geometry('1130x805')
        root.minsize(850, 720)
        root.configure(bg=BG)
        self.events = queue.SimpleQueue()
        self.loop = asyncio.new_event_loop()
        self.client = None               # accessed only in BLE loop thread
        self.device_id = None
        self.connected = False
        self.busy_ble = False
        self.pending_start = False
        self.export_busy = False
        self.capture_kind = 'trial'
        self.workspace_mode = 'normal'
        # One optional reference slot. None preserves the primary-only path.
        self.reference_selection = tk.StringVar(value='None')
        self.reference_paired = False
        self.reference_adapter = None
        self.reference_link = None
        self.reference_stop_deadline = None
        self.reference_reconnect_pending = False
        self.reference_ready_deadline = None
        self.reference_display_state = tk.StringVar(value='No reference selected')
        self.saved_reference_visible = False
        self.primary_link_state = tk.StringVar(value='Disconnected')
        self.reference_client = None       # only accessed on existing BLE loop
        self.reference_device_id = None
        self.reference_connected = False
        self.reference_busy = False
        self.reference_process = None
        self.reference_prefix = None
        self.reference_started = False
        self.reference_stopping = False
        self.reference_started_monotonic = None
        self.reference_last_prefix = None
        self.reference_summaries = {}
        self.reference_bulk_counts = {}
        self.reference_state = tk.StringVar(value='Not connected')
        self.reference_capture_state = tk.StringVar(value='Idle — connect RepOne to begin')
        self.reference_counts = tk.StringVar(value='Summaries: 0  ·  Bulk samples: 0')
        self.reference_elapsed = tk.StringVar(value='0.0 s')
        self.reference_result = tk.StringVar(value='No RepOne test recorded')
        # Manual recording has no time deadline; the receiver durably ACKs live windows.
        self.duration_mode = tk.StringVar(value='manual')
        self.diagnostic_mode = tk.StringVar(value='Desk Test')
        self.latest_saved_prefix = None
        self.technical_open = False
        self.calibration_mode = tk.StringVar(value='Basic Cal')
        self.test_description = tk.StringVar(value=TEST_DESCRIPTIONS['basic'])
        self.test_guide = None
        self.test_started_at = None
        self.test_disconnect_seen = False
        self.left_visible = True
        self.right_visible = True
        self.setup_mode = 'next'
        self.editor_vars = {key:tk.StringVar() for key in (
            'exercise','load_kg','repetitions','mount_position','device_orientation',
            'reference_device','calibration_profile')}
        self.recent_prefixes=[]
        self._recent_generation=0
        self.recent_count=tk.StringVar(value='No recordings listed')
        self.export_text=tk.StringVar(value='No ZIP exported')
        self.next_trial_details = blank_details()
        self.capture_trial_details = None
        self.trial_details_text = tk.StringVar(value='Next trial: '+trial_summary(self.next_trial_details))
        self.capture_banner_head = tk.StringVar(value='CONNECT DEVICE TO RECORD')
        self.capture_banner_detail = tk.StringVar(
            value='Set up the next recording on the left, then select Start recording.')
        self.calibration_plan = ()
        self.calibration_index = 0
        self.calibration_captures = {}
        self.calibration_group = None
        self.calibration_device_id = None
        self.calibration_guide = None
        self.calibration_phase = None
        self.calibration_deadline = None
        self.calibration_record_started = None
        self.calibration_retry_reason = None
        self.pending_close = False
        self.process = None
        self.prefix = None
        self.display_prefix = None
        self.process_started = None
        self.stop_requested = False
        self.has_started = False
        self.view_live = False
        self.view_snapshot = None
        self.plot_error = None
        self.last_log = ''
        self.last_plot_refresh = 0
        self.last_flow_at = None
        self.last_flow_bytes = 0
        # Do not touch Documents before the window is mapped: a fresh macOS
        # bundle identity may wait on the user's Documents privacy decision.
        self.output_dir = tk.StringVar(value=str(DEFAULT_OUTPUT))
        self.seconds = tk.StringVar(value='25')
        self.device_text = tk.StringVar(value='No v4 device selected')
        self.battery_text = tk.StringVar(value='Battery: unavailable until connected')
        self.temperature_text = tk.StringVar(value='Chip temperature: not recorded yet')
        self.calibration_text = tk.StringVar(value='Calibration: run a dedicated 5-second still capture')
        self.connection_text = tk.StringVar(value='Disconnected')
        self.record_text = tk.StringVar(value='Idle')
        self.integrity_text = tk.StringVar(value='NOT VERIFIED')
        self.elapsed_text = tk.StringVar(value='0.0 s')
        self.received_text = tk.StringVar(value='0 frames · 0 bytes')
        self.flow_text = tk.StringVar(value='No data flowing')
        self.health_text = tk.StringVar(value='No active capture')
        self.timing_text = tk.StringVar(value='Time is estimated; not per-frame hardware timestamps')
        self.velocity_note = tk.StringVar(value='PREVIEW ONLY · start with device still for 0.5s · no orientation/drift correction')
        self.trial_text = tk.StringVar(value='No trial open')
        self._layout()
        self.thread = threading.Thread(target=self._run_ble_loop, daemon=True)
        self.thread.start()
        self.root.protocol('WM_DELETE_WINDOW', self.close)
        for key,fn in (('<Command-o>',self.open_trial),
                       ('<Command-1>',lambda:self.toggle_sidebar('left')),
                       ('<Command-2>',lambda:self.toggle_sidebar('right')),
                       ('<Control-o>',self.open_trial)):
            self.root.bind(key,lambda _event,action=fn:action())
        self.root.after(125, self.tick)
        self.root.after_idle(self._start_initial_recent_scan)

    def _run_ble_loop(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def _async(self, coroutine, label):
        self.busy_ble = True
        self.refresh_buttons()
        fut = asyncio.run_coroutine_threadsafe(coroutine, self.loop)
        def done(future):
            try:
                result = future.result()
                self.events.put(('ble_ok', label, result))
            except Exception as exc:
                self.events.put(('ble_error', label, str(exc)))
        fut.add_done_callback(done)

    async def _connect(self):
        # Never silently switch sensor halfway through a 3/6-position profile.
        target = (getattr(self, 'calibration_device_id', None) if getattr(self, 'calibration_plan', ()) else None)
        device = await (lookup(target) if target else lookup())
        if device is None:
            raise ConnectionError('No device advertising the OpenVBT v4 service')
        client = BleakClient(device, timeout=20,
                             disconnected_callback=lambda _client: self.events.put(('preflight_lost',)))
        try:
            await client.connect()
            s = unpack_status(bytes(await client.read_gatt_char(STATUS)))
            if s['version'] != 4:
                raise RuntimeError('Selected device is not protocol v4')
            if s['mode'] not in (0, 5):
                raise RuntimeError(f'Device already capturing or faulted (mode {s["mode"]}); not overwriting')
            # Optional standard BLE Battery Service in the staged firmware.
            # On older v4 builds this is absent: report unavailable, not 0%.
            battery_level = None
            try:
                level = bytes(await client.read_gatt_char(BATTERY_LEVEL_UUID))
                if len(level) == 1 and level[0] <= 100:
                    battery_level = level[0]
            except Exception:
                pass  # battery is optional; v4 STATUS/capture takes priority
        except BaseException:
            if client.is_connected:
                await client.disconnect()
            raise
        self.client = client
        return {'id': device.address, 'name': device.name or 'OpenVBT v4', 'status': s, 'battery': battery_level}

    async def _disconnect(self):
        if self.client is not None:
            try:
                if self.client.is_connected:
                    await self.client.disconnect()
            finally:
                self.client = None
        return True

    def connect(self):
        if (self.busy_ble or self.process is not None or self.connected or self.reference_process is not None
                or self.reference_busy or self.pending_start):
            return
        self.connection_text.set('Scanning / connecting…')
        self._async(self._connect(), 'connect')

    def disconnect(self):
        if self.busy_ble or not self.connected or self.process is not None:
            return
        self.connection_text.set('Disconnecting…')
        self._async(self._disconnect(), 'disconnect')

    def _reference_async(self, coroutine, label):
        self.reference_busy = True
        self.refresh_buttons()
        future = asyncio.run_coroutine_threadsafe(coroutine, self.loop)
        def done(completed):
            try:
                self.events.put(('reference_ok', label, completed.result()))
            except Exception as exc:
                self.events.put(('reference_error', label, str(exc)))
        future.add_done_callback(done)

    def _selected_reference(self):
        return REFERENCES.get(self.reference_selection.get())

    async def _reference_connect(self, adapter, target=None):
        device = await BleakScanner.find_device_by_filter(
            lambda dev, adv: (not target or dev.address == target) and adapter.service_uuid in [
                name.lower() for name in (adv.service_uuids or [])], timeout=15)
        if device is None:
            raise ConnectionError(f'No {adapter.name} advertising. Wake it and retry.')
        client = BleakClient(device, timeout=20, disconnected_callback=lambda _client:
                             self.events.put(('reference_lost',)))
        try:
            await client.connect()
            adapter.validate(client)
        except BaseException:
            if client.is_connected:
                await client.disconnect()
            raise
        self.reference_client = client
        return {'id': device.address, 'name': device.name or adapter.name}

    async def _reference_disconnect(self):
        if self.reference_client is not None:
            try:
                if self.reference_client.is_connected:
                    await self.reference_client.disconnect()
            finally:
                self.reference_client = None
        return True

    def reference_connect(self):
        if (self._selected_reference() is None or self.reference_busy or self.reference_connected or
                self.reference_process is not None or self.process is not None or
                self.pending_start or self.busy_ble):
            return
        self.reference_state.set('Scanning for '+self.reference_selection.get()+'…')
        target = self.reference_device_id if self.reference_reconnect_pending else None
        self._reference_async(self._reference_connect(self._selected_reference(), target), 'connect')

    def reference_disconnect(self):
        if (self.reference_busy or not self.reference_connected or self.reference_process is not None
                or self.process is not None or self.pending_start):
            return
        self.reference_reconnect_pending = False
        self.reference_state.set('Disconnecting reference…')
        self._reference_async(self._reference_disconnect(), 'disconnect')

    def reference_start(self):
        if (self._selected_reference() is not REPONE or not self.reference_connected or self.reference_busy or
                self.reference_process is not None or self.process is not None or
                self.pending_start or self.export_busy):
            return
        if not Path(self.output_dir.get()).expanduser().is_dir():
            messagebox.showerror('Output folder', 'Choose an existing local folder before testing.')
            return
        # Explicit release avoids two CoreBluetooth owners for the same Tether.
        self.reference_paired = False
        self.reference_link = None
        self.reference_adapter = REPONE
        self.reference_capture_state.set('Preparing test — releasing RepOne preflight link…')
        self._reference_async(self._reference_disconnect(), 'start_disconnect')

    def _launch_reference(self):
        adapter = self.reference_adapter or REPONE
        stamp = dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        prefix = (self.prefix if self.reference_paired else
                  Path(self.output_dir.get()).expanduser() / f'repone-diagnostic-{stamp}')
        command = adapter.command(prefix, self.reference_device_id, diagnostic=not self.reference_paired)
        try:
            process = subprocess.Popen(command, cwd=HERE, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       text=True, bufsize=1)
        except OSError as exc:
            self.reference_capture_state.set('RepOne test could not launch: '+str(exc))
            self.reference_result.set('No reference recording started')
            if self.reference_paired:
                self._abort_paired_start(str(exc))
            self.refresh_buttons()
            return
        self.reference_process = process
        self.reference_prefix = prefix
        self.reference_started = False
        self.reference_stopping = False
        self.reference_started_monotonic = time.monotonic()
        self.reference_summaries = {}
        self.reference_bulk_counts = {}
        self.reference_counts.set('Summaries: 0' if self.reference_paired else 'Summaries: 0  ·  Bulk samples: 0')
        self.reference_stop_deadline = None
        self.reference_ready_deadline = time.monotonic()+35 if self.reference_paired else None
        self.reference_elapsed.set('0.0 s')
        self.reference_result.set('Reference recording starting; separate local sidecars' if self.reference_paired else
                                  'Test starting; results saved locally, not added to M5 ZIP v1')
        self.reference_capture_state.set('Connecting receiver — wait for READY')
        if self.reference_paired:
            self.reference_display_state.set('Waiting for reference readiness…')
            self._render_reference_rows([], 'Waiting for both devices')
        self._reference_set_lines('Waiting for RepOne notifications. Do not pull until READY appears.')
        threading.Thread(target=self._read_reference_log, args=(process,), daemon=True).start()
        self.refresh_buttons()

    def _read_reference_log(self, process):
        for line in process.stdout:
            self.events.put(('reference_log', line.strip()))
        self.events.put(('reference_eof', process))

    def reference_stop(self):
        process = self.reference_process
        if process is None or process.poll() is not None or self.reference_stopping:
            return
        try:
            process.stdin.write('X\n')
            process.stdin.flush()
            self.reference_stopping = True
            self.reference_capture_state.set('Stopping — saving RepOne raw data and report…')
        except (ValueError, AttributeError, OSError) as exc:
            self.reference_capture_state.set('Could not send Stop: '+str(exc))
        self.refresh_buttons()

    def _reference_set_lines(self, text):
        self.reference_log.config(state='normal')
        self.reference_log.delete('1.0', 'end')
        self.reference_log.insert('end', text)
        self.reference_log.config(state='disabled')

    def _reference_add_line(self, text):
        self.reference_log.config(state='normal')
        self.reference_log.insert('end', text + '\n')
        self.reference_log.see('end')
        self.reference_log.config(state='disabled')

    def show_reference_report(self):
        prefix = self.reference_last_prefix
        if prefix is None:
            self.reference_result.set('No saved RepOne test in this session')
            return
        _, path = source_files(prefix)
        try:
            report = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            self.reference_result.set('Could not open reference report: '+str(exc))
            return
        self._reference_set_lines(format_report(report['analysis']))
        self.reference_result.set(f"{report['integrity']} · {prefix.name} · local only")

    def _reference_log_event(self, line):
        tag = 'REFERENCE_EVENT' if self.reference_paired else 'REPONE_EVENT'
        if line == tag+' READY':
            self.reference_started = True
            self.reference_started_monotonic = time.monotonic()
            self.reference_ready_deadline = None
            if self.reference_paired:
                if not self.pending_start:  # cancelled/watchdog; never start primary late
                    self.reference_stop()
                    return
                if self.reference_process is None or self.reference_process.poll() is not None:
                    self._abort_paired_start('Reference receiver exited before primary could start')
                    return
                self.reference_display_state.set('Reference ready · waiting for primary')
                self.reference_state.set('Ready (receiver)')
                if not self._link_event('reference_ready'):
                    self._abort_paired_start('Could not save reference association')
                    self.reference_stop()
                    return
                self.pending_start = False
                self._launch_primary_receiver()
                if self.process is None:
                    self._abort_paired_start('Primary receiver did not launch')
                    self.reference_stop()
            else:
                self.reference_capture_state.set('READY — PULL THE TETHER NOW · Stop when finished')
                self._reference_add_line('READY — make 1–3 pulls of at least 13 cm, retract between pulls.')
        elif line.startswith(tag+' SUMMARY '):
            try:
                info = json.loads(line[len(tag+' SUMMARY '):])
                self.reference_summaries[info['device_rep_id']] = info
                if not self.reference_paired:
                    self._reference_add_line(
                        f"Rep {info['rep_number']}: mean {info['mean_velocity_m_s']:.3f} m/s · "
                        f"peak {info['peak_velocity_m_s']:.3f} m/s · ROM {info['rom_m']*1000:.0f} mm "
                        f"· bulk expected {info['expected_bulk']}")
                self._reference_update_counts()
                if self.reference_paired:
                    self._render_reference_rows(list(self.reference_summaries.values()), 'Receiving summaries')
            except (KeyError, TypeError, ValueError) as exc:
                self._reference_add_line('Unparsed summary event: '+str(exc))
        elif line.startswith('REPONE_EVENT BULK '):
            try:
                _, _, rep_id, count = line.split()
                self.reference_bulk_counts[int(rep_id)] = int(count)
                self._reference_update_counts()
            except (ValueError, TypeError):
                self._reference_add_line('Unparsed bulk event: '+line)
        elif line.startswith(tag+' FINALIZED '):
            self.reference_capture_state.set('Raw data saved — reading test result…')
        elif line:
            self._reference_add_line(line[:230])

    def _reference_update_counts(self):
        total = sum(self.reference_bulk_counts.values())
        self.reference_counts.set(f'Summaries: {len(self.reference_summaries)}' +
            ('' if self.reference_paired else f'  ·  Bulk samples: {total}'))

    def _reference_completed(self, exit_code):
        prefix = self.reference_prefix
        self.reference_process = None
        self.reference_started = False
        self.reference_stopping = False
        self.reference_ready_deadline = None
        self.reference_stop_deadline = None
        if not self.reference_paired:
            self.reference_last_prefix = prefix
        raw, report_file = (self.reference_adapter or REPONE).files(prefix)
        valid_report = False
        if report_file.is_file():
            try:
                report = json.loads(report_file.read_text(encoding='utf-8'))
                verdict = report['integrity']
                if self.reference_paired and (report.get('capture_mode') != 'summary'
                        or report.get('raw_file') != raw.name or not raw.is_file()):
                    raise ValueError('Paired reference source/report mismatch')
                valid_report = True
                note = report.get('error') or ('Summary capture; timing not independently synchronized.' if self.reference_paired else 'Review same-rep bulk counts; not calibrated or synchronized.')
                self.reference_capture_state.set('TEST SAVED — '+verdict)
                self.reference_result.set(f'{prefix.name} · {note}')
                if self.reference_paired:
                    self._link_event('reference_finished', reference_integrity=verdict)
                    self._show_paired_reference(prefix)
                else:
                    self._reference_set_lines(format_report(report['analysis']))
            except (OSError, ValueError, KeyError) as exc:
                self.reference_capture_state.set('TEST RESULT UNREADABLE')
                self.reference_result.set(str(exc))
        else:
            self.reference_capture_state.set('TEST FAILED — NO REPORT')
            self.reference_result.set(
                f'Receiver exited {exit_code} · '+
                ('raw JSONL may exist' if raw.exists() else 'no raw data saved'))
        self.reference_state.set('Disconnected')
        if self.reference_paired:
            if not valid_report:
                self._link_event('reference_finished', reference_integrity='NO_REPORT' if not report_file.is_file() else 'UNREADABLE_REPORT')
                self.reference_display_state.set('Reference report unavailable; primary result independent')
            if self.pending_start:
                self._abort_paired_start('Reference receiver exited before readiness')
            elif self.process is None:
                self._finish_paired_reference()
            else:
                self.reference_state.set('Reference ended · primary still recording')
        self.refresh_buttons()

    def _link_event(self, event, **fields):
        if self.reference_link is None:
            return False
        self.reference_link['events'].setdefault(event, observation())
        self.reference_link.update(fields)
        try:
            save_link(self.prefix, self.reference_link)
            return True
        except (OSError, ValueError) as exc:
            self.reference_display_state.set('Reference association could not be saved: '+str(exc))
            return False

    def _abort_paired_start(self, reason):
        self.pending_start = False
        self._link_event('start_aborted', reference_integrity='START_ABORTED', start_error=reason)
        self._set_capture_banner('RECORDING NOT STARTED', reason+' · Reconnect devices or select None.', 'failure')
        self.reference_display_state.set('Reference start failed: '+reason)
        if self.reference_process is None:
            self._finish_paired_reference()
        self.refresh_buttons()

    def _schedule_reference_stop(self):
        # Repetition summaries may arrive shortly after the end of motion. A
        # bounded grace after primary STOPPING retains the last notification;
        # the source clocks remain independent.
        self._link_event('primary_stopping')
        if (self.reference_process is not None and not self.reference_stopping
                and self.reference_stop_deadline is None):
            self.reference_stop_deadline = time.monotonic() + 2.0
            self.reference_display_state.set('Finishing reference · final-summary grace')

    def _finish_paired_reference(self):
        if self.process is not None or self.reference_process is not None or self.pending_start:
            return
        self.reference_paired = False
        link = self.reference_link or {}
        if 'primary_finished' in link.get('events', {}):
            result = read_result(self.prefix)
            primary_ok = self._verified_terminal_result(result)
            ref = link.get('reference_integrity', 'NO_REPORT').replace('_', ' ')
            self._set_capture_banner('TRIAL SAVED' if primary_ok else 'TRIAL NOT VERIFIED',
                ('Primary CRC + ACK integrity PASS' if primary_ok else 'Primary integrity not verified')
                + ' · Reference: '+ref+'.', 'success' if primary_ok else 'failure')
            self._show_paired_reference(self.prefix)
        self.reference_reconnect_pending = (self._selected_reference() is not None and not self.reference_connected)
        # Reconnect one device at a time, retaining the selected reference ID.
        if not self.connected:
            self.root.after(900, self.connect)
        elif self.reference_reconnect_pending:
            self.root.after(900, self.reference_connect)

    def _reference_selected(self, *_):
        self.reference_reconnect_pending = False
        self.reference_device_id = None
        self.reference_state.set('Disconnected' if self._selected_reference() else 'Not selected')
        if self.setup_mode == 'next':
            self.editor_vars['reference_device'].set(self.reference_selection.get())
        if self.workspace_mode == 'normal':
            self._render_reference_rows([], 'Reference not connected' if self._selected_reference() else 'No reference selected')
        self.refresh_buttons()

    def _render_reference_rows(self, rows, status):
        self.reference_display_state.set(status)
        self.reference_summary_text.config(state='normal')
        self.reference_summary_text.delete('1.0', 'end')
        self.reference_summary_text.insert('end', ' Rep    Mean    Peak   ROM  Dur(s)  Peak@mm  Peak%  TTP(ms)\n')
        for r in rows:
            ttp = r.get('time_to_peak_velocity_ms')
            height = r.get('peak_height_mm')
            location = r.get('peak_location_pct')
            location_text = '-' if location is None else f'{location:.1f}'
            self.reference_summary_text.insert('end',
                f"{r['rep_number']:4}  {r['mean_velocity_m_s']:6.3f}  {r['peak_velocity_m_s']:6.3f}  "
                f"{r['rom_m']*1000:4.0f}  {r['duration_s']:6.3f}  "
                f"{str(height) if height is not None else '-':>7}  {location_text:>5}  {str(ttp) if ttp is not None else '-':>7}\n")
        self.reference_summary_text.config(state='disabled')
        self.reference_summary_text.see('end')

    def _show_paired_reference(self, prefix):
        self.saved_reference_visible = False
        try:
            link = read_link(prefix)
            if link is None:
                self._render_reference_rows([], 'No captured reference for this trial')
                return
            self.saved_reference_visible = True
            adapter = next(a for a in REFERENCES.values() if a.key == link['reference_type'])
            status = adapter.name+' · '+link.get('reference_integrity', 'UNKNOWN').replace('_', ' ')
            raw, report_path = adapter.files(prefix)
            if not report_path.is_file() or not raw.is_file():
                self._render_reference_rows([], status+' · original data/report missing or pending')
                return
            report = adapter.read_report(prefix)
            if report.get('capture_mode') != 'summary' or report.get('raw_file') != raw.name:
                raise ValueError('Reference report does not match the paired source')
            rows = adapter.summary_rows(report)
            status += f' · {len(rows)} reps · arrival timing only'
            annotation = read_metadata(prefix)
            expected = annotation['details'].get('repetitions') if annotation else None
            if expected is not None and expected != len(rows):
                status += f' · REVIEW: labelled {expected} reps'
            start = link['events'].get('primary_started', {}).get('host_monotonic_ns')
            end = link['events'].get('primary_stopping', {}).get('host_monotonic_ns')
            if start and any((r.get('host_time_monotonic_ns') or 0) < start for r in rows):
                status += ' · REVIEW: pre-start arrivals'
            if end and any((r.get('host_time_monotonic_ns') or 0) > end for r in rows):
                status += ' · includes final-grace arrivals'
            self._render_reference_rows(rows, status)
        except (OSError, ValueError, KeyError, TypeError, StopIteration) as exc:
            self.saved_reference_visible = True
            self._render_reference_rows([], 'Reference report unavailable: '+str(exc))
        finally:
            self._update_reference_panel()

    def _update_reference_panel(self):
        visible = ((self.workspace_mode == 'normal' and self._selected_reference() is not None)
                   or (self.workspace_mode == 'recordings' and self.saved_reference_visible))
        if visible and self.graph_stack.winfo_manager():
            if not self.reference_summary_frame.winfo_manager():
                self.reference_summary_frame.pack(fill='x', pady=(0,8), before=self.graph_stack)
        else:
            self.reference_summary_frame.pack_forget()

    def browse_output(self):
        selected = filedialog.askdirectory(title='Private raw capture directory',
                                            initialdir=self.output_dir.get())
        if selected:
            self.output_dir.set(selected)
            self._refresh_recent_trials()

    def _set_capture_banner(self, heading, detail, tone='info'):
        '''Operator feedback only; never infers capture integrity from a button.'''
        self.capture_banner_head.set(heading)
        self.capture_banner_detail.set(detail)
        if hasattr(self, 'capture_banner_title'):
            colour={'info':CYAN, 'success':YELLOW, 'failure':AXIS_COLORS[0]}.get(tone,CYAN)
            self.capture_banner_title.config(fg=colour)

    @staticmethod
    def _verified_terminal_result(result):
        if not result or result.get('integrity') != 'PASS' or result.get('error') is not None:
            return False
        last=result.get('last_status') or {}
        return (last.get('mode') == 5 and last.get('produced') is not None
                and last.get('produced') == last.get('acknowledged'))

    def start(self):
        if self.setup_mode=='saved':
            self._populate_editor(self.next_trial_details,'next')
        if self.calibration_plan and self.calibration_index < len(self.calibration_plan):
            if not messagebox.askyesno('Calibration in progress',
                    'Abort the unfinished calibration before recording a normal trial?'):
                return
            self._clear_calibration_plan()
        try:
            source=(self._details_from_editor() if self.setup_mode=='next'
                    else self.next_trial_details)
            prospective=normalize_details(source)
        except ValueError as exc:
            self.health_text.set('Trial details invalid: '+str(exc))
            return
        if not prospective['exercise']:
            if not messagebox.askyesno('Unlabelled barbell trial',
                    'No exercise entered. Record raw data anyway? You can label '
                    'the saved trial afterward.'):
                return
        if self.setup_mode=='next':
            self._save_next_trial_details(prospective)
        self._begin_capture(kind='trial')

    def _details_from_editor(self):
        values={key:var.get() for key,var in self.editor_vars.items()}
        values['notes']=self.editor_notes.get('1.0','end-1c')
        if self.setup_mode == 'next':
            values['reference_device'] = self.reference_selection.get()
        return normalize_details(values)

    def _populate_editor(self, details, mode):
        self.setup_mode=mode
        for key,var in self.editor_vars.items():
            val=details.get(key)
            var.set('' if val is None else str(val))
        if mode == 'next':
            self.editor_vars['reference_device'].set(self.reference_selection.get())
        self.editor_entries['reference_device'].config(state='readonly' if mode == 'next' else 'normal')
        self.editor_notes.delete('1.0','end')
        self.editor_notes.insert('1.0',details.get('notes',''))
        self.editor_heading.set('NEXT RECORDING · DETAILS' if mode=='next' else 'SAVED TRIAL · EDIT')
        self.editor_hint.set('These details are saved with the recording when Start recording is pressed.'
            if mode=='next' else 'Edit fields, then choose Save annotations')
        self.refresh_buttons()

    def edit_next_trial(self):
        if self.process is not None or self.pending_start or self.busy_ble:
            return
        if self.setup_mode=='next':
            # Keep edits in the visible form, no unnecessary modal dialog.
            pass
        else:
            self._populate_editor(self.next_trial_details,'next')
        self._set_sidebar('left',True)
        self.editor_entries['exercise'].focus_set()

    def _save_next_trial_details(self, details):
        self.next_trial_details=normalize_details(details)
        self.trial_details_text.set('Next: '+trial_summary(self.next_trial_details))

    def edit_saved_trial(self):
        if self.process is not None or self.pending_start or self.busy_ble:
            return
        prefix=self.display_prefix
        if prefix is None or not self._has_saved_trial():
            self.health_text.set('Open a saved recording in the right sidebar first')
            return
        try:
            record=read_metadata(prefix)
        except (ValueError,OSError) as exc:
            self.health_text.set('Cannot edit saved annotations: '+str(exc))
            return
        self._populate_editor(record['details'] if record else blank_details(),'saved')
        self._set_sidebar('left',True)
        self.editor_entries['exercise'].focus_set()

    def save_saved_details(self):
        if self.setup_mode!='saved' or self.process is not None or not self._has_saved_trial():
            return
        try:
            details=self._details_from_editor()
            write_metadata(self.display_prefix,details,kind=self._record_kind(self.display_prefix))
        except (ValueError,OSError) as exc:
            self.health_text.set('Trial annotation NOT saved: '+str(exc))
            return
        self.health_text.set('Saved annotations · original raw and CRC unchanged')
        self.calibration_text.set('Trial details: '+trial_summary(details))
        self.trial_details_text.set('Saved: '+trial_summary(details))
        self.refresh_buttons()

    def _set_sidebar(self,side,visible):
        panel=self.left_panel if side=='left' else self.right_panel
        if side=='left':self.left_visible=visible
        else:self.right_visible=visible
        if visible:panel.grid()
        else:panel.grid_remove()
        self.root.after_idle(self.draw)

    def toggle_sidebar(self,side):
        self._set_sidebar(side,not (self.left_visible if side=='left' else self.right_visible))

    @staticmethod
    def _record_kind(prefix):
        name=Path(prefix).name
        for tag,kind in (('v4-calibration-','calibration'),('v4-desk-test-','desk'),
                         ('v4-wall-test-','wall'),('v4-ble-replay-','ble_replay')):
            if name.startswith(tag):
                return kind
        return 'trial'

    def _has_saved_trial(self):
        p=self.display_prefix
        return (p is not None and (Path(str(p)+'.result.json').is_file()
                                  or Path(str(p)+'.fifo.bin').is_file()))

    def _show_pose(self):
        if not self.calibration_plan:
            return
        pose=self.calibration_plan[self.calibration_index]
        if self.calibration_guide is None or not self.calibration_guide.winfo_exists():
            self.calibration_guide=CalibrationGuide(self.root,self._pause_calibration,
                                                     self._cancel_calibration)
        guide=self.calibration_guide
        guide.step_text.set(f'Position {self.calibration_index+1} of {len(self.calibration_plan)}')
        guide.instruction_text.set(POSE_MOVES[pose])
        guide.final_pose_text.set('Gold-highlighted edge or face must rest on desk • hands off while recording')
        guide.draw_orientation(pose)
        guide.lift()
        self.calibration_text.set(f'Position {self.calibration_index+1}/{len(self.calibration_plan)}: '
                                  +POSE_LABELS[pose])

    def _prepare_pose(self):
        self._show_pose()
        self.calibration_phase='reposition'
        self.calibration_retry_reason=None
        self.calibration_deadline=time.monotonic()+5.0
        self._update_pose_status()
        self.refresh_buttons()

    def _update_pose_status(self):
        if not self.calibration_plan or self.calibration_guide is None:
            return
        guide=self.calibration_guide
        phase=self.calibration_phase
        remaining=max(0,math.ceil((self.calibration_deadline or 0)-time.monotonic()))
        phases={
            'reposition':('MOVE NOW — place/flip the device as illustrated',str(remaining)),
            'settle':('HANDS OFF — allow it to settle',str(remaining)),
            'waiting_connection':('Connecting to sensor; keep the device still','…'),
            'starting':('Starting five-second capture; keep still','…'),
            'recording':('RECORDING — do not touch the device',
                         str(max(0,math.ceil(5-(time.monotonic()-(self.calibration_record_started or time.monotonic())))))+'s'),
            'verifying':('Verifying source CRC and stationarity — keep it still','…'),
            'paused':('PAUSED — reposition, then resume when ready','—'),
            'retry':(self.calibration_retry_reason or
                     'Pose not qualified. Retry this pose or cancel','!'),
        }
        phase_label,timer=phases.get(phase,('',''))
        guide.phase_text.set(phase_label)
        guide.timer_text.set(timer)
        guide.pause_button.config(text='Resume / retry' if phase in ('paused','retry') else 'Pause',
                state='disabled' if phase in ('starting','recording','verifying') else 'normal')
        guide.cancel_button.config(state='disabled' if self.process is not None or
                                         self.pending_start else 'normal')

    def _pose_clock(self):
        if self.calibration_phase=='reposition' and time.monotonic()>=self.calibration_deadline:
            self.calibration_phase='settle'
            self.calibration_deadline=time.monotonic()+2.0
        elif self.calibration_phase=='settle' and time.monotonic()>=self.calibration_deadline:
            self.calibration_phase='waiting_connection'
            self._start_prepared_pose()
        self._update_pose_status()

    def _start_prepared_pose(self):
        if not self.calibration_plan or self.calibration_phase!='waiting_connection':
            return
        if self.process is not None or self.busy_ble:
            return
        if not self.connected:
            self.connect()
            return
        if self._begin_capture(kind='calibration'):
            self.calibration_phase='starting'
        else:
            self.calibration_phase='retry'

    def _pause_calibration(self):
        if self.process is not None or self.pending_start:
            return
        if self.calibration_phase in ('paused','retry'):
            self._prepare_pose()
        elif self.calibration_phase in ('reposition','settle','waiting_connection'):
            self.calibration_phase='paused'
            self.calibration_deadline=None
            self._update_pose_status()

    def _cancel_calibration(self):
        if self.process is not None or self.pending_start:
            messagebox.showwarning('Calibration recording',
                'Wait for verification or use Stop + verify in the main GUI before cancelling.')
            return
        self._clear_calibration_plan()
        self.calibration_text.set('Calibration cancelled; existing raw captures preserved')
        self.refresh_buttons()

    def _clear_calibration_plan(self):
        self.calibration_plan = ()
        self.calibration_index = 0
        self.calibration_captures = {}
        self.calibration_group = None
        self.calibration_device_id = None
        self.calibration_phase = None
        self.calibration_deadline = None
        self.calibration_record_started = None
        self.calibration_retry_reason = None
        if self.calibration_guide is not None:
            self.calibration_guide.destroy()
            self.calibration_guide = None

    def select_test(self):
        selected=(self.diagnostic_mode.get() if self.workspace_mode=='diagnostics'
                  else self.calibration_mode.get())
        mode=TEST_MODES[selected]
        if mode in POSES:
            self.calibrate()
            return
        if self.test_guide is not None and self.test_guide.winfo_exists():
            self.test_guide.lift()
            return
        self.test_guide=GuidedTestWindow(self.root,mode,self._start_guided_test,
                                         self._close_test_guide)
        self.refresh_buttons()

    def _close_test_guide(self):
        self.test_guide=None
        self.test_started_at=None
        self.refresh_buttons()

    def _start_guided_test(self,mode):
        if mode not in TEST_SECONDS:
            return False
        return self._begin_capture(kind=mode)

    def calibrate(self):
        # Every position is an independently CRC-verified 5s capture. The GUI
        # guides re-positioning but never records while the unit is moved.
        if not self.calibration_plan:
            mode = TEST_MODES[self.calibration_mode.get()]
            if mode not in POSES:
                raise ValueError('Unknown calibration mode')
            self.calibration_plan = POSES[mode]
            self.calibration_index = 0
            self.calibration_captures = {}
            self.calibration_group = dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
            self.calibration_device_id = self.device_id
        self._prepare_pose()

    def _begin_capture(self, *, kind):
        if (not self.connected or self.busy_ble or self.process is not None or self.pending_start
                or self.reference_process is not None or self.reference_busy):
            return False
        adapter = self._selected_reference() if kind == 'trial' else None
        if adapter is not None and not self.reference_connected:
            self._set_capture_banner('REFERENCE NOT READY', 'Connect the selected reference or choose None.', 'failure')
            return False
        self.reference_paired = adapter is not None
        self.reference_adapter = adapter
        self.reference_link = None
        try:
            seconds = 5.0 if kind == 'calibration' else (
                TEST_SECONDS[kind] if kind in TEST_SECONDS else
                (float(self.seconds.get()) if self.duration_mode.get()=='timed' else None))
            if seconds is not None and (not math.isfinite(seconds) or seconds <= 0):
                raise ValueError()
        except ValueError:
            messagebox.showerror('Duration', 'Choose a finite recording duration greater than zero.')
            return False
        directory = Path(self.output_dir.get()).expanduser()
        if not directory.is_dir():
            messagebox.showerror('Output folder', 'Choose an existing local directory before recording.')
            return False
        self.capture_kind = kind
        self.capture_seconds = seconds
        try:
            if kind=='trial' and self.setup_mode=='next':
                self._save_next_trial_details(self._details_from_editor())
            self.capture_trial_details = (normalize_details(self.next_trial_details)
                                          if kind == 'trial' else None)
            if self.capture_trial_details is not None:
                self.capture_trial_details['reference_device'] = adapter.name if adapter else 'None'
        except ValueError as exc:
            self.health_text.set('Invalid trial details: '+str(exc))
            return False
        self.test_disconnect_seen=False
        self.pending_start = True
        self._set_capture_banner('PREPARING RECORDING' if kind=='trial' else 'PREPARING DEVICE TEST',
            'Releasing the BLE preflight connection before starting the receiver.')
        if kind != 'calibration':
            self.calibration_text.set(TEST_DESCRIPTIONS.get(kind,
                'Trial: keep still at start and end; record raw movements'))
        # The CLI must own the only BLE connection while it acquires.
        self.connection_text.set('Releasing preflight BLE connection…')
        self._async(self._disconnect(), 'start_disconnect')
        return True

    def _launch_capture(self):
        stamp = dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        tag = {'calibration':'v4-calibration', 'desk':'v4-desk-test',
               'wall':'v4-wall-test', 'ble_replay':'v4-ble-replay'}.get(self.capture_kind,'v4-gui')
        self.prefix = Path(self.output_dir.get()).expanduser() / f'{tag}-{stamp}'
        self.display_prefix = self.prefix
        if self.capture_kind == 'trial':
            # Save the annotation BEFORE launching the receiver, so an
            # interrupted GUI cannot orphan an otherwise valid raw capture.
            # Fail closed if the private sidecar cannot be saved.
            try:
                if self._has_saved_trial() or metadata_path(self.prefix).exists() or link_path(self.prefix).exists():
                    raise FileExistsError('Capture prefix already exists')
                write_metadata(self.prefix, self.capture_trial_details, kind='trial')
            except (ValueError,OSError) as exc:
                self.record_text.set('Trial metadata save failed; recording not started')
                self.integrity_text.set('NOT VERIFIED')
                self.health_text.set('Could not save private trial details: '+str(exc))
                self._set_capture_banner('RECORDING NOT STARTED',
                    'Trial details could not be saved; correct the folder or permission error.', 'failure')
                self.refresh_buttons()
                return
            # Reuse exercise/load/mount for repeated sets, but not actual rep
            # counts or one-off notes from the previous recording.
            self.next_trial_details.update(repetitions=None,notes='')
            self.trial_details_text.set('Recording: '+trial_summary(self.capture_trial_details))
            if self.setup_mode=='next':
                self._populate_editor(self.next_trial_details,'next')
        if self.reference_paired:
            self.reference_link = {'schema_version': 1, 'trial_prefix': self.prefix.name,
                'reference_type': self.reference_adapter.key, 'reference_name': self.reference_adapter.name,
                'device_identifier': self.reference_device_id, 'reference_integrity': 'PENDING', 'events': {},
                'timing_note': 'Host event arrival anchors, not synchronized device sample timestamps'}
            if not self._link_event('preparing'):
                self._abort_paired_start('Could not save reference association')
                return
            self.pending_start = True
            self._set_capture_banner('PREPARING BOTH DEVICES', 'Wait until both receivers are ready before lifting.')
            self._reference_async(self._reference_disconnect(), 'paired_disconnect')
            return
        self._render_reference_rows([], 'No reference selected')
        self._launch_primary_receiver()

    def _launch_primary_receiver(self):
        command = receiver_launch_command() + ['--prefix', str(self.prefix), '--stdin-stop']
        command += (['--until-stop'] if self.capture_seconds is None else ['--seconds', str(self.capture_seconds)])
        if self.device_id:
            command += ['--device-id', self.device_id]
        if self.capture_kind == 'calibration':
            command += ['--calibration']
        elif self.capture_kind == 'ble_replay':
            # Receiver retains sole BLE/ACK authority; explicit one-shot host
            # disconnect uses same-device PSRAM recovery, never power-cycles.
            command += ['--test-disconnect-at', '12']
        try:
            self.process = subprocess.Popen(command, cwd=HERE, stdin=subprocess.PIPE,
                                            stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT, text=True, bufsize=1)
        except OSError as exc:
            self.integrity_text.set('NOT VERIFIED')
            self.record_text.set(f'Could not start: {exc}')
            self._set_capture_banner('RECORDING NOT STARTED',
                'Receiver launch failed. No verified trial was recorded.', 'failure')
            if self.capture_kind == 'trial':
                self.trial_details_text.set('Next trial: '+trial_summary(self.next_trial_details))
            if self.test_guide is not None:
                self.test_guide.finish(None,'Receiver could not start')
            return
        self.process_started = time.monotonic()
        self.stop_requested = False
        self.has_started = False
        self.last_flow_at = None
        self.last_flow_bytes = 0
        self.view_live = True
        self.view_snapshot = None
        self.plot_error = None
        self.draw()
        self.record_text.set('Calibration starting…' if self.capture_kind == 'calibration' else 'Receiver starting…')
        self._set_capture_banner('STARTING RECEIVER',
            'Wait for the device STARTED acknowledgement before beginning the set.')
        self.connection_text.set('Receiver connecting…')
        self.integrity_text.set('PROVISIONAL')
        self.health_text.set('Streaming + capture verification owned by CLI receiver')
        self.trial_text.set(str(self.prefix))
        threading.Thread(target=self._read_receiver_log, args=(self.process,), daemon=True).start()
        self.refresh_buttons()

    def _read_receiver_log(self, process):
        for line in process.stdout:
            self.events.put(('log', line.strip()))

    def stop(self):
        if self.process is None or self.process.poll() is not None or self.stop_requested or not self.has_started:
            return
        try:
            # One short line is safe on Windows and Unix; the child maps it to
            # the receiver's existing cooperative STOP/ACK/CRC path.
            self.process.stdin.write('X\n')
            self.process.stdin.flush()
            self.stop_requested = True
            self.record_text.set('Stopped · saving and checking raw data…')
            self.health_text.set('Do not disconnect or close until final integrity result')
            self._set_capture_banner('SAVING RECORDING…',
                'Completing the device STOP/ACK/CRC integrity checks. Do not disconnect.')
        except (OSError, ValueError, AttributeError) as exc:
            self.health_text.set(f'Stop command not delivered: {exc}')
        self.refresh_buttons()

    def open_trial(self):
        """Open the dedicated recordings workspace, not a native file picker."""
        if self.process is not None or self.pending_start or self.calibration_plan:
            return
        if not self.show_workspace('recordings'):
            return
        self._refresh_recent_trials()
        self.right_scroll.yview_moveto(0.0)
        self.recent_list.focus_set()
        self.health_text.set('Select a recording to view its graphs and annotations')

    @staticmethod
    def _scan_recent_prefixes(directory):
        # Safe to execute off the Tk main thread, including if macOS requests
        # access to Documents. This only discovers existing filenames.
        found={}
        if directory.is_dir():
            for suffix in ('.result.json','.fifo.bin'):
                for path in directory.glob('v4-*'+suffix):
                    prefix=path.with_name(path.name[:-len(suffix)])
                    try:mtime=path.stat().st_mtime
                    except OSError:continue
                    found[prefix]=max(found.get(prefix,0),mtime)
        return [p for p,_ in sorted(found.items(),key=lambda x:x[1],reverse=True)[:80]]

    def _show_recent_prefixes(self, prefixes, labels):
        self.recent_prefixes=prefixes
        self.recent_list.delete(0,'end')
        for label in labels:
            self.recent_list.insert('end',label)
        self.recent_count.set(f'{len(prefixes)} recent recordings · Shift-click for multi-select')
        self.refresh_buttons()

    def _start_initial_recent_scan(self):
        directory=Path(self.output_dir.get()).expanduser()
        generation=self._recent_generation
        self.recent_count.set('Loading recent recordings…')
        def worker():
            try:
                # Preserve first-run folder creation, but never from Tk's
                # startup thread while macOS is awaiting Documents consent.
                try:directory.mkdir(parents=True,exist_ok=True)
                except OSError:pass
                prefixes=self._scan_recent_prefixes(directory)
                labels=[self._trial_label(prefix) for prefix in prefixes]
                self.events.put(('initial_recent',directory,generation,prefixes,labels,None))
            except (OSError, ValueError) as exc:
                self.events.put(('initial_recent',directory,generation,[],[],str(exc)))
        threading.Thread(target=worker,daemon=True).start()

    def _refresh_recent_trials(self):
        # Explicit user refresh remains synchronous so current selection/export
        # behavior stays deterministic. Only the first-run scan is deferred.
        directory=Path(self.output_dir.get()).expanduser()
        self._recent_generation+=1
        prefixes=self._scan_recent_prefixes(directory)
        self._show_recent_prefixes(prefixes,[self._trial_label(p) for p in prefixes])

    def _trial_label(self,prefix):
        name=prefix.name
        match=re.search(r'(20\d{6})-(\d{6})',name)
        time_label=(match.group(1)[4:6]+'/'+match.group(1)[6:8]+' '
                    +match.group(2)[:2]+':'+match.group(2)[2:4]) if match else '--:--'
        kind=self._record_kind(prefix)
        display={'calibration':'Cal','desk':'Desk test','wall':'Wall test',
                 'ble_replay':'BLE replay','trial':'Unlabelled trial'}[kind]
        if kind=='trial':
            try:
                annotation=read_metadata(prefix)
                if annotation:
                    details=annotation['details']
                    display=details['exercise'] or display
                    if details['load_kg'] is not None:
                        display+=f' {details["load_kg"]:g}kg'
            except (ValueError,OSError):
                display='Trial · metadata error'
        ref_mark=' + ref' if link_path(prefix).is_file() else ''
        return time_label+'  '+display[:23-len(ref_mark)]+ref_mark

    def _on_recent_selection(self, _event=None):
        selection=self.recent_list.curselection()
        if (not selection or self.process is not None or
                self.pending_start or self.calibration_plan):
            return
        if len(selection)>1:
            self.export_text.set(f'{len(selection)} recordings selected for ZIP export')
        else:
            index=selection[0]
            if index<len(self.recent_prefixes):
                self.show_trial(self.recent_prefixes[index])
        self.refresh_buttons()

    def _folder_export_prefixes(self):
        directory=Path(self.output_dir.get()).expanduser()
        if not directory.is_dir():
            return []
        found=set()
        for suffix in ('.result.json','.fifo.bin'):
            for path in directory.glob('v4-*'+suffix):
                if path.is_file() and not path.is_symlink():
                    found.add(path.with_name(path.name[:-len(suffix)]))
        return sorted(found)

    def export_selected(self):
        selection=self.recent_list.curselection()
        prefixes=[self.recent_prefixes[i] for i in selection
                  if i<len(self.recent_prefixes)]
        self._start_export(prefixes)

    def export_folder(self):
        if self.export_busy or self.process is not None or self.pending_start or self.busy_ble:
            return
        prefixes=self._folder_export_prefixes()
        if not prefixes:
            self.export_text.set('No v4 captures found in the current folder')
            return
        if not messagebox.askyesno('Export all captures in folder',
                f'Export all {len(prefixes)} v4 captures in the current folder?\n\n'
                'Original raw data and annotation notes will be included. '
                'Failed or incomplete captures stop the export; nothing is skipped. '
                'The ZIP stays local until you share it.'):
            return
        self._start_export(prefixes)

    def _start_export(self,prefixes):
        # Never create a dataset from files still owned by the live receiver.
        if (self.export_busy or self.process is not None or self.pending_start
                or self.busy_ble or self.calibration_plan):
            return
        if not prefixes:
            self.export_text.set('Select one or more finished recordings first')
            return
        directory=Path(self.output_dir.get()).expanduser()
        if len(prefixes)>1000 or any(p.parent!=directory for p in prefixes):
            self.export_text.set('Export selection invalid or too large')
            return
        if self.setup_mode=='saved' and self.display_prefix in prefixes:
            try:
                saved=read_metadata(self.display_prefix)
                if self._details_from_editor()!=(saved['details'] if saved else blank_details()):
                    self.export_text.set('Unsaved annotations: use Save annotations before export')
                    return
            except (ValueError,OSError) as exc:
                self.export_text.set('Cannot verify selected annotations: '+str(exc))
                return
        stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        archive=directory/'exports'/f'LFTVBT-{stamp}-{uuid.uuid4().hex[:8]}.zip'
        self.export_busy=True
        self.export_text.set(f'Exporting {len(prefixes)} selected captures…')
        self.refresh_buttons()

        def worker():
            try:
                manifest=pack_bundle(prefixes,archive)
                self.events.put(('export_ok',str(archive),
                                 (len(manifest['trials']),archive.stat().st_size)))
            except (OSError,ValueError,TypeError,RuntimeError) as exc:
                self.events.put(('export_error',str(archive),str(exc)))
        threading.Thread(target=worker,daemon=True).start()

    def show_trial(self, prefix):
        if self.process is not None:
            return
        prefix = Path(prefix)
        self.display_prefix = prefix
        self.view_live = False
        self.view_snapshot = None
        self.plot_error = None
        self.trial_text.set(str(prefix))
        self.elapsed_text.set('N/A (saved trial)')
        self._update_preview()
        result = read_result(prefix)
        if result:
            self._render_result(result, title='Saved trial')
            valid, detail = check_saved_integrity(prefix, result)
            if valid:
                self.health_text.set('Saved file checked: ' + detail)
                sidecar = prefix.with_suffix('.calibration.json')
                if sidecar.exists():
                    try:
                        qc = json.loads(sidecar.read_text())
                        self.calibration_text.set(f'Calibration {qc["stationary_qc"]} · gyro RMS {qc["gyro_noise_rms_dps_nominal"]}°/s')
                    except (ValueError, KeyError, OSError):
                        self.calibration_text.set('Calibration sidecar unreadable')
            else:
                self.integrity_text.set('FAIL / UNQUALIFIED SAVED FILE')
                self.health_text.set('Saved trial: ' + detail)
        else:
            self.integrity_text.set('NOT VERIFIED')
            self.record_text.set('Saved trial (no result)')
            self.health_text.set('File exists without a terminal verified result')
        try:
            annotation=read_metadata(prefix)
            if annotation:
                self.calibration_text.set('Trial details: '+trial_summary(annotation['details']))
            elif self._record_kind(prefix)=='trial':
                self.calibration_text.set('Unlabelled historical trial · use Edit saved trial')
            self._populate_editor(annotation['details'] if annotation else blank_details(),'saved')
            self.trial_details_text.set('Saved: '+trial_summary(annotation['details'])
                                        if annotation else 'Saved: unlabelled')
        except (ValueError,OSError) as exc:
            self.calibration_text.set('Trial annotation unavailable: '+str(exc))
        self._show_paired_reference(prefix)
        self.refresh_buttons()

    def _render_result(self, result, title='Capture finished'):
        temperature = result.get('sensor_temperature') or {}
        if temperature.get('start_c') is not None or temperature.get('end_c') is not None:
            def show(value):
                return f'{value:.1f}°C' if value is not None else 'unknown'
            self.temperature_text.set('BMI270 die: ' + show(temperature.get('start_c')) +
                                      ' → ' + show(temperature.get('end_c')))
        else:
            self.temperature_text.set('BMI270 die: unavailable (legacy or invalid measurement)')
        verdict = result.get('integrity')
        final = result.get('last_status') or {}
        detail = result.get('error')
        if self._verified_terminal_result(result):
            self.integrity_text.set('PASS · CRC + ACK')
            self.health_text.set('Verified CRC + offsets · '
                f'gaps {result.get("gap_events", "?")} · '
                f'BLE reconnects {result.get("reconnections", "?")} · '
                f'replayed {final.get("replay_bytes", "?")} B · '
                f'source drops {final.get("dropped_bytes", "?")} · '
                f'I²C {final.get("bus_errors", "?")} · '
                f'notify errors {final.get("notify_errors", "?")}')
        else:
            self.integrity_text.set('FAIL / UNQUALIFIED')
            self.health_text.set(f'No validated integrity: {detail or verdict or "missing final status"}')
        self.record_text.set(title)

    def _finalize_calibration(self, result):
        if self.capture_kind != 'calibration':
            return
        try:
            report = analyze_stationary(self.prefix)
            path = save_calibration(self.prefix, report)
            quality = report['stationary_qc']
            self.record_text.set('Calibration recorded · ' + quality)
            if quality != 'PASS':
                self.health_text.set('RAW CRC PASS; stationary QC REVIEW: ' + '; '.join(report['qc_warnings']))
                self.calibration_phase='retry'
                self.calibration_retry_reason='DEVICE MOVED — hold still and retry this pose'
                self.calibration_text.set('Repeat current position (stationarity QC REVIEW)')
                self.root.after(800, self.connect)
                return
            pose = self.calibration_plan[self.calibration_index]
            if pose.startswith('opposite_'):
                base=pose.removeprefix('opposite_')
                original=analyze_stationary(self.calibration_captures[base])
                vec_a=original.get('initial_gravity_direction_sensor_xyz')
                vec_b=report.get('initial_gravity_direction_sensor_xyz')
                if vec_a is None or vec_b is None:
                    self.calibration_phase='retry'
                    self.calibration_retry_reason='Cannot verify opposite face/edge — retry this pose'
                    self.calibration_text.set('Cannot verify opposing orientation; retry this side')
                    self.health_text.set('Verified raw saved; missing stationary gravity direction')
                    self.root.after(800,self.connect)
                    return
                dot=sum(a*b for a,b in zip(vec_a,vec_b))
                angle=math.degrees(math.acos(max(-1.,min(1.,dot))))
                if dot > -0.95:
                    self.calibration_phase='retry'
                    self.calibration_retry_reason=(
                        f'WRONG SIDE: {angle:.1f}° from first position — flip to OTHER edge/face')
                    self.calibration_text.set(
                        f'Wrong side: {pose} is only {angle:.1f}° from {base}; flip to OPPOSITE side')
                    self.health_text.set('Captured raw preserved; opposing pose QC REVIEW · retry same step')
                    self.root.after(800,self.connect)
                    return
            self.calibration_captures[pose] = self.prefix
            self.calibration_index += 1
            if self.calibration_index < len(self.calibration_plan):
                next_pose = self.calibration_plan[self.calibration_index]
                self.health_text.set(f'Pose {pose} PASS · gyro RMS {report["gyro_noise_rms_dps_nominal"]:.2f}°/s; source saved')
                self._prepare_pose()  # next visual cue and countdown; no motion samples
                self.root.after(800, self.connect)  # BLE preflight, before next recording
            else:
                mode = TEST_MODES[self.calibration_mode.get()]
                profile = build_profile(mode,self.calibration_captures)
                output = Path(self.output_dir.get()).expanduser()/f'v4-calibration-profile-{self.calibration_group}.json'
                save_profile(output,profile)
                self.calibration_text.set(f'{mode.upper()} calibration {profile["stationary_qc"]} · saved {output.name}')
                self.health_text.set('Profile ' + profile['stationary_qc'] +
                    (' · ' + '; '.join(profile['qc_warnings']) if profile['qc_warnings'] else
                     ' · verified poses, raw preserved'))
                self.record_text.set('Calibration profile · ' + profile['stationary_qc'])
                self._clear_calibration_plan()
        except Exception as exc:
            self.calibration_text.set('Calibration could not be qualified: ' + str(exc))
            self.health_text.set('RAW capture result remains separate from calibration QC')
            self.calibration_phase='retry'
            # On a failed final profile build there is no next pose to index.
            if self.calibration_index >= len(self.calibration_plan):
                self.calibration_index=len(self.calibration_plan)-1

    def _on_log(self, line):
        self.last_log = line
        if line.startswith('VBT_EVENT CONNECTED'):
            self.connection_text.set('Receiver BLE connected')
        elif line.startswith('VBT_EVENT CALIBRATION_DEVICE'):
            self.record_text.set('Device CALIBRATE · hold still')
        elif line.startswith('VBT_EVENT CALIBRATION_LEGACY'):
            self.record_text.set('Legacy device RECORDING · hold still')
        elif line.startswith('VBT_EVENT STARTED'):
            self.has_started = True
            if self.capture_kind in TEST_SECONDS and self.test_guide is not None:
                self.test_guide.started()
            if self.capture_kind=='calibration':
                self.calibration_phase='recording'
                self.calibration_record_started=time.monotonic()
            self.refresh_buttons()
            self.record_text.set('Hold still · calibration (unverified)' if self.capture_kind == 'calibration'
                                 else 'Recording · provisional')
            if self.reference_paired:
                self._link_event('primary_started')
                self.reference_display_state.set('Reference recording' if self.reference_process is not None else 'Reference unavailable · primary recording')
            self._set_capture_banner('RECORDING · IN PROGRESS',
                'Press Stop recording when finished. The final data check runs automatically.')
        elif line.startswith('VBT_EVENT CHECKPOINT'):
            self.health_text.set('Live durable checkpoint · source ACK confirmed')
        elif line.startswith('VBT_EVENT TEST_DISCONNECT'):
            self.test_disconnect_seen=True
            if self.test_guide is not None:
                self.test_guide.note('disconnect')
        elif line.startswith('VBT_EVENT LINK_LOST'):
            if self.test_guide is not None:
                self.test_guide.note('lost')
            self.connection_text.set('BLE link lost; receiver recovering')
            self.health_text.set('Reconnection/replay in progress; raw bytes not yet verified')
            self._set_capture_banner('RECONNECTING · UNVERIFIED',
                'BLE replay is in progress. Keep the device powered and await final integrity checks.')
        elif line.startswith('VBT_EVENT RESUMED'):
            if self.test_guide is not None:
                self.test_guide.note('resumed')
            self.connection_text.set('Receiver BLE reconnected')
            self._set_capture_banner('RECORDING · LINK RESTORED',
                'Continue the set or use Stop + verify. Final CRC + ACK still pending.')
        elif line.startswith('VBT_EVENT STOPPING'):
            if self.reference_paired:
                self._schedule_reference_stop()
            if self.capture_kind=='calibration': self.calibration_phase='verifying'
            self.record_text.set('Stopped · verifying raw/CRC…')
            self._set_capture_banner('SAVING RECORDING…',
                'Receiver is completing the final raw-data integrity check.')
        elif line.startswith('RESULT'):
            self.record_text.set('Terminal result received')
        elif line.startswith('BLE connection interrupted:'):
            self.connection_text.set('BLE interrupted; attempting reconnect')

    def _handle_event(self, event):
        kind, *values = event
        if kind == 'initial_recent':
            directory,generation,prefixes,labels,error=values
            if (self._recent_generation==generation and
                    Path(self.output_dir.get()).expanduser()==directory):
                if error:
                    self.recent_count.set('Recent recordings unavailable: '+error[:90])
                else:
                    self._show_recent_prefixes(prefixes,labels)
            return
        if kind == 'reference_log':
            self._reference_log_event(values[0])
            return
        if kind == 'reference_eof':
            process = values[0]
            if process is self.reference_process:
                exit_code = process.wait(timeout=1)
                for stream in (process.stdin, process.stdout):
                    if stream is not None:
                        try:stream.close()
                        except OSError:pass
                self._reference_completed(exit_code)
            return
        if kind == 'reference_lost':
            if self.reference_process is None and not self.reference_busy:
                self.reference_connected = False
                self.reference_state.set('RepOne disconnected — wake and scan again')
                self.refresh_buttons()
            return
        if kind in ('reference_ok', 'reference_error'):
            label, payload = values
            self.reference_busy = False
            if kind == 'reference_error':
                self.reference_connected = False
                self.reference_capture_state.set('RepOne connection error: '+str(payload))
                self.reference_state.set('Not connected — wake reference and retry')
                self.reference_reconnect_pending = False
                if label == 'paired_disconnect':
                    self._abort_paired_start(str(payload))
            elif label == 'connect':
                self.reference_connected = True
                self.reference_device_id = payload['id']
                self.reference_state.set(payload['name']+' · connected')
                self.reference_reconnect_pending = False
                self.reference_capture_state.set('Connected · ready')
            elif label in ('disconnect', 'start_disconnect', 'paired_disconnect', 'close_disconnect'):
                self.reference_connected = False
                self.reference_state.set('Disconnected')
                if label in ('start_disconnect', 'paired_disconnect'):
                    self._launch_reference()
                elif label == 'close_disconnect':
                    self.close()
            self.refresh_buttons()
            return
        if kind == 'preflight_lost':
            if not self.busy_ble and self.process is None:
                self.connected = False
                self.connection_text.set('Preflight BLE link lost')
                self.refresh_buttons()
            return
        if kind == 'log':
            self._on_log(values[0])
            return
        if kind in ('export_ok','export_error'):
            path,payload=values
            self.export_busy=False
            if kind=='export_ok':
                count,archive_bytes=payload
                self.export_text.set(f'Saved {count} verified trial(s), {archive_bytes:,} bytes to {path}')
                self.health_text.set('ZIP verified · source CRC + SHA-256 PASS · local only')
            else:
                self.export_text.set('Export stopped · '+str(payload))
                self.health_text.set('Export not created; inspect the selected capture(s)')
            self.refresh_buttons()
            return
        label, payload = values
        self.busy_ble = False
        if kind == 'ble_error':
            self.connected = False
            self.connection_text.set('Disconnected / connection failed')
            self.health_text.set(str(payload))
            was_start_pending=self.pending_start
            self.pending_start = False
            if was_start_pending and self.reference_paired:
                self.reference_paired = False
                self._set_capture_banner('RECORDING NOT STARTED', 'Primary preflight release failed; reconnect primary.', 'failure')
            if was_start_pending and self.capture_kind in TEST_SECONDS and self.test_guide is not None:
                self.test_guide.finish(None,'BLE preflight failure · test did not start')
            if self.calibration_plan:
                self.calibration_phase='retry'
                self.calibration_retry_reason='BLE FAILED — retry this position once connection returns'
                self.calibration_text.set('BLE connection failed; retry current position')
            if self.pending_close:
                self.root.destroy()
            self.refresh_buttons()
            return
        if label == 'connect':
            self.connected = True
            self.device_id = payload['id']
            s = payload['status']
            self.device_text.set(f'{payload["name"]} · {payload["id"]} · v{s["version"]} · {s["odr_hz"]} Hz')
            battery = payload.get('battery')
            if battery is None:
                self.battery_text.set('Battery: unavailable (current firmware has no BLE battery service)')
            else:
                self.battery_text.set(f'Battery ~{battery}% (voltage estimate)' +
                                      (' · LOW' if battery <= 20 else ''))
            self.connection_text.set('Connected (preflight)')
            self.health_text.set(f'v4 device ready · mode {s["mode"]}')
            if self.capture_banner_head.get() in ('CONNECT DEVICE TO RECORD','RECORDING NOT STARTED'):
                self._set_capture_banner('READY TO RECORD',
                    'Enter details for the next recording on the left, then select Start recording.')
            self._start_prepared_pose()
            if self.reference_reconnect_pending and not self.reference_busy:
                self.root.after(200, self.reference_connect)
        elif label in ('disconnect', 'start_disconnect', 'close_disconnect'):
            self.connected = False
            self.connection_text.set('Disconnected')
            if label == 'start_disconnect' and self.pending_start:
                self.pending_start = False
                self._launch_capture()
            elif label == 'close_disconnect':
                self.root.destroy()
                return
        self.refresh_buttons()

    def tick(self):
        try:
            for _ in range(200):
                try:
                    event = self.events.get_nowait()
                except queue.Empty:
                    break
                self._handle_event(event)
            if self.reference_process is not None:
                now = time.monotonic()
                if self.reference_ready_deadline is not None and now >= self.reference_ready_deadline:
                    self.reference_ready_deadline = None
                    self._abort_paired_start('Reference readiness timed out')
                    self.reference_stop()
                if self.reference_stop_deadline is not None and now >= self.reference_stop_deadline:
                    self.reference_stop_deadline = None
                    self.reference_stop()
                if self.reference_started_monotonic is not None:
                    self.reference_elapsed.set(
                        f'{time.monotonic() - self.reference_started_monotonic:.1f} s' +
                        ('' if self.reference_paired else ' · 60 s max'))
            if self.process is not None:
                self.elapsed_text.set(f'{time.monotonic() - self.process_started:.1f} s (host)')
                code = self.process.poll()
                if code is not None:
                    control_pipe=getattr(self.process,'stdin',None)
                    if control_pipe is not None:
                        try:control_pipe.close()
                        except OSError:pass
                    result = read_result(self.prefix)
                    self.connection_text.set('Disconnected (receiver exited)')
                    if result:
                        self._render_result(result)
                        if result.get('integrity') == 'PASS':
                            self._finalize_calibration(result)
                    else:
                        self.record_text.set(f'Receiver exited ({code})')
                        self.integrity_text.set('FAIL / NO TERMINAL RESULT')
                        self.health_text.set(f'No .result.json; last log: {self.last_log[:130]}')
                    if self.capture_kind in TEST_SECONDS and self.test_guide is not None:
                        self._finalize_guided_test(result)
                    if self.capture_kind == 'trial':
                        if self._verified_terminal_result(result):
                            self.latest_saved_prefix=self.prefix
                            self._set_capture_banner('TRIAL SAVED',
                                f'{self.prefix.name} · Raw data and annotations saved; CRC + ACK integrity PASS.',
                                'success')
                            self.last_saved_text.set('Last saved: '+self.prefix.name)
                        else:
                            self._set_capture_banner('TRIAL NOT VERIFIED',
                                'Raw/metadata may exist, but terminal integrity did not pass. Inspect the saved result.',
                                'failure')
                    elif self._verified_terminal_result(result):
                        self._set_capture_banner('DEVICE TEST VERIFIED',
                            f'{self.capture_kind} · terminal CRC + ACK PASS.', 'success')
                    else:
                        self._set_capture_banner('DEVICE TEST NOT VERIFIED',
                            'Check the saved result and repeat this test if needed.', 'failure')
                    if self.capture_kind == 'trial' and result:
                        try:
                            annotation=read_metadata(self.prefix)
                            if annotation:
                                self.calibration_text.set('Trial details: '+
                                    trial_summary(annotation['details']))
                        except (ValueError,OSError) as exc:
                            self.calibration_text.set('Trial annotations unavailable: '+str(exc))
                    if self.capture_kind=='calibration' and self.calibration_plan and \
                            (not result or result.get('integrity')!='PASS'):
                        self.calibration_phase='retry'
                        self.calibration_retry_reason='CAPTURE FAILED — retry this same pose'
                        self.calibration_text.set('Capture not qualified; retry current position')
                    self.process = None
                    was_paired = self.reference_paired
                    if was_paired:
                        self._link_event('primary_finished', primary_integrity=(result or {}).get('integrity','NO_RESULT'))
                        if self.reference_process is not None:
                            self._schedule_reference_stop()
                            self._set_capture_banner('PRIMARY SAVED · FINISHING REFERENCE' if self._verified_terminal_result(result) else 'PRIMARY NOT VERIFIED · FINISHING REFERENCE',
                                'Primary integrity remains independent; waiting for reference report.')
                        else:
                            self._finish_paired_reference()
                    self.view_live = False
                    self._refresh_recent_trials()
                    if self.capture_kind == 'trial':
                        self.trial_details_text.set('Next trial: '+
                            trial_summary(self.next_trial_details))
                        # The CLI owns BLE during recording. Restore preflight
                        # for successive sets only after it has fully exited.
                        if not was_paired:
                            self.root.after(900,self.connect)
                    self.refresh_buttons()
            if self.calibration_plan:
                self._pose_clock()
            if self.test_guide is not None and self.capture_kind in TEST_SECONDS:
                self.test_guide.update_progress()
            if self.display_prefix is not None and time.monotonic() - self.last_plot_refresh > 0.30:
                self._update_preview()
                self.last_plot_refresh = time.monotonic()
        except Exception as exc:
            self.health_text.set(f'GUI preview/event error: {exc}')
        self.root.after(125, self.tick)

    def _finalize_guided_test(self,result):
        kind=self.capture_kind
        if kind not in TEST_SECONDS or self.test_guide is None:
            return
        if kind in MOTION_CUES:
            verdict=('Capture integrity PASS · review motion signals' if
                     result is not None and result.get('integrity')=='PASS' else
                     'Movement capture FAIL · review saved evidence')
        else:
            final=(result or {}).get('last_status') or {}
            passed=(result is not None and result.get('integrity')=='PASS'
                and result.get('test_disconnect_injected') is True
                and result.get('reconnections',0)>=1
                and self.test_disconnect_seen
                and final.get('mode')==5
                and final.get('produced')==final.get('acknowledged')
                and final.get('dropped_bytes')==0)
            verdict=('BLE replay PASS · same-session CRC and source ACK' if passed else
                     'BLE replay NOT QUALIFIED · inspect receiver result')
        self.test_guide.finish(result,verdict)
        self.record_text.set(verdict)

    def _update_preview(self):
        try:
            view = preview(self.display_prefix, live=self.view_live)
            if view is None:
                return
            self.view_snapshot = view
            self.plot_error = None
            self.received_text.set(f'{view["frames"]:,} frames · {view["bytes"]:,} bytes')
            if self.view_live:
                now = time.monotonic()
                if self.last_flow_at is not None and now > self.last_flow_at:
                    rate = max(0.0, (view['bytes'] - self.last_flow_bytes)
                               / (now - self.last_flow_at) / 13)
                    self.flow_text.set(f'~{rate:,.0f} frames/s delivered · unverified')
                self.last_flow_at, self.last_flow_bytes = now, view['bytes']
            else:
                self.flow_text.set('Saved trial · no live stream')
            self.timing_text.set(f'X-axis: {view["timing"]} (~{view["hz"]:.1f} Hz); '
                                 'not individual hardware timestamps')
            self.velocity_note.set('Δv PREVIEW · stationary first 0.5s / fixed orientation assumed · drift uncorrected'
                + (' · ' + view['velocity_warning'] if view['velocity_warning'] else ''))
            self.draw()
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            self.plot_error = str(exc)
            self.timing_text.set(f'Preview unavailable: {exc}')

    def refresh_buttons(self):
        active = self.process is not None
        ref_active = self.reference_process is not None
        busy = active or ref_active or self.pending_start or self.reference_busy or self.busy_ble
        selected = self._selected_reference()
        for btn in self.duration_buttons.values():
            btn.config(state='disabled' if busy else 'normal')
        self.duration_spin.config(state='normal' if not busy and self.duration_mode.get()=='timed' else 'disabled')
        self.primary_link_state.set('Recording' if active else 'Connecting…' if self.busy_ble else 'Connected' if self.connected else 'Disconnected')
        self.reference_link_label.config(text=('Recording' if ref_active and self.reference_started else
            'Connecting…' if self.reference_busy or ref_active else 'Connected' if self.reference_connected else 'Disconnected'))
        self.reference_menu.config(state='disabled' if busy or self.reference_connected or self.calibration_plan else 'normal')
        if self.workspace_mode == 'normal' and not busy and self.connected and selected and not self.reference_connected:
            if self.capture_banner_head.get() in ('READY TO RECORD', 'CONNECT DEVICE TO RECORD', 'REFERENCE NOT READY'):
                self._set_capture_banner('REFERENCE NOT READY', 'Connect the selected reference or select None.')
        elif self.workspace_mode == 'normal' and not busy and self.connected and (not selected or self.reference_connected):
            if self.capture_banner_head.get() == 'REFERENCE NOT READY':
                self._set_capture_banner('READY TO RECORD', 'Both selected sources ready; start recording.')
        self.b_reference_connect.config(state='normal' if selected and not self.reference_connected and not busy and not self.calibration_plan else 'disabled')
        self.b_reference_disconnect.config(state='normal' if self.reference_connected and not busy else 'disabled')
        self.b_reference_start.config(state='normal' if selected is REPONE and self.reference_connected
            and not busy and not self.export_busy and self.workspace_mode=='repone' else 'disabled')
        self.b_reference_stop.config(state='normal' if ref_active and not self.reference_paired
            and not self.reference_stopping else 'disabled')
        self.b_reference_report.config(state='normal' if self.reference_last_prefix and not ref_active else 'disabled')
        self.b_connect.config(state='normal' if not busy and not self.connected else 'disabled')
        self.b_disconnect.config(state='normal' if not busy and self.connected else 'disabled')
        self.b_connect.pack_forget(); self.b_disconnect.pack_forget()
        (self.b_disconnect if self.connected else self.b_connect).pack(side='left')
        self.b_reference_connect.pack_forget(); self.b_reference_disconnect.pack_forget()
        self.reference_link_label.pack_forget()
        if selected:
            self.reference_link_label.pack(side='left')
            (self.b_reference_disconnect if self.reference_connected else self.b_reference_connect).pack(side='left')
        test_window_active=(self.test_guide is not None and not self.test_guide.done)
        self.b_start.config(state='normal' if self.connected and not busy and
            (selected is None or self.reference_connected) and not self.export_busy and not test_window_active
            and self.workspace_mode=='normal' else 'disabled')
        can_run=(self.connected and not busy and not self.export_busy and not self.calibration_plan and not test_window_active)
        self.b_calibrate.config(state='normal' if can_run else 'disabled')
        self.b_diag_test.config(state='normal' if can_run else 'disabled')
        self.b_reference_diagnostic.config(state='normal' if not busy and not self.calibration_plan and not test_window_active else 'disabled')
        self._update_reference_panel()
        self.diag_mode_menu.config(state='disabled' if self.calibration_plan or active
                                   or test_window_active else 'normal')
        self.cal_mode_menu.config(state='disabled' if self.calibration_plan or active or
            test_window_active else 'normal')
        self.b_stop.config(state='normal' if active and self.has_started and not self.stop_requested else 'disabled')
        self.b_browse.config(state='disabled' if busy or self.export_busy else 'normal')
        self.b_open.config(state='disabled' if active or self.pending_start or
            self.calibration_plan or self.export_busy else 'normal')
        # The setup form is already showing in next mode: do not display an
        # apparently inert "Next trial" action beside it.
        if self.setup_mode == 'next':
            if self.b_next_details.winfo_manager():
                self.b_next_details.pack_forget()
        elif not self.b_next_details.winfo_manager():
            self.b_next_details.pack(side='left',padx=(0,5),before=self.b_edit_details)
        self.b_next_details.config(state='normal' if self.setup_mode=='saved' and not busy and not self.busy_ble and not self.export_busy
            and not test_window_active else 'disabled')
        self.b_edit_details.config(state='normal' if not busy and
            not self.busy_ble and not self.export_busy and not test_window_active and self._has_saved_trial() else 'disabled')
        self.b_save_details.config(state='normal' if self.setup_mode=='saved' and
            not busy and not self.busy_ble and
            not self.export_busy and self._has_saved_trial() else 'disabled')
        can_export=(not busy and not self.export_busy and not self.calibration_plan)
        self.b_export_selected.config(state='normal' if can_export and
            self.recent_list.curselection() else 'disabled')
        self.b_export_folder.config(state='normal' if can_export and
            self.recent_prefixes else 'disabled')

    def _calibration_mode_changed(self, *_):
        mode=TEST_MODES[self.calibration_mode.get()]
        self.test_description.set(TEST_DESCRIPTIONS[mode])
        if not self.calibration_plan and self.process is None:
            self.calibration_text.set('Selected: '+self.test_description.get())

    def close(self):
        if self.reference_process is not None:
            messagebox.showwarning('RepOne test active',
                'Stop the RepOne test and wait for the saved result before closing.')
            return
        if self.reference_busy:
            messagebox.showwarning('RepOne BLE operation',
                'Finish the RepOne connection operation before closing.')
            return
        if self.process is not None or self.pending_start:
            messagebox.showwarning('Recording active', 'Stop recording and wait for a terminal integrity result before closing.')
            return
        if self.reference_connected:
            self._reference_async(self._reference_disconnect(), 'close_disconnect')
            return
        if self.export_busy:
            messagebox.showwarning('Export active','Wait for the ZIP export to finish before closing.')
            return
        if self.busy_ble:
            messagebox.showwarning('BLE operation', 'Finish the connection operation before closing.')
            return
        if self.calibration_plan:
            self._clear_calibration_plan()
        if self.connected:
            self.pending_close = True
            self._async(self._disconnect(), 'close_disconnect')
        else:
            self.root.destroy()

    def _label(self, parent, text, var, column, width=24):
        f = tk.Frame(parent, bg=PANEL)
        f.grid(row=0, column=column, sticky='ew', padx=8, pady=5)
        tk.Label(f, text=text, fg=MUTED, bg=PANEL, anchor='w', font=('Helvetica', 10)).pack(anchor='w')
        tk.Label(f, textvariable=var, fg=TEXT, bg=PANEL, anchor='w',
                 font=('Helvetica', 12, 'bold'), width=width).pack(anchor='w')
        parent.grid_columnconfigure(column, weight=1)

    def _button(self, parent, text, action, accent=False):
        return ActionButton(parent, text, action, accent)

    @staticmethod
    def _scrollable_pane(panel):
        """Keep controls reachable on smaller Mac displays without popups."""
        scroll=tk.Scrollbar(panel,orient='vertical')
        scroll.pack(side='right',fill='y')
        canvas=tk.Canvas(panel,bg=PANEL,highlightthickness=0,borderwidth=0,
                         yscrollcommand=scroll.set)
        canvas.pack(side='left',fill='both',expand=True)
        scroll.config(command=canvas.yview)
        body=tk.Frame(canvas,bg=PANEL,padx=12,pady=11)
        win=canvas.create_window((0,0),window=body,anchor='nw')
        body.bind('<Configure>',lambda _event:canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>',lambda event:canvas.itemconfigure(win,width=event.width))
        return body,canvas

    def _layout(self):
        # Familiar three-pane desktop layout without Chromium/Electron. The
        # central plotting workspace remains the only resizable grid column.
        # Fit the actual logical desktop (e.g. 1280x800 Retina MacBook) and
        # let the two inspectors scroll instead of forcing off-screen windows.
        screen_w,screen_h=self.root.winfo_screenwidth(),self.root.winfo_screenheight()
        width=min(1360,max(960,screen_w-72))
        height=min(825,max(650,screen_h-94))
        self.root.geometry(f'{width}x{height}')
        self.root.minsize(960,630)
        shell=tk.Frame(self.root,bg=BG)
        shell.pack(fill='both',expand=True)

        toolbar=tk.Frame(shell,bg=HEADER,padx=14,pady=10)
        toolbar.pack(fill='x')
        brand=tk.Frame(toolbar,bg=HEADER)
        brand.pack(side='left',padx=(0,18))
        # Match the device splash: one wordmark, with LFT cyan and VBT yellow.
        wordmark=tk.Frame(brand,bg=HEADER)
        wordmark.pack(anchor='w')
        self.brand_lft_label=tk.Label(wordmark,text='LFT',fg=CYAN,bg=HEADER,
                 font=('Helvetica',16,'bold'))
        self.brand_lft_label.pack(side='left')
        self.brand_vbt_label=tk.Label(wordmark,text='VBT',fg=YELLOW,bg=HEADER,
                 font=('Helvetica',16,'bold'))
        self.brand_vbt_label.pack(side='left')
        tk.Label(brand,text='SENSOR CAPTURE',fg=MUTED,bg=HEADER,
                 font=('Helvetica',9)).pack(anchor='w')
        # Two purposeful rows: persistent device links, then workspaces.
        primary=tk.Frame(toolbar,bg=HEADER)
        primary.pack(side='left',padx=(0,14))
        tk.Label(primary,text='PRIMARY · M5StickS3',bg=HEADER,fg=MUTED,
                 font=('Helvetica',9,'bold')).pack(anchor='w')
        primary_actions=tk.Frame(primary,bg=HEADER)
        primary_actions.pack(anchor='w')
        tk.Label(primary_actions,textvariable=self.primary_link_state,bg=HEADER,fg=TEXT,
                 font=('Helvetica',10),width=12,anchor='w').pack(side='left')
        self.b_connect=self._button(primary_actions,'Connect',self.connect)
        self.b_disconnect=self._button(primary_actions,'Disconnect',self.disconnect)
        self.b_connect.pack(side='left')
        self.b_disconnect.pack(side='left')
        reference=tk.Frame(toolbar,bg=HEADER)
        reference.pack(side='left',fill='x',expand=True)
        tk.Label(reference,text='REFERENCE DEVICE · OPTIONAL',bg=HEADER,fg=MUTED,
                 font=('Helvetica',9,'bold')).pack(anchor='w')
        reference_actions=tk.Frame(reference,bg=HEADER)
        reference_actions.pack(anchor='w')
        self.reference_menu=tk.OptionMenu(reference_actions,self.reference_selection,
                                          'None',*REFERENCES,command=self._reference_selected)
        self.reference_menu.configure(bg=BUTTON_SECONDARY,fg=TEXT,activebackground=EDGE,
                                      font=('Helvetica',10),highlightthickness=0)
        self.reference_menu.pack(side='left',padx=(0,6))
        self.reference_link_label=tk.Label(reference_actions,bg=HEADER,fg=TEXT,
                                           font=('Helvetica',10),width=11,anchor='w')
        self.reference_link_label.pack(side='left')
        self.b_reference_connect=self._button(reference_actions,'Connect',self.reference_connect)
        self.b_reference_disconnect=self._button(reference_actions,'Disconnect',self.reference_disconnect)
        self.b_reference_connect.pack(side='left')
        self.b_reference_disconnect.pack(side='left')
        nav=tk.Frame(shell,bg=BG,padx=13,pady=5)
        nav.pack(fill='x')
        self.nav_buttons={}
        for key,label in (('normal','Normal set'),('recordings','Recordings'),
                          ('calibration','Calibration'),('diagnostics','Diagnostics / Tests')):
            action=self.open_trial if key=='recordings' else lambda target=key:self.show_workspace(target)
            btn=self._button(nav,label,action)
            btn.pack(side='left',padx=(0,7))
            self.nav_buttons[key]=btn
        self.b_open=self.nav_buttons['recordings']

        workspace=tk.Frame(shell,bg=BG)
        workspace.pack(fill='both',expand=True)
        workspace.grid_rowconfigure(0,weight=1)
        workspace.grid_columnconfigure(1,weight=1,minsize=360)
        self.left_panel=tk.Frame(workspace,bg=PANEL,width=285)
        self.left_panel.grid(row=0,column=0,sticky='nsew')
        self.left_panel.pack_propagate(False)
        self.center_panel=tk.Frame(workspace,bg=BG)
        self.center_panel.grid(row=0,column=1,sticky='nsew')
        self.right_panel=tk.Frame(workspace,bg=PANEL,width=308)
        self.right_panel.grid(row=0,column=2,sticky='nsew')
        self.right_panel.pack_propagate(False)

        # LEFT: capture labels, mounted device context, private dataset notes.
        left,self.left_scroll=self._scrollable_pane(self.left_panel)
        self.editor_heading=tk.StringVar(value='NEXT RECORDING · DETAILS')
        self.editor_hint=tk.StringVar(
            value='These details are saved with the recording when Start recording is pressed.')
        tk.Label(left,textvariable=self.editor_heading,bg=PANEL,fg=CYAN,
                 font=('Helvetica',12,'bold'),anchor='w').pack(fill='x')
        tk.Label(left,textvariable=self.editor_hint,bg=PANEL,fg=MUTED,
                 font=('Helvetica',9),anchor='w',wraplength=260,
                 justify='left').pack(fill='x',pady=(3,9))
        details=(
            ('exercise','EXERCISE',False),('load_kg','TOTAL LOAD · KG',False),
            ('repetitions','REPS (EDIT ACTUAL AFTER SET)',False),
            ('mount_position','MOUNT LOCATION',True),
            ('device_orientation','SCREEN ORIENTATION',True),
            ('reference_device','REFERENCE DEVICE · TRIAL LABEL',True),
            ('calibration_profile','CALIBRATION LABEL · METADATA ONLY',True),
        )
        self.editor_entries={}
        self.advanced_details=tk.Frame(left,bg=PANEL)
        def advanced_toggle():
            self.advanced_details_visible=not self.advanced_details_visible
            if self.advanced_details_visible:
                self.advanced_details.pack(fill='x',before=self.editor_notes_heading)
            else:
                self.advanced_details.pack_forget()
            self.b_advanced_details.config(text=('Hide details ▲' if
                                                   self.advanced_details_visible
                                                   else 'Additional details ▼'))
        self.advanced_details_visible=False
        for key,label,advanced in details:
            parent=self.advanced_details if advanced else left
            tk.Label(parent,text=label,bg=PANEL,fg=MUTED,anchor='w',
                     font=('Helvetica',9,'bold')).pack(fill='x',pady=(3,1))
            entry=tk.Entry(parent,textvariable=self.editor_vars[key],bg=INPUT_BG,
                           fg=TEXT,insertbackground=TEXT,relief='flat',
                           font=('Helvetica',11))
            entry.pack(fill='x',ipady=4)
            self.editor_entries[key]=entry
        self.b_advanced_details=self._button(left,'Additional details ▼',advanced_toggle)
        self.b_advanced_details.pack(fill='x',pady=(6,4))
        self.editor_notes_heading=tk.Label(left,text='NOTES · SLIP / UNUSUAL MOTION',
                 bg=PANEL,fg=MUTED,anchor='w',font=('Helvetica',9,'bold'))
        self.editor_notes_heading.pack(fill='x',pady=(7,1))
        self.editor_notes=tk.Text(left,width=31,height=2,bg=INPUT_BG,fg=TEXT,
                                  insertbackground=TEXT,relief='flat',
                                  font=('Helvetica',10),wrap='word')
        self.editor_notes.pack(fill='x')
        actions=tk.Frame(left,bg=PANEL)
        actions.pack(fill='x',pady=(8,4))
        self.b_next_details=self._button(actions,'Set up next recording',self.edit_next_trial)
        self.b_next_details.pack(side='left',padx=(0,5))
        self.b_edit_details=self._button(actions,'Edit selected trial',self.edit_saved_trial)
        self.b_edit_details.pack(side='left')
        self.b_save_details=self._button(left,'Save annotations',self.save_saved_details,True)
        self.b_save_details.pack(fill='x',pady=(4,4))
        tk.Label(left,textvariable=self.trial_details_text,bg=PANEL,fg=MUTED,
                 font=('Helvetica',9),wraplength=255,
                 justify='left',anchor='w').pack(fill='x')
        for key,var in self.editor_vars.items():
            value=self.next_trial_details.get(key)
            var.set('' if value is None else str(value))

        # CENTER: one clear signal workspace, status+recording controls stay
        # available even when both inspectors are collapsed.
        # The normal-set card plus three plots must remain accessible on
        # 1280x800-class Mac screens without forcing an oversized root window.
        center,self.center_scroll=self._scrollable_pane(self.center_panel)
        center.configure(bg=BG,padx=14,pady=12)
        self.center_scroll.configure(bg=BG,height=495)
        title_line=tk.Frame(center,bg=BG)
        title_line.pack(fill='x',pady=(0,9))
        self.graph_heading=tk.StringVar(value='Live signals')
        tk.Label(title_line,textvariable=self.graph_heading,fg=TEXT,bg=BG,
                 font=('Helvetica',15,'bold')).pack(side='left')
        self.graph_subheading=tk.StringVar(value='RAW · BMI270 six-axis')
        tk.Label(title_line,textvariable=self.graph_subheading,fg=MUTED,
                 bg=BG,font=('Helvetica',10)).pack(side='right')
        # Keep the primary task directly over live signals, visible even
        # when both sidebars are collapsed; separate metadata from recording.
        capture_card=tk.Frame(center,bg=PANEL,padx=12,pady=7)
        capture_card.pack(fill='x',pady=(0,6))
        self.capture_card=capture_card
        self.capture_banner_title=tk.Label(capture_card,textvariable=self.capture_banner_head,
            bg=PANEL,fg=CYAN,font=('Helvetica',15,'bold'),anchor='w')
        self.capture_banner_title.pack(fill='x')
        tk.Label(capture_card,textvariable=self.capture_banner_detail,bg=PANEL,fg=TEXT,
            font=('Helvetica',10),wraplength=450,justify='left',anchor='w').pack(fill='x',pady=(2,7))
        duration=tk.Frame(capture_card,bg=PANEL)
        duration.pack(fill='x',pady=(0,7))
        tk.Label(duration,text='Recording duration',bg=PANEL,fg=MUTED,
                 font=('Helvetica',10,'bold')).pack(anchor='w')
        choices=tk.Frame(duration,bg=PANEL)
        choices.pack(fill='x')
        self.duration_buttons={}
        for val,title in (('manual','Manual stop'),('timed','Timed')):
            btn=self._button(choices,title,lambda mode=val:self._select_duration(mode))
            btn.config(font=('Helvetica',11,'bold'),padx=10,pady=5)
            btn.pack(side='left',padx=(0,6))
            self.duration_buttons[val]=btn
        self.duration_fields=tk.Frame(choices,bg=PANEL)
        self.duration_spin=tk.Entry(self.duration_fields,textvariable=self.seconds,width=7,
                       font=('Helvetica',11),justify='center',bg=INPUT_BG,fg=TEXT,
                       disabledbackground=PANEL,disabledforeground=MUTED,
                       insertbackground=TEXT,relief='flat')
        self.duration_spin.pack(side='left',ipady=4,padx=(0,5))
        tk.Label(self.duration_fields,text='seconds',bg=PANEL,fg=TEXT,font=('Helvetica',10)).pack(side='left')
        self.duration_hint=tk.Label(duration,text='Records until Stop is pressed.',bg=PANEL,fg=MUTED,
                                    font=('Helvetica',10),anchor='w')
        self.duration_hint.pack(fill='x',pady=(4,0))
        record_actions=tk.Frame(capture_card,bg=PANEL)
        record_actions.pack(fill='x')
        record_actions.grid_columnconfigure(0,weight=1,uniform='capture_buttons')
        record_actions.grid_columnconfigure(1,weight=1,uniform='capture_buttons')
        self.b_start=self._button(record_actions,'Start recording',self.start,True)
        self.b_start.config(font=('Helvetica',14,'bold'),padx=13,pady=12)
        self.b_start.grid(row=0,column=0,sticky='ew',padx=(0,6))
        self.b_stop=self._button(record_actions,'Stop recording',self.stop,True)
        self.b_stop.config(font=('Helvetica',14,'bold'),padx=13,pady=12)
        self.b_stop.grid(row=0,column=1,sticky='ew',padx=(6,0))
        last=tk.Frame(capture_card,bg=PANEL)
        last.pack(fill='x',pady=(8,0))
        self.last_saved_text=tk.StringVar(value='No recording saved in this session')
        tk.Label(last,textvariable=self.last_saved_text,bg=PANEL,fg=MUTED,
                 font=('Helvetica',9),anchor='w').pack(side='left',fill='x',expand=True)
        self.b_view_last=self._button(last,'View saved',self.view_last_saved)
        self.b_view_last.pack(side='right')
        status=tk.Frame(center,bg=PANEL)
        self.capture_status=status
        status.pack(fill='x',pady=(0,10))
        self._label(status,'LINK',self.connection_text,0,12)
        self._label(status,'CAPTURE',self.record_text,1,14)
        self._label(status,'INTEGRITY',self.integrity_text,2,17)
        # RepOne diagnostics appear in this same center workspace, replacing
        # the M5 plots only while its dedicated tab is selected.
        self.reference_card=tk.Frame(center,bg=PANEL,padx=14,pady=13)
        tk.Label(self.reference_card,text='RepOne Tether · notification test',bg=PANEL,
                 fg=CYAN,font=('Helvetica',15,'bold'),anchor='w').pack(fill='x')
        tk.Label(self.reference_card,
                 text='Independent Bluetooth link · No RepOne needed for normal M5 recording',
                 fg=TEXT,bg=PANEL,font=('Helvetica',10),anchor='w',
                 wraplength=550,justify='left').pack(fill='x',pady=(4,12))
        self._button(self.reference_card,'Back to Diagnostics',lambda:self.show_workspace('diagnostics')).pack(anchor='w',pady=(0,7))
        for variable,size,bold in ((self.reference_state,11,False),
                                   (self.reference_capture_state,15,True),
                                   (self.reference_counts,12,False)):
            tk.Label(self.reference_card,textvariable=variable,bg=PANEL,
                     fg=YELLOW if bold else TEXT,font=('Helvetica',size,'bold' if bold else 'normal'),
                     anchor='w',wraplength=540,justify='left').pack(fill='x',pady=(3,8) if bold else (1,5))
        controls=tk.Frame(self.reference_card,bg=PANEL)
        controls.pack(fill='x',pady=(5,7))
        controls.grid_columnconfigure(0,weight=1,uniform='repone_controls')
        controls.grid_columnconfigure(1,weight=1,uniform='repone_controls')
        self.b_reference_start=self._button(controls,'Start RepOne test',self.reference_start,True)
        self.b_reference_start.config(font=('Helvetica',13,'bold'),padx=10,pady=11)
        self.b_reference_start.grid(row=0,column=0,sticky='ew',padx=(0,6))
        self.b_reference_stop=self._button(controls,'Stop RepOne test',self.reference_stop)
        self.b_reference_stop.config(font=('Helvetica',13,'bold'),padx=10,pady=11)
        self.b_reference_stop.grid(row=0,column=1,sticky='ew',padx=(6,0))
        tk.Label(self.reference_card,textvariable=self.reference_elapsed,bg=PANEL,
                 fg=MUTED,font=('Helvetica',10),anchor='w').pack(fill='x')
        tk.Label(self.reference_card,text='LIVE REPONE NOTIFICATIONS',bg=PANEL,fg=CYAN,
                 font=('Helvetica',11,'bold'),anchor='w').pack(fill='x',pady=(12,5))
        self.reference_log=tk.Text(self.reference_card,height=12,wrap='word',
                 bg=INPUT_BG,fg=TEXT,insertbackground=TEXT,relief='flat',
                 font=('Menlo',10),padx=9,pady=8,state='disabled')
        self.reference_log.pack(fill='both',expand=True)
        self._reference_set_lines('Connect RepOne, then Start test. Pull only when READY appears here.')
        self.b_reference_report=self._button(self.reference_card,'Show saved test report',
                                             self.show_reference_report)
        self.b_reference_report.pack(anchor='w',pady=(9,4))
        tk.Label(self.reference_card,textvariable=self.reference_result,bg=PANEL,fg=MUTED,
                 font=('Helvetica',9),anchor='w',wraplength=540,justify='left').pack(fill='x')
        self.reference_summary_frame=tk.Frame(center,bg=PANEL,padx=9,pady=7)
        tk.Label(self.reference_summary_frame,text='REFERENCE MEASUREMENTS · SUMMARY ONLY',bg=PANEL,
                 fg=CYAN,font=('Helvetica',10,'bold'),anchor='w').pack(fill='x')
        tk.Label(self.reference_summary_frame,textvariable=self.reference_display_state,bg=PANEL,
                 fg=TEXT,font=('Helvetica',10),anchor='w',wraplength=440,justify='left').pack(fill='x',pady=(2,5))
        results=tk.Frame(self.reference_summary_frame,bg=PANEL)
        results.pack(fill='x')
        self.reference_summary_text=tk.Text(results,height=4,width=20,wrap='none',bg=INPUT_BG,
            fg=TEXT,font=('Menlo',9),state='disabled',relief='flat',padx=5,pady=3)
        scroll_y=tk.Scrollbar(results,command=self.reference_summary_text.yview)
        scroll_y.pack(side='right',fill='y')
        scroll_x=tk.Scrollbar(results,orient='horizontal',command=self.reference_summary_text.xview)
        scroll_x.pack(side='bottom',fill='x')
        self.reference_summary_text.configure(yscrollcommand=scroll_y.set,xscrollcommand=scroll_x.set)
        self.reference_summary_text.pack(fill='x',expand=True)
        tk.Label(self.reference_summary_frame,text='Mean/peak m/s · ROM mm · TTP time to peak. Not a velocity trace.',
                 bg=PANEL,fg=MUTED,font=('Helvetica',9),anchor='w').pack(fill='x')
        self.graph_stack=tk.Frame(center,bg=BG)
        self.graph_stack.pack(fill='both',expand=True)
        for axis,title,subtitle in [
            ('a','ACCELEROMETER','RAW SIGNED COUNTS · X / Y / Z'),
            ('g','GYROSCOPE','RAW SIGNED COUNTS · X / Y / Z'),
            ('v','VELOCITY PREVIEW','SENSOR-RELATIVE / DRIFT-UNCORRECTED · X / Y / Z'),
        ]:
            section=tk.Frame(self.graph_stack,bg=PANEL,padx=9,pady=9)
            section.pack(fill='both',expand=True,pady=(0,7))
            tk.Label(section,text=title,bg=PANEL,fg=TEXT,
                     font=('Helvetica',10,'bold'),anchor='w').pack(fill='x')
            tk.Label(section,text=subtitle,bg=PANEL,fg=MUTED,
                     font=('Helvetica',9),anchor='w').pack(fill='x')
            plot=tk.Canvas(section,bg=PANEL,highlightthickness=0,height=70)
            plot.pack(fill='both',expand=True,pady=(4,0))
            plot.bind('<Configure>',lambda _event:self.draw())
            if axis=='a':self.acc_canvas=plot
            elif axis=='g':self.gyr_canvas=plot
            else:self.vel_canvas=plot
        self.velocity_note_label=tk.Label(center,textvariable=self.velocity_note,fg=YELLOW,bg=BG,
                 font=('Helvetica',10),wraplength=710,justify='left')
        self.velocity_note_label.pack(fill='x')

        # RIGHT: one purpose per workspace; no catch-all Inspector.
        right,self.right_scroll=self._scrollable_pane(self.right_panel)
        self.right_sections={}
        def section(key):
            frame=tk.Frame(right,bg=PANEL)
            self.right_sections[key]=frame
            return frame

        calib=section('calibration')
        tk.Label(calib,text='CALIBRATION',bg=PANEL,fg=CYAN,
                 font=('Helvetica',13,'bold'),anchor='w').pack(fill='x')
        tk.Label(calib,text='Choose a guided stationary calibration profile',
                 bg=PANEL,fg=MUTED,font=('Helvetica',10),
                 wraplength=290,justify='left').pack(fill='x',pady=(4,7))
        self.cal_mode_menu=tk.OptionMenu(calib,self.calibration_mode,
                                         'Basic Cal','Standard Cal','Extended Cal')
        self.cal_mode_menu.configure(bg=BUTTON_SECONDARY,fg=TEXT,
                                     activebackground=EDGE,font=('Helvetica',11),
                                     highlightthickness=0)
        self.cal_mode_menu.pack(fill='x')
        self.calibration_mode.trace_add('write',self._calibration_mode_changed)
        self.b_calibrate=self._button(calib,'Start selected calibration',self.select_test,True)
        self.b_calibrate.pack(fill='x',pady=(8,2))
        tk.Label(calib,textvariable=self.test_description,bg=PANEL,fg=MUTED,
                 font=('Helvetica',10),wraplength=290,justify='left').pack(fill='x')

        diagnostic=section('diagnostics')
        tk.Label(diagnostic,text='DIAGNOSTICS / TESTS',bg=PANEL,fg=CYAN,
                 font=('Helvetica',13,'bold'),anchor='w').pack(fill='x')
        tk.Label(diagnostic,text='Device validation tests, separate from normal sets',
                 bg=PANEL,fg=MUTED,font=('Helvetica',10),
                 wraplength=290,justify='left').pack(fill='x',pady=(4,8))
        self.diag_mode_menu=tk.OptionMenu(diagnostic,self.diagnostic_mode,
                           'Desk Test','Wall Test','BLE Replay Test')
        self.diag_mode_menu.configure(bg=BUTTON_SECONDARY,fg=TEXT,
                                     activebackground=EDGE,font=('Helvetica',11),
                                     highlightthickness=0)
        self.diag_mode_menu.pack(fill='x')
        self.b_diag_test=self._button(diagnostic,'Run selected diagnostic',self.select_test,True)
        self.b_diag_test.pack(fill='x',pady=(8,3))
        self.diagnostic_description=tk.StringVar(value=TEST_DESCRIPTIONS['desk'])
        self.diagnostic_mode.trace_add('write',lambda *_:
            self.diagnostic_description.set(TEST_DESCRIPTIONS[TEST_MODES[self.diagnostic_mode.get()]]))
        tk.Label(diagnostic,textvariable=self.diagnostic_description,bg=PANEL,fg=MUTED,
                 font=('Helvetica',10),wraplength=290,justify='left').pack(fill='x')

        tk.Frame(diagnostic,bg=EDGE,height=1).pack(fill='x',pady=(12,5))
        tk.Label(diagnostic,text='REFERENCE DIAGNOSTICS',bg=PANEL,fg=CYAN,font=('Helvetica',11,'bold')).pack(anchor='w')
        self.b_reference_diagnostic=self._button(diagnostic,'RepOne bulk test (experimental)',lambda:self.show_workspace('repone'))
        self.b_reference_diagnostic.pack(fill='x',pady=(4,5))
        reference=section('repone')
        tk.Label(reference,text='REPONE DIAGNOSTICS',bg=PANEL,fg=CYAN,
                 font=('Helvetica',12,'bold')).pack(anchor='w')
        for txt in (
            '1. Wake the Tether and keep RepOne Personal disconnected.',
            '2. Select RepOne Tether in the reference-device toolbar and connect.',
            '3. Select Start RepOne test. Wait until READY appears.',
            '4. Make 1–3 pulls of at least 13 cm and retract each time.',
            '5. Select Stop; the decoded report and raw notification file are saved locally.',
            'No RepOne-specific GATT writes or bulk ACK are sent.',
            'Bulk is decimated and presently unqualified: even a complete summary is NOT proof of raw delivery.',
            'This test is separate from M5 capture; no timing synchronization or multi-source ZIP yet.',
            'Automatic safety end at 60 seconds; repeat a test after reconnecting.',
        ):
            tk.Label(reference,text=txt,bg=PANEL,fg=TEXT,
                     font=('Helvetica',10),wraplength=280,anchor='w',
                     justify='left').pack(fill='x',pady=(7,2))

        recent=section('recordings')
        tk.Label(recent,text='SAVED RECORDINGS',bg=PANEL,fg=CYAN,
                 font=('Helvetica',13,'bold'),anchor='w').pack(fill='x')
        tk.Label(recent,text='Click a recording to open its graphs and details. Shift-click for M5 ZIP export.',
                 bg=PANEL,fg=TEXT,font=('Helvetica',10),
                 wraplength=290,justify='left').pack(fill='x',pady=(4,7))
        self.b_refresh_trials=self._button(recent,'Refresh recordings',self._refresh_recent_trials)
        self.b_refresh_trials.pack(fill='x',pady=(1,3))
        tk.Label(recent,textvariable=self.recent_count,bg=PANEL,fg=MUTED,
                 font=('Helvetica',10),anchor='w').pack(fill='x',pady=(3,4))
        browser=tk.Frame(recent,bg=PANEL)
        browser.pack(fill='both',expand=True)
        self.recent_list=tk.Listbox(browser,selectmode='extended',height=12,
                                    bg=INPUT_BG,fg=TEXT,selectbackground=INPUT_SELECT,
                                    selectforeground='white',highlightthickness=0,
                                    activestyle='none',font=('Menlo',11))
        scroll=tk.Scrollbar(browser,orient='vertical',command=self.recent_list.yview)
        self.recent_list.configure(yscrollcommand=scroll.set)
        self.recent_list.pack(side='left',fill='both',expand=True)
        scroll.pack(side='right',fill='y')
        self.recent_list.bind('<<ListboxSelect>>',self._on_recent_selection)
        self.b_export_selected=self._button(recent,'Export selected M5 ZIP',self.export_selected,True)
        self.b_export_selected.pack(fill='x',pady=(8,3))
        self.b_export_folder=self._button(recent,'Export all M5 recordings ZIP',self.export_folder)
        self.b_export_folder.pack(fill='x',pady=(0,3))
        tk.Label(recent,text='ZIP v1 exports M5 data only; reference sidecars stay local.',bg=PANEL,fg=MUTED,
                 font=('Helvetica',9),wraplength=280,justify='left',anchor='w').pack(fill='x',pady=(2,3))
        tk.Label(recent,textvariable=self.export_text,bg=PANEL,fg=MUTED,
                 font=('Helvetica',9),anchor='w',justify='left',
                 wraplength=290).pack(fill='x',pady=(1,5))
        tk.Frame(recent,bg=EDGE,height=1).pack(fill='x',pady=(7,5))
        tk.Label(recent,text='STORAGE',bg=PANEL,fg=CYAN,
                 font=('Helvetica',11,'bold'),anchor='w').pack(fill='x')
        self.b_browse=self._button(recent,'Choose recording folder',self.browse_output)
        self.b_browse.pack(fill='x',pady=(5,3))
        tk.Label(recent,textvariable=self.output_dir,bg=PANEL,fg=MUTED,
                 font=('Helvetica',9),wraplength=290,justify='left').pack(fill='x')

        tech=section('technical')
        self.b_technical=self._button(tech,'Show technical status ▼',self.toggle_technical)
        self.b_technical.pack(fill='x',pady=(10,5))
        self.technical_body=tk.Frame(tech,bg=PANEL)
        for label,var in [
            ('DEVICE',self.device_text),('BATTERY',self.battery_text),
            ('CHIP TEMPERATURE',self.temperature_text),('HOST ELAPSED',self.elapsed_text),
            ('RAW FILE',self.received_text),('DELIVERY',self.flow_text),
            ('SENSOR TIMING',self.timing_text),('CAL / DETAILS',self.calibration_text),
            ('RECEIVER STATUS',self.health_text),('TRIAL PATH',self.trial_text),
        ]:
            tk.Label(self.technical_body,text=label,bg=PANEL,fg=MUTED,anchor='w',
                     font=('Helvetica',8,'bold')).pack(fill='x',pady=(4,0))
            tk.Label(self.technical_body,textvariable=var,bg=PANEL,fg=TEXT,anchor='w',
                     wraplength=290,justify='left',font=('Helvetica',9)).pack(fill='x',pady=(0,1))
        self.recent_count.set('Recent recordings load after the window opens')
        self.editor_entries['reference_device'].config(state='readonly')
        self._render_reference_rows([], 'No reference selected')
        self._update_duration_entry()
        self.show_workspace('normal')
        self.refresh_buttons()

    def _select_duration(self, mode):
        self.duration_mode.set(mode)
        self._update_duration_entry()

    def _update_duration_entry(self):
        timed = self.duration_mode.get()=='timed'
        for mode,btn in self.duration_buttons.items():
            btn.accent = mode==self.duration_mode.get()
            btn._repaint()
        self.duration_spin.config(state='normal' if timed else 'disabled')
        if timed:
            self.duration_fields.pack(side='left')
        else:
            self.duration_fields.pack_forget()
        self.duration_hint.config(text='Stops automatically at the selected duration.' if timed else 'Records until Stop is pressed.')

    def toggle_technical(self):
        self.technical_open=not self.technical_open
        if self.technical_open:
            self.technical_body.pack(fill='x')
        else:
            self.technical_body.pack_forget()
        self.b_technical.config(text=('Hide technical status ▲' if self.technical_open
                                       else 'Show technical status ▼'))

    def show_workspace(self,mode):
        if mode not in ('normal','recordings','calibration','diagnostics','repone'):
            raise ValueError('Unknown workspace')
        if (self.process is not None or self.pending_start or self.busy_ble or
                self.reference_process is not None or self.reference_busy):
            if mode != self.workspace_mode:
                self.health_text.set('Finish the active recording or connection before switching modes')
                return False
        if self.calibration_plan and mode!='calibration':
            self.health_text.set('Finish or cancel the active calibration first')
            return False
        if self.test_guide is not None and not self.test_guide.done and mode!='diagnostics':
            self.health_text.set('Finish the diagnostic test before switching modes')
            return False
        if mode=='normal' and self.setup_mode=='saved':
            # Don't discard unsaved annotations by navigating to Normal set.
            if self._has_saved_trial():
                try:
                    saved=read_metadata(self.display_prefix)
                    actual=(saved['details'] if saved else blank_details())
                    if self._details_from_editor()!=actual:
                        if not messagebox.askyesno('Unsaved trial edits',
                                'Discard unsaved edits and return to the next set?'):
                            return False
                except (OSError,ValueError):
                    return False
            self._populate_editor(self.next_trial_details,'next')
            self._render_reference_rows([], 'Ready for next recording' if self.reference_connected else 'No reference recording active')
        self.workspace_mode=mode
        show_left=mode in ('normal','recordings')
        show_right=mode!='normal'
        self._set_sidebar('left',show_left)
        self._set_sidebar('right',show_right)
        for part in self.right_sections.values():
            part.pack_forget()
        if mode=='recordings':
            self.right_sections['recordings'].pack(fill='both',expand=True)
        elif mode=='calibration':
            self.right_sections['calibration'].pack(fill='x')
            self.right_sections['technical'].pack(fill='x')
        elif mode=='diagnostics':
            self.right_sections['diagnostics'].pack(fill='x')
            self.right_sections['technical'].pack(fill='x')
        elif mode=='repone':
            self.right_sections['repone'].pack(fill='x')
        if mode!='repone' and not self.capture_status.winfo_manager():
            # A hidden reference workspace must restore this packing anchor
            # before normal-mode places its Start/Stop card in front of it.
            self.capture_status.pack(fill='x',pady=(0,10))
        if mode=='normal':
            if not self.capture_card.winfo_manager():
                self.capture_card.pack(fill='x',pady=(0,6),before=self.capture_status)
            self.graph_heading.set('Live signals')
        else:
            self.capture_card.pack_forget()
            self.graph_heading.set('RepOne · live notification test' if mode=='repone'
                else 'Recorded signals' if mode=='recordings'
                else 'Sensor signals · '+mode.title())
        if mode == 'repone':
            self.capture_status.pack_forget()
            self.graph_stack.pack_forget()
            self.velocity_note_label.pack_forget()
            self.reference_card.pack(fill='both', expand=True, pady=(0,8))
            self.graph_subheading.set('REPONE · SUMMARY 0273 / BULK 0274')
        else:
            self.reference_card.pack_forget()
            if not self.capture_status.winfo_manager():
                self.capture_status.pack(fill='x',pady=(0,10),before=self.graph_stack)
            if not self.graph_stack.winfo_manager():
                self.graph_stack.pack(fill='both',expand=True)
            if not self.velocity_note_label.winfo_manager():
                self.velocity_note_label.pack(fill='x')
            self.graph_subheading.set('RAW · BMI270 six-axis')
        self._update_reference_panel()
        for key,btn in self.nav_buttons.items():
            btn.accent=(key==('diagnostics' if mode=='repone' else mode))
            btn._repaint()
        self.refresh_buttons()
        return True

    def view_last_saved(self):
        if self.latest_saved_prefix is None:
            self.health_text.set('No recording saved in this session yet')
            return
        if self.show_workspace('recordings'):
            self.show_trial(self.latest_saved_prefix)
            if self.latest_saved_prefix in self.recent_prefixes:
                i=self.recent_prefixes.index(self.latest_saved_prefix)
                self.recent_list.selection_clear(0,'end')
                self.recent_list.selection_set(i)
                self.recent_list.see(i)

    def draw(self):
        for canvas, axes in ((self.acc_canvas, slice(0, 3)),
                             (self.gyr_canvas, slice(3, 6)),
                             (self.vel_canvas, None)):
            w, h = max(250, canvas.winfo_width()), max(86, canvas.winfo_height())
            canvas.delete('all')
            left, right, top, bottom = 63, w - 16, 12, h - 26
            for row in range(5):
                yy = top + row * (bottom - top) / 4
                canvas.create_line(left, yy, right, yy, fill=EDGE, width=1)
            v = self.view_snapshot
            if not v or len(v['times']) < 2:
                canvas.create_text((left + right)/2, h/2, text='No samples to display',
                                   fill=MUTED, font=('Helvetica', 12))
                continue
            t = v['times']
            selected = v['series'][axes] if axes is not None else v['velocity']
            if selected is None:
                canvas.create_text((left+right)/2, h/2, text='Need initial calibration sample',
                                   fill=MUTED, font=('Helvetica', 11))
                continue
            all_values = [value for series in selected for value in series]
            lo, hi = min(all_values), max(all_values)
            margin = max(2.0, (hi - lo) * 0.12)
            lo, hi = lo - margin, hi + margin
            for val, y in ((hi, top), (lo, bottom)):
                canvas.create_text(57, y, text=(f'{val:.2f}' if axes is None else f'{val:.0f}'), fill=MUTED,
                                   anchor='e', font=('Helvetica', 9))
            t0, t1 = t[0], t[-1]
            span = max(0.001, t1 - t0)
            for color, values in zip(AXIS_COLORS, selected):
                coords = []
                for sec, val in zip(t, values):
                    coords.extend((left + (sec - t0) / span * (right - left),
                                   bottom - (val - lo) / (hi - lo) * (bottom - top)))
                if len(coords) >= 4:
                    canvas.create_line(*coords, fill=color, width=1.5)
            for frac in (0, 0.25, 0.5, 0.75, 1):
                x = left + (right - left) * frac
                canvas.create_text(x, h - 12, text=f'{t0 + span*frac:.1f}s',
                                   fill=MUTED, font=('Helvetica', 9))


def main():
    if sys.argv[1:2]==['--capture-receiver']:
        # A packaged GUI and its receiver share one executable. Dispatch
        # before creating a Tk root; this child remains the only BLE owner.
        from capture_fifo_v4 import main as receiver_main
        sys.argv=[sys.argv[0],*sys.argv[2:]]
        receiver_main()
        return
    if sys.argv[1:2]==['--repone-receiver']:
        from repone_reference import main as reference_main
        sys.argv=[sys.argv[0],*sys.argv[2:]]
        reference_main()
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--open', type=Path, help='preload saved .result.json, .fifo.bin or prefix')
    a = parser.parse_args()
    root = tk.Tk()
    app = Gui(root)
    if a.open:
        name = a.open.name
        prefix = (a.open.with_name(name[:-len('.result.json')])
                  if name.endswith('.result.json') else
                  a.open.with_name(name[:-len('.fifo.bin')])
                  if name.endswith('.fifo.bin') else a.open)
        # Permit AppKit to map the main window before a saved-file read can
        # trigger the same Documents privacy gate on first launch.
        root.after(600,lambda:app.show_trial(prefix))
    root.mainloop()


if __name__ == '__main__':
    main()
