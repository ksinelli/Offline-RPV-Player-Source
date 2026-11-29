"""Native-only home screen. Does not call the installed legacy export UI."""
from pathlib import Path
import json, os
import tkinter as tk
from tkinter import ttk, filedialog, messagebox


def load_recents(path):
    try:
        rows=json.loads(Path(path).read_text(encoding='utf-8'))
        if not isinstance(rows,list):return []
        return list(dict.fromkeys(x for x in rows if isinstance(x,str) and Path(x).is_file() and Path(x).suffix.lower()=='.rpv'))[:12]
    except (OSError,ValueError,TypeError):return []


def remember_recent(path,rpv):
    path=Path(path); value=str(Path(rpv).resolve())
    rows=[value]+[x for x in load_recents(path) if os.path.normcase(x)!=os.path.normcase(value)]
    tmp=path.with_suffix('.tmp')
    try:
        tmp.write_text(json.dumps(rows[:12],indent=2),encoding='utf-8');tmp.replace(path)
    except OSError:pass


def choose_action(root,installed,recents_path):
    """Return (play/export/assets/quit, optional RPV). No renderer launched here."""
    window=tk.Toplevel(root);window.title('Offline RPV Player');window.resizable(True,False)
    frame=ttk.Frame(window,padding=18);frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='Offline RPV Player',font=('Segoe UI',18,'bold')).pack(anchor='w')
    ttk.Label(frame,text='Play or export Razor Packet Videos offline.',padding=(0,3,0,12)).pack(anchor='w')
    result=[]
    def finish(action,path=None):
        result.append((action,path));window.destroy()
    def browse(action):
        folder=Path(installed.get('last_folder') or Path.home())
        if not folder.is_dir():folder=Path.home()
        p=filedialog.askopenfilename(parent=window,title='Open RPV' if action=='play' else 'Choose RPV to export',initialdir=str(folder),filetypes=[('Razor Packet Video','*.rpv *.RPV'),('All files','*.*')])
        if p:finish(action,Path(p))
    actions=ttk.Frame(frame);actions.pack(fill='x',pady=(0,12))
    ttk.Button(actions,text='Open RPV',command=lambda:browse('play')).pack(side='left',fill='x',expand=True,padx=(0,5))
    ttk.Button(actions,text='Export MP4',command=lambda:browse('export')).pack(side='left',fill='x',expand=True,padx=(5,0))
    ttk.Label(frame,text='Recent recordings').pack(anchor='w')
    rows=load_recents(recents_path); lst=tk.Listbox(frame,height=6,width=76,exportselection=False)
    for item in rows:lst.insert('end',Path(item).name)
    lst.pack(fill='x',pady=5)
    def recent(action):
        selection=lst.curselection()
        if selection:finish(action,Path(rows[selection[0]]))
    lst.bind('<Double-Button-1>',lambda _:recent('play'))
    recent_buttons=ttk.Frame(frame);recent_buttons.pack(fill='x',pady=(0,12))
    for text,action in [('Play selected','play'),('Export selected','export')]:
        ttk.Button(recent_buttons,text=text,command=lambda a=action:recent(a)).pack(side='left',padx=(0,5))
    ttk.Separator(frame).pack(fill='x',pady=(0,10))
    ttk.Label(frame,text='Game assets: '+str(installed.get('asset_dir') or 'Not selected'),wraplength=550).pack(anchor='w')
    ttk.Button(frame,text='Change game assets…',command=lambda:finish('assets')).pack(anchor='w',pady=6)
    ttk.Label(frame,text='Direct export uses a fresh default layout. Open the viewer first to export its current viewport.',wraplength=550).pack(anchor='w',pady=(5,0))
    window.protocol('WM_DELETE_WINDOW',lambda:finish('quit'));window.lift();window.focus_force();root.wait_window(window)
    return result[0] if result else ('quit',None)
