"""One-click experimental exporter UI; no changes to installed interactive player."""
from pathlib import Path
import re, shutil, subprocess, tempfile, time, os, threading, queue, stat
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from export_pipeline import ExportSpec

class Cancelled(Exception): pass

def parse_time(value):
    s=value.strip()
    if not re.fullmatch(r'\d+(?::\d{1,2}){0,2}(?:\.\d{1,3})?',s):
        raise ValueError('Use seconds or HH:MM:SS.mmm (e.g. 1:16.308).')
    parts=s.split(':'); sec,_,frac=parts[-1].partition('.')
    if len(parts)>1 and int(sec)>=60 or len(parts)>2 and int(parts[-2])>=60:
        raise ValueError('Minutes and seconds within a timestamp must be below 60.')
    total=0
    for v in parts[:-1]:total=total*60+int(v)
    return (total*60+int(sec))*1000+int(frac.ljust(3,'0') or '0')

def format_time(ms):
    h,rem=divmod(ms,3600000);m,rem=divmod(rem,60000);s,f=divmod(rem,1000)
    return f'{h}:{m:02}:{s:02}.{f:03}'

def make_spec(start,end,width,height,fps,quality,duration):
    spec=ExportSpec(parse_time(start),parse_time(end),int(width),int(height),int(fps),quality)
    if spec.end_ms>duration:raise ValueError('End exceeds the prepared recording duration.')
    if spec.width<640 or spec.height<480 or spec.width%2 or spec.height%2:
        raise ValueError('Use even canvas dimensions, at least 640 × 480.')
    return spec

def discover_ffmpeg(root):
    for folder in (root,root/'ffmpeg',root/'ffmpeg/bin',root/'app',root/'app/bin',root/'bin',root/'tools',root/'tools/ffmpeg/bin'):
        p=folder/'ffmpeg.exe'
        if p.is_file():return str(p)
    return shutil.which('ffmpeg') or ''

def verify_ffmpeg(path):
    if not path:raise ValueError('FFmpeg is required. Select ffmpeg.exe from an existing installation.')
    p=Path(path).resolve()
    if not p.is_file():raise ValueError('FFmpeg executable not found.')
    res=subprocess.run([str(p),'-hide_banner','-encoders'],capture_output=True,text=True,timeout=15,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if res.returncode or not all(re.search(r'\b'+codec+r'\b',res.stdout) for codec in ('libx264','aac')):raise ValueError('FFmpeg must provide both libx264 video and AAC audio encoding. Use the bundled encoder.')
    return str(p)

def output_identity(path):
    """Identify the exact ordinary file the user approved; missing is distinct."""
    try:s=Path(path).lstat()
    except FileNotFoundError:return None
    if not stat.S_ISREG(s.st_mode) or getattr(s,'st_file_attributes',0)&0x400:
        raise ValueError('Choose an ordinary MP4 file, not a directory or linked file.')
    return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)


def output_path(value):
    if not value.strip():raise ValueError('Choose an MP4 filename.')
    path=Path(value.strip()).expanduser()
    if not path.suffix:path=path.with_suffix('.mp4')
    if path.suffix.lower()!='.mp4':raise ValueError('The video filename must end in .mp4.')
    # Resolve the directory, not the final filename (which might be a link).
    return path.parent.resolve()/path.name


def confirm_output(path,ask):
    identity=output_identity(path)
    if identity is not None and not ask(path):raise Cancelled()
    return identity


