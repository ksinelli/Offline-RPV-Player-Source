"""Local companion transport controls for the experimental native RPV renderer.

All world mutations occur on the ClassicUO game thread, never in this process.
The slider commits on release, so dragging cannot queue hundreds of expensive seeks.
"""
import json
import os
from pathlib import Path
import time

class CommandChannel:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.sequence = 0
    def send(self, cmd):
        if cmd not in {'toggle','pause','restart','fit','open_backpack','open_paperdoll'}:
            if not cmd.startswith('seek ') or not cmd[5:].isdigit():
                raise ValueError('Invalid playback command')
        self.sequence += 1
        target = self.folder / f'cmd_{self.sequence:012d}.txt'
        temp = target.with_suffix('.tmp')
        temp.write_text(cmd, encoding='utf-8')
        os.replace(temp,target)
    def read(self):
        candidates = []
        for name in ('status_0.json', 'status_1.json'):
            try:
                value = json.loads((self.folder/name).read_text(encoding='utf-8'))
                if isinstance(value, dict) and isinstance(value.get('sequence'), int) and all(k in value for k in ('start','end','position','playing','failed','xyz')):
                    candidates.append(value)
            except (OSError, ValueError):
                pass
        return max(candidates, key=lambda v: v['sequence'], default=None)

def parse_timestamp(value):
    import re
    match=re.fullmatch(r'(\d{1,5}):([0-5]\d)(?:\.(\d{1,3}))?',value.strip())
    if not match: raise ValueError('Use mm:ss or mm:ss.mmm')
    minutes,seconds,fraction=match.groups()
    return int(minutes)*60000+int(seconds)*1000+int((fraction or '').ljust(3,'0'))

def run_controls(folder, child, title, duration):
    import tkinter as tk
    from tkinter import ttk
    channel=CommandChannel(folder)
    window=tk.Tk(); window.title(title + ' — Offline RPV Player')
    window.geometry('960x320+24+50'); window.minsize(850,320)
    window.attributes('-topmost', True)
    body=ttk.Frame(window,padding=10);body.pack(fill='both',expand=True)
    status=tk.StringVar(value='Waiting for ClassicUO…'); pos=tk.DoubleVar(value=0)
    def send(cmd):
        try:
            channel.send(cmd)
            return True
        except OSError as exc:
            status.set(f'Control temporarily unavailable: {exc}. Please retry.')
            return False
    row=ttk.Frame(body);row.pack(fill='x')
    play=ttk.Button(row,text='Play',command=lambda:send('toggle'));play.pack(side='left')
    ttk.Button(row,text='Restart',command=lambda:send('restart')).pack(side='left',padx=5)
    ttk.Button(row,text='Fit viewport',command=lambda:send('fit')).pack(side='left')
    ttk.Button(row,text='Backpack',command=lambda:send('open_backpack')).pack(side='left',padx=5)
    ttk.Button(row,text='Paperdoll',command=lambda:send('open_paperdoll')).pack(side='left')
    top=tk.BooleanVar(value=True)
    ttk.Checkbutton(row,text='Keep on top',variable=top,command=lambda:window.attributes('-topmost',top.get())).pack(side='right')
    label=ttk.Label(body,textvariable=status);label.pack(anchor='w',pady=(8,2))
    verification=tk.StringVar(value='Acknowledged movement preview; XY and elevation remain provisional.')
    ttk.Label(body,textvariable=verification).pack(anchor='w',pady=(2,4))
    telemetry=tk.StringVar(value='Native feature counters: waiting')
    ttk.Label(body,textvariable=telemetry).pack(anchor='w',pady=(1,4))
    inventory_status=tk.StringVar(value='Mounted gait: recorded remote flags; local fast-cadence hypothesis.')
    ttk.Label(body,textvariable=inventory_status).pack(anchor='w',pady=(1,4))
    scale=ttk.Scale(body,from_=0,to=duration,variable=pos,orient='horizontal');scale.pack(fill='x')
    jump=ttk.Frame(body);jump.pack(fill='x',pady=(6,0))
    ttk.Label(jump,text='Go to (mm:ss or mm:ss.mmm):').pack(side='left')
    entry=ttk.Entry(jump,width=15);entry.pack(side='left',padx=4)
    def go(event=None):
        try:
            target=parse_timestamp(entry.get())
            if not int(scale.cget('from')) <= target <= int(scale.cget('to')):
                raise ValueError('Time outside recording')
        except (ValueError,OverflowError):
            status.set('Enter a valid time within the recording.');return
        if send('pause'):send(f'seek {target}')
    ttk.Button(jump,text='Go',command=go).pack(side='left')
    entry.bind('<Return>',go)
    drag=False; pending_until=0.0
    def begin(event):
        nonlocal drag
        drag=True
        send('pause')
    def end(event):
        nonlocal drag,pending_until
        drag=False;pending_until=time.monotonic()+1
        value=round(pos.get());send(f'seek {value}')
    scale.bind('<ButtonPress-1>',begin)
    scale.bind('<ButtonRelease-1>',end)
    # Key-based seek when focused; no repeating seek during a drag.
    scale.bind('<KeyRelease>',lambda e:send(f'seek {round(pos.get())}') if e.keysym in ('Left','Right','Home','End','Up','Down') else None)
    def stamp(ms):return f'{ms//60000:02d}:{(ms//1000)%60:02d}.{ms%1000:03d}'
    last_sequence = -1
    last_update = time.monotonic()
    def poll():
        nonlocal last_sequence, last_update
        if child.poll() is not None:window.destroy();return
        state=channel.read()
        if state and state['sequence'] > last_sequence:
            last_sequence = state['sequence']; last_update = time.monotonic()
            if 'dispatch' in state and 'api_calls' in state:
                telemetry.set('API returns / triggers: '+ ' | '.join(f'{k} {state["api_calls"][k]}/{v}' for k,v in state['dispatch'].items()) + (' | DISABLED: '+', '.join(k for k,v in state['disabled'].items() if v) if any(state['disabled'].values()) else ''))
            start,endms,p=state['start'],state['end'],state['position']
            scale.configure(from_=start,to=endms)
            if not drag and time.monotonic()>pending_until:pos.set(p)
            play.configure(text='Pause' if state['playing'] else 'Play again' if p>=endms else 'Play')
            status.set(f'{stamp(round(pos.get()) if drag else p)} / {stamp(endms)}   |   '+('Error — see log' if state['failed'] else 'Playing' if state['playing'] else 'Paused')+'   |   XYZ '+state['xyz'])
        elif time.monotonic() - last_update > 3:
            status.set("Waiting for fresh playback status… F8 remains available.")
        window.after(100,poll)
    # Closing controls must not kill the renderer; minimize instead.
    result = 'exit'
    def open_next():
        nonlocal result
        result = 'open'; window.destroy()
    ttk.Button(row,text='Open another RPV',command=open_next).pack(side='left',padx=5)
    ttk.Button(row,text='Close player',command=window.destroy).pack(side='right',padx=5)
    window.protocol('WM_DELETE_WINDOW',window.iconify)
    window.after(100,poll);window.mainloop()
    return result
