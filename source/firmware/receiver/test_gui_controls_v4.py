"""Mac Tk smoke check for clickable-state and high-contrast controls."""
import tkinter as tk
from capture_gui_v4 import ActionButton, BUTTON_DISABLED, BUTTON_DISABLED_TEXT, BG

root = tk.Tk()
root.withdraw()
clicked = []
b = ActionButton(root, 'Record', lambda: clicked.append(True), accent=True)
b._activate(None)
assert clicked == [True] and b.cget('bg') != BUTTON_DISABLED
b.configure(state='disabled')
assert b.cget('bg') == BUTTON_DISABLED and b.cget('fg') == BUTTON_DISABLED_TEXT
b._activate(None)
assert clicked == [True], 'Disabled controls must not invoke actions'
b.configure(state='normal')
assert b.cget('fg') == BG
b._activate(None)
assert len(clicked) == 2
root.destroy()
print('Mac GUI high-contrast active/disabled controls and click suppression PASS')