def ask_request(root,rpv,duration,app_root,ffmpeg='',layout=None,preferences=None):
    w=tk.Toplevel(root);w.title('Offline RPV Player — Export MP4');w.resizable(False,False)
    f=ttk.Frame(w,padding=18);f.pack(fill='both',expand=True);f.columnconfigure(1,weight=1)
    ttk.Label(f,text='Native MP4 export',font=('Segoe UI',15,'bold')).grid(row=0,column=0,columnspan=3,sticky='w')
    ttk.Label(f,text=f'{rpv.name}\nPrepared duration: {format_time(duration)}',wraplength=560).grid(row=1,column=0,columnspan=3,sticky='w',pady=(4,12))
    vars={k:tk.StringVar(w,v) for k,v in dict(start='0',end=format_time(min(duration,30000)),width='1920',height='1080',fps='30',quality='extra-sharp',output=str(rpv.with_name(rpv.stem+' - export.mp4')),ffmpeg=ffmpeg or discover_ffmpeg(app_root)).items()}
    if preferences:
        for key in ('width','height','fps','quality'):
            if key in preferences:vars[key].set(preferences[key])
        if preferences.get('folder'):vars['output'].set(str(Path(preferences['folder'])/(rpv.stem+' - export.mp4')))
    if layout is not None:
        start=layout.position if layout.position<duration else max(0,duration-30000)
        for k,v in dict(start=format_time(start),end=format_time(min(duration,start+30000)),width=str(layout.canvas[0]),height=str(layout.canvas[1])).items():vars[k].set(v)
    def browse_output():
        p=filedialog.asksaveasfilename(parent=w,defaultextension='.mp4',filetypes=[('MP4 video','*.mp4')],initialdir=str(Path(vars['output'].get()).expanduser().parent),initialfile=Path(vars['output'].get()).name,confirmoverwrite=False)
        if p:vars['output'].set(p)
    def browse_encoder():
        p=filedialog.askopenfilename(parent=w,title='Locate FFmpeg',filetypes=[('FFmpeg executable','ffmpeg.exe'),('Executables','*.exe')])
        if p:vars['ffmpeg'].set(p)
    for row,(k,label) in enumerate([('start','Start'),('end','End'),('width','Canvas width'),('height','Canvas height'),('fps','Frames per second'),('quality','Quality'),('output','Save MP4 to'),('ffmpeg','FFmpeg executable')],2):
        ttk.Label(f,text=label).grid(row=row,column=0,sticky='w',pady=4,padx=(0,12))
        opts={'fps':['15','25','30','50','60'],'quality':['standard','sharp','extra-sharp','full-color']}.get(k)
        widget=ttk.Combobox(f,textvariable=vars[k],values=opts,state='readonly',width=42) if opts else ttk.Entry(f,textvariable=vars[k],width=45)
        if layout is not None and k in ('width','height'):widget.config(state='readonly')
        widget.grid(row=row,column=1,sticky='ew',pady=4)
        if k in ('output','ffmpeg'):ttk.Button(f,text='Browse…',command=browse_output if k=='output' else browse_encoder).grid(row=row,column=2,padx=(6,0))
    ttk.Button(f,text='Entire recording',command=lambda:(vars['start'].set('0'),vars['end'].set(format_time(duration)))).grid(row=10,column=1,sticky='w',pady=4)
    ttk.Label(f,text=('Uses your current canvas and gameplay viewport, with supported current gumps. Odd canvas sizes are padded by one pixel. Late start requires preroll. Native game audio included.' if layout is not None else 'Native video and game audio export. Uses a fresh default layout, not your live gump positions. A late start still requires preroll. Keep the renderer window open.'),wraplength=550).grid(row=11,column=0,columnspan=3,sticky='w',pady=(10,12))
    ttk.Label(f,text='Full-color: preserves 4:4:4 color detail; some players and hardware decoders may not support it. Extra Sharp remains the compatible default.',wraplength=550).grid(row=12,column=0,columnspan=3,sticky='w',pady=(0,10))
    answer=[]
    def submit():
        try:
            v={k:x.get() for k,x in vars.items()}; spec=make_spec(v['start'],v['end'],v['width'],v['height'],v['fps'],v['quality'],duration)
            output=output_path(v['output'])
            approved=confirm_output(output,lambda p:messagebox.askyesno('Confirm Save As',f'{p.name} already exists.\nDo you want to replace it?\n\nFolder: {p.parent}',parent=w,default=messagebox.NO,icon=messagebox.WARNING))
            encoder=verify_ffmpeg(v['ffmpeg']);answer.append((spec,output,encoder,approved));w.destroy()
        except Cancelled:return # No leaves the settings dialog open.
        except Exception as ex:messagebox.showerror('Invalid export settings',str(ex),parent=w)
    buttons=ttk.Frame(f);buttons.grid(row=13,column=0,columnspan=3,sticky='e');ttk.Button(buttons,text='Cancel',command=w.destroy).pack(side='left',padx=5);ttk.Button(buttons,text='Export MP4',command=submit).pack(side='left')
    w.protocol('WM_DELETE_WINDOW',w.destroy);w.grab_set();w.lift();w.focus_force();root.wait_window(w)
    return answer[0] if answer else None

def progress_run(root,worker):
    w=tk.Toplevel(root);w.title('MP4 export — progress');w.resizable(False,False)
    f=ttk.Frame(w,padding=18);f.pack(fill='both',expand=True)
    status=tk.StringVar(w,'Preparing recording…');detail=tk.StringVar(w,'');bar=ttk.Progressbar(f,length=490,mode='indeterminate');bar.start(12)
    ttk.Label(f,textvariable=status,wraplength=530,font=('Segoe UI',11)).pack(anchor='w',pady=(0,12));bar.pack(fill='x');ttk.Label(f,textvariable=detail,wraplength=530).pack(anchor='w',pady=8)
    cancel=threading.Event();updates=queue.Queue();outcome=[];finished=tk.BooleanVar(root,False)
    def stop():
        cancel.set();button.config(state='disabled');status.set('Cancellation requested…');detail.set('Preparation or compilation may need to return before stopping safely.')
    button=ttk.Button(f,text='Cancel',command=stop);button.pack(anchor='e');w.protocol('WM_DELETE_WINDOW',stop)
    def run():
        try:updates.put(('done',worker(lambda s:updates.put(('status',s)),lambda p:updates.put(('progress',p)),cancel)))
        except Cancelled:updates.put(('cancelled',None))
        except Exception:
            import traceback;updates.put(('error',traceback.format_exc()))
    def poll():
        while True:
            try:k,v=updates.get_nowait()
            except queue.Empty:break
            if k=='status' and not cancel.is_set():status.set(v)
            elif k=='progress' and not cancel.is_set():
                bar.stop();bar.config(mode='determinate',maximum=100,value=v['percent']);status.set(v['status']);detail.set(v['detail'])
            elif k in ('done','cancelled','error'):
                outcome.append((k,v));w.destroy();finished.set(True);return
        root.after(100,poll)
    # Paint and raise the cancelable progress dialog before launching the worker.
    w.attributes('-topmost',True);w.deiconify();w.lift();w.update_idletasks()
    threading.Thread(target=run,daemon=True).start();root.after(100,poll);root.wait_variable(finished)
    return outcome[0]
