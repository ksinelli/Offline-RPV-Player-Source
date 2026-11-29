"""Installed RPV player shell. Uses the validated v149 preparation and renderer."""
import hashlib,json,os,queue,subprocess,sys,tempfile,threading,traceback,time,uuid,re,shutil,stat
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime
APP=Path(__file__).resolve().parent
ROOT=APP.parent
sys.path[:0]=[str(APP),str(APP/'source')]
import tkinter as tk
from tkinter import filedialog,messagebox,ttk
import Open_RPV_v149 as legacy
from external_dotnet import dotnet_host, require_dotnet

def digest(p):
    with open(p,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))

def poison_protocol(info, parsed):
    """Select a legacy poison hypothesis from wire evidence, never file date.

    0x04 can also mean flying in newer clients. Do not reinterpret it when
    explicit health-bar or modern world-entity packets are present. Absence
    alone is not sufficient: require repeated old world and mobile packets.
    """
    if not info.get('md5_valid') or not parsed.get('complete') or parsed.get('error'):
        raise ValueError('Cannot classify an invalid or incomplete packet stream.')
    raw=info['raw']; counts={}; positive=0; samples=0
    offsets={0x20:10,0x77:15,0x78:17}
    for event in parsed['events']:
        pos=event['raw_offset'];op=raw[pos];counts[op]=counts.get(op,0)+1
        off=offsets.get(op)
        if off is not None and event['packet_size']>off:
            samples+=1;positive+=bool(raw[pos+off]&4)
    explicit=counts.get(0x17,0)+counts.get(0x16,0)
    modern=counts.get(0xf3,0)
    old_items=counts.get(0x1a,0)
    if explicit:mode='explicit_status';reason='Separate health-bar status packets present; legacy bit not forced.'
    elif modern:mode='ambiguous_modern';reason='Modern world-entity packets present; 0x04 could mean flying.'
    elif old_items>=10 and samples>=10:mode='legacy_probable';reason='Repeated legacy world-item and mobile packets; no separate health-bar or modern world-entity packets.'
    else:mode='unknown';reason='Insufficient legacy protocol evidence; 0x04 not forced.'
    return dict(mode=mode,reason=reason,legacy_poison=mode=='legacy_probable',legacy_world_items=old_items,modern_world_items=modern,explicit_status_packets=explicit,mobile_flag_samples=samples,positive_flag_samples=positive)

def recording_details(path,expected_sha=None):
    from rpv_inspector import inspect,parse_events
    before=digest(path)
    if expected_sha is not None and before!=expected_sha:raise ValueError('Original RPV changed after preparation.')
    info=inspect(path);parsed=parse_events(info)
    status=poison_protocol(info,parsed)
    if digest(path)!=before:raise ValueError('Original RPV changed during inspection.')
    return dict(recording_sha256=before,player_name=info['player'],shard=info['shard'],date_utc=info['date_utc'],storage_version=info['format_version'],duration_ms=info['duration_ms'],declared_duration_ms=info['declared_duration_ms'],packet_count=len(parsed['events']),container_update_size=info.get('container_update_size'),clock_recovery=bool(info.get('timing_recovery')),poison_protocol=status)

def corrected_report(path,report):
    details=recording_details(path,report['recording_sha256'])
    if details['packet_count']!=report['packet_count'] or details['duration_ms']!=report['duration_ms']:raise ValueError('Prepared recording timeline mismatch.')
    # Re-evaluate cached reports too. Do not rewrite or invalidate prepared files.
    return dict(report,legacy_poison=details['poison_protocol']['legacy_poison'],poison_protocol=details['poison_protocol'])

def detail_text(d):
    t=d['duration_ms']//1000;status=d['poison_protocol']
    return '\n'.join([f"Character: {d['player_name']}",f"Shard: {d['shard']}",f"Recorded (UTC): {d['date_utc']}",f"Duration: {t//60}:{t%60:02d}",f"RPV storage version: {d['storage_version']}",f"Packets: {d['packet_count']:,}",f"Clock recovery: {'Yes' if d['clock_recovery'] else 'No'}",'',f"Poison protocol: {status['mode']}",status['reason'],f"Positive 0x04 observations: {status['positive_flag_samples']:,} / {status['mobile_flag_samples']:,}",f"Explicit status packets: {status['explicit_status_packets']:,}",f"Legacy world-item packets: {status['legacy_world_items']:,}",f"Modern world-entity packets: {status['modern_world_items']:,}", '', 'Recording SHA-256: '+d['recording_sha256']])

def show_recording_details(parent,path):
    # Inspect in a worker so lengthy recordings do not freeze the home screen.
    win=tk.Toplevel(parent);win.title('Recording details');win.geometry('640x440');win.transient(parent)
    frame=ttk.Frame(win,padding=12);frame.pack(fill='both',expand=True)
    ttk.Label(frame,text=path.name,wraplength=580,font=('Segoe UI',11,'bold')).pack(anchor='w',pady=(0,8))
    text=tk.Text(frame,wrap='word',height=16);text.pack(fill='both',expand=True);text.insert('1.0','Inspecting recording…');text.config(state='disabled')
    q=queue.Queue();result=[]
    def work():
        try:q.put(detail_text(recording_details(path)))
        except Exception as e:q.put('Could not inspect recording: '+str(e))
    def poll():
        if not win.winfo_exists():return
        try:value=q.get_nowait()
        except queue.Empty:win.after(100,poll);return
        result.append(value);text.config(state='normal');text.delete('1.0','end');text.insert('1.0',value);text.config(state='disabled');copy.config(state='normal')
    def copy_text():
        if result:win.clipboard_clear();win.clipboard_append(result[0])
    row=ttk.Frame(frame);row.pack(fill='x',pady=(8,0));copy=ttk.Button(row,text='Copy details',command=copy_text,state='disabled');copy.pack(side='left');ttk.Button(row,text='Close',command=win.destroy).pack(side='right')
    threading.Thread(target=work,daemon=True).start();win.after(100,poll)

def get_prepared(path,cache,progress,prepare=legacy.prepare):
    """Content-addressed immutable preparation, verified on reuse. No original modified."""
    key=digest(path);cache.mkdir(parents=True,exist_ok=True);target=cache/key
    def validate(folder):
        r=read(folder/'prepared.json')
        if r.get('recording_sha256')!=key or r.get('product_version')!=149:raise ValueError('Cache recording/version mismatch')
        return legacy.verify_prepared(folder,r)
    for candidate in [target,*sorted(cache.glob(key+'-*'))]:
        try:
            r=validate(candidate);progress('Using verified cached recording…');return candidate,r
        except (OSError,ValueError,KeyError,TypeError):pass
    # If a damaged cache already exists, leave it untouched and prepare a separate entry.
    stage=Path(tempfile.mkdtemp(prefix='preparing-',dir=cache))
    try:
        r=prepare(path,stage,progress)
        if digest(path)!=key:raise ValueError('RPV changed during preparation.')
        r=validate(stage)
        if not target.exists():
            try:stage.rename(target);return target,r
            except OSError:
                if not target.exists():raise
        try:
            existing=validate(target)
        except (OSError,ValueError,KeyError,TypeError):
            alternate=cache/(key+'-'+uuid.uuid4().hex);stage.rename(alternate);return alternate,r
        import shutil;shutil.rmtree(stage);return target,existing
    except BaseException:
        import shutil;shutil.rmtree(stage,ignore_errors=True);raise

def get_visibility_prepared(path,cache,progress):
    from visibility154 import refine,REVISION
    key=digest(path)
    # Prefer a checked, already-upgraded generation; old generations are untouched.
    for p in [cache/key,*sorted(cache.glob(key+'-*'))]:
        try:
            r=read(p/'prepared.json')
            if r.get('recording_sha256')==key and r.get('product_version')==149 and r.get('visibility_revision')==REVISION:
                legacy.verify_prepared(p,r);progress('Using verified cached recording…');return p,r
        except (OSError,ValueError,KeyError,TypeError):pass
    base,r=get_prepared(path,cache,progress)
    stage=Path(tempfile.mkdtemp(prefix='preparing-',dir=cache))
    try:
        for name in ('prepared.json','bootstrap.json','inventory.json','clip.json'):
            shutil.copy2(base/name,stage/name)
        r=refine(path,stage,r,progress);legacy.verify_prepared(stage,r)
        if digest(path)!=key:raise ValueError('Original RPV changed during refinement')
        target=cache/(key+'-'+uuid.uuid4().hex);stage.rename(target);return target,r
    except (ValueError,KeyError,IndexError,TypeError,OverflowError) as exc:
        # An optional visibility inference must not make a previously playable file unusable.
        print('v154 optional visibility refinement withheld:',exc,flush=True)
        progress('Visibility refinement unavailable; using verified original preparation…')
        return base,r if r.get('visibility_revision')!=REVISION else read(base/'prepared.json')
    finally:shutil.rmtree(stage,ignore_errors=True)

def get_refined_prepared(path,cache,progress):
    from fields155 import refine,REVISION
    key=digest(path)
    for p in [cache/key,*sorted(cache.glob(key+'-*'))]:
        try:
            r=read(p/'prepared.json')
            if r.get('recording_sha256')==key and r.get('product_version')==149 and r.get('visibility_revision')==154 and r.get('field_revision')==REVISION:
                legacy.verify_prepared(p,r);progress('Using verified cached recording…');return p,r
        except (OSError,ValueError,KeyError,TypeError):pass
    base,old=get_visibility_prepared(path,cache,progress)
    stage=Path(tempfile.mkdtemp(prefix='preparing-',dir=cache))
    try:
        for name in ('prepared.json','bootstrap.json','inventory.json','clip.json'):
            shutil.copy2(base/name,stage/name)
        r=refine(path,stage,old,progress);legacy.verify_prepared(stage,r)
        if digest(path)!=key:raise ValueError('Original RPV changed during field refinement')
        target=cache/(key+'-'+uuid.uuid4().hex);stage.rename(target);return target,r
    except (ValueError,KeyError,IndexError,TypeError,OverflowError) as exc:
        print('v155 optional field refinement withheld:',exc,flush=True)
        progress('Field refinement unavailable; using existing verified playback…')
        return base,old
    finally:shutil.rmtree(stage,ignore_errors=True)


def get_death_prepared(path,cache,progress):
    from deaths156 import refine,REVISION
    key=digest(path)
    for p in [cache/key,*sorted(cache.glob(key+'-*'))]:
        try:
            r=read(p/'prepared.json')
            if r.get('recording_sha256')==key and r.get('product_version')==149 and r.get('visibility_revision')==154 and r.get('field_revision')==155 and r.get('death_revision')==REVISION:
                legacy.verify_prepared(p,r);progress('Using verified cached recording…');return p,r
        except (OSError,ValueError,KeyError,TypeError):pass
    base,old=get_refined_prepared(path,cache,progress)
    if old.get('visibility_revision')!=154 or old.get('field_revision')!=155:return base,old
    stage=Path(tempfile.mkdtemp(prefix='preparing-',dir=cache))
    try:
        for name in ('prepared.json','bootstrap.json','inventory.json','clip.json'):
            shutil.copy2(base/name,stage/name)
        r=refine(path,stage,old,progress);legacy.verify_prepared(stage,r)
        if digest(path)!=key:raise ValueError('Original RPV changed during death refinement')
        target=cache/(key+'-'+uuid.uuid4().hex);stage.rename(target);return target,r
    except (ValueError,KeyError,IndexError,TypeError,OverflowError) as exc:
        print('v156 optional death refinement withheld:',exc,flush=True)
        progress('Death refinement unavailable; using existing verified playback…')
        return base,old
    finally:shutil.rmtree(stage,ignore_errors=True)


def get_worldsave_prepared(path,cache,progress):
    from worldsave158 import refine,REVISION
    key=digest(path)
    for p in [cache/key,*sorted(cache.glob(key+'-*'))]:
        try:
            r=read(p/'prepared.json')
            if r.get('recording_sha256')==key and r.get('product_version')==149 and r.get('visibility_revision')==154 and r.get('field_revision')==155 and r.get('death_revision')==156 and r.get('world_save_revision')==REVISION:
                legacy.verify_prepared(p,r);progress('Using verified cached recording…');return p,r
        except (OSError,ValueError,KeyError,TypeError):pass
    base,old=get_death_prepared(path,cache,progress)
    if old.get('death_revision')!=156:return base,old
    stage=Path(tempfile.mkdtemp(prefix='preparing-',dir=cache))
    try:
        for name in ('prepared.json','bootstrap.json','inventory.json','clip.json'):shutil.copy2(base/name,stage/name)
        r=refine(path,stage,old,progress);legacy.verify_prepared(stage,r)
        if digest(path)!=key:raise ValueError('Original RPV changed during world-save refinement')
        target=cache/(key+'-'+uuid.uuid4().hex);stage.rename(target);return target,r
    except (ValueError,KeyError,IndexError,TypeError,OverflowError) as exc:
        print('World-save annotation withheld:',exc,flush=True);return base,old
    finally:shutil.rmtree(stage,ignore_errors=True)


def check_install(config):
    slot=config.get('renderer_slot','renderer')
    if slot!='renderer' and not re.fullmatch(r'renderer-v(?:152|158)-[0-9a-f]{32}',slot):raise ValueError('Invalid renderer slot.')
    renderer=ROOT/slot;dll=renderer/'cuo.dll'
    required={'cuo.dll','cuo.runtimeconfig.json','cuo.deps.json'}
    if set(config['renderer_manifest'])!=required:raise ValueError('Installation manifest incomplete.')
    for name,expected in config['renderer_manifest'].items():
        if digest(renderer/name)!=expected:raise ValueError('Installed renderer checksum failed: '+name)
    require_dotnet()
    return dll

def valid_assets(p):return (p/'tiledata.mul').is_file() and (p/'client.exe').is_file() and any((p/n).is_file() for n in ('map0.mul','map0LegacyMUL.uop'))

def write_config(c):
    p=ROOT/'installed.json';tmp=p.with_name('installed-'+uuid.uuid4().hex+'.tmp')
    try:
        tmp.write_text(json.dumps(c,indent=2),encoding='utf-8');os.replace(tmp,p)
    finally:tmp.unlink(missing_ok=True)

def recent_paths(config):
    result=[];seen=set()
    raw=config.get('recent_files',[])
    if not isinstance(raw,list):return result
    for value in raw:
        if not isinstance(value,str) or not value:continue
        p=Path(value)
        if not p.is_absolute() or p.suffix.lower()!='.rpv':continue
        key=os.path.normcase(str(p))
        if key not in seen:seen.add(key);result.append(p)
    return result[:12]

def remember(config,path):
    path=path.resolve();key=os.path.normcase(str(path))
    config['recent_files']=[str(path)]+[str(p) for p in recent_paths(config) if os.path.normcase(str(p))!=key][:11]
    config['last_folder']=str(path.parent)
    write_config(config)

CACHE_NAME=re.compile(r'[0-9a-f]{64}(?:-[0-9a-f]{32})?\Z')
def ordinary(p):
    try:
        info=p.lstat()
        return not stat.S_ISLNK(info.st_mode) and not (getattr(info,'st_file_attributes',0)&0x400)
    except OSError:return False

def cache_entries(cache):
    if not cache.is_dir() or not ordinary(cache):return []
    entries=[]
    for p in cache.iterdir():
        if not CACHE_NAME.fullmatch(p.name) or not p.is_dir() or not ordinary(p):continue
        try:
            # Refuse unexpected contents, links and junctions; never recurse into arbitrary directories.
            files=list(p.iterdir()); names={f.name for f in files}
            if not {'prepared.json','clip.json','bootstrap.json','inventory.json'}<=names or not names<={'prepared.json','clip.json','bootstrap.json','inventory.json','report.json'}:continue
            if not all(f.is_file() and ordinary(f) for f in files):continue
            report=read(p/'prepared.json')
            if report.get('recording_sha256')!=p.name[:64] or report.get('product_version')!=149:continue
            entries.append((p,sum(f.stat().st_size for f in files)))
        except (OSError,ValueError,TypeError,AttributeError):continue
    return entries

def clear_cache(cache):
    count=0
    for p,_ in cache_entries(cache):
        # Entries were checked for only regular generated files. Do not recursively delete.
        for f in p.iterdir():
            if not ordinary(f) or not f.is_file():raise ValueError('Cache changed during cleanup; stopped.')
            f.unlink()
        p.rmdir();count+=1
    return count

@contextmanager
def single_instance():
    if sys.platform!='win32':yield;return
    import msvcrt
    with (ROOT/'player.lock').open('a+b') as lock:
        lock.seek(0,os.SEEK_END)
        if lock.tell()==0:lock.write(b'0');lock.flush()
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:raise RuntimeError('Offline RPV Player is already running. Close it before opening another copy.')
        try:yield
        finally:lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)

def register_open_with():
    if sys.platform!='win32':raise RuntimeError('Windows only.')
    import winreg as w
    exe=ROOT/'Offline RPV Player.exe'
    if not exe.is_file():raise FileNotFoundError(exe)
    base=r'Software\Classes';prog='OfflineRPVPlayer.Recording'
    def put(key,name,value):
        with w.CreateKey(w.HKEY_CURRENT_USER,base+'\\'+key) as k:w.SetValueEx(k,name,0,w.REG_SZ,value)
    command=f'"{exe}" "%1"'
    put(prog,'','Razor Packet Video');put(prog+r'\shell\open\command','',command)
    put(r'.rpv\OpenWithProgids',prog,'')
    app=r'Applications\Offline RPV Player.exe'
    put(app,'FriendlyAppName','Offline RPV Player');put(app+r'\shell\open\command','',command);put(app+r'\SupportedTypes','.rpv','')
    import ctypes
    ctypes.windll.shell32.SHChangeNotify(0x08000000,0,None,None)


def select_assets(root,config):
    """Explain the required UO Classic Client files before opening a folder picker.

    These are *game assets*, not the RPV recording or this app's install path.
    No assets are downloaded or modified by our software.
    """
    win=tk.Toplevel(root)
    win.withdraw()
    win.title('First-time setup — Ultima Online Classic Client files')
    win.geometry('645x385')
    win.minsize(550,345)
    win.transient(root)
    frame=ttk.Frame(win,padding=20);frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='Locate your Ultima Online Classic Client',font=('Segoe UI',16,'bold'),wraplength=580).pack(anchor='w',pady=(0,12))
    ttk.Label(frame,text='Offline RPV Player needs the original UO graphics, maps, animations and sounds to replay recordings. These files are NOT included with the player.',wraplength=575,justify='left').pack(anchor='w',pady=(0,16))
    ttk.Label(frame,text='1. Install the official Ultima Online Classic Client and let its patcher finish.\n2. Click “Browse for UO Classic Client folder” below.\n3. Select the GAME folder containing client.exe and tiledata.mul.',wraplength=580,justify='left').pack(anchor='w',pady=(0,14))
    ttk.Label(frame,text='Do not select an RPV recording, your Downloads folder, or the Offline RPV Player program folder.',wraplength=580,foreground='#7a4e20').pack(anchor='w',pady=(0,12))
    status=ttk.Label(frame,text='You only need to do this once. You can change the location later.',foreground='#666666',wraplength=580)
    status.pack(anchor='w')
    result=[]
    def browse():
        value=filedialog.askdirectory(parent=win,title='Choose UO Classic Client GAME folder (contains client.exe and tiledata.mul)',mustexist=True)
        if not value:return
        chosen=Path(value).resolve()
        if not valid_assets(chosen):
            messagebox.showerror('That is not the UO Classic Client folder',
                'Please select the fully patched Ultima Online CLASSIC CLIENT game folder.\n\n'
                'The chosen folder must contain all of these files:\n'
                '• client.exe\n• tiledata.mul\n• map0.mul or map0LegacyMUL.uop\n\n'
                'Install/patch the official Classic Client first if these are missing.',parent=win)
            status.config(text='The selected folder did not contain the required game files. Please try again.')
            return
        config['asset_dir']=str(chosen)
        write_config(config)
        result.append(chosen)
        win.destroy()
    def later():win.destroy()
    bottom=ttk.Frame(frame);bottom.pack(fill='x',side='bottom',pady=(18,0))
    ttk.Button(bottom,text='Browse for UO Classic Client folder…',command=browse).pack(side='left',ipady=5)
    ttk.Button(bottom,text='Do this later',command=later).pack(side='right',ipady=5)
    win.protocol('WM_DELETE_WINDOW',later)
    win.deiconify();win.lift();win.wait_visibility();win.grab_set();win.focus_set()
    root.wait_window(win)
    return result[0] if result else None


def progress_prepare(root,path):
    dialog=tk.Toplevel(root);dialog.title('Preparing recording');dialog.geometry('550x155');dialog.resizable(False,False);dialog.protocol('WM_DELETE_WINDOW',lambda:None);dialog.attributes('-topmost',True);dialog.lift()
    ttk.Label(dialog,text=path.name,font=('Segoe UI',11,'bold'),wraplength=500).pack(anchor='w',padx=18,pady=(15,8));label=ttk.Label(dialog,text='Reading RPV…',wraplength=510);label.pack(fill='x',padx=18);bar=ttk.Progressbar(dialog,mode='indeterminate');bar.pack(fill='x',padx=18,pady=15);bar.start(12)
    q=queue.Queue();result=[]
    def worker():
        try:
            prepared,report=get_worldsave_prepared(path,ROOT/'cache',lambda s:q.put(('progress',s)))
            q.put(('progress','Checking recorded status protocol…'))
            q.put(('done',(prepared,corrected_report(path,report))))
        except Exception:q.put(('error',traceback.format_exc()))
    def poll():
        while not q.empty():
            k,v=q.get()
            if k=='progress':label.config(text=v);continue
            result.append((k,v));dialog.destroy();return
        dialog.after(100,poll)
    threading.Thread(target=worker,daemon=True).start();dialog.after(50,poll);root.wait_window(dialog)
    kind,data=result[0]
    if kind=='error':raise RuntimeError(data)
    return data

def play(root,path,assets,dll,config):
    prepared,report=progress_prepare(root,path)
    if (prepared/'clip.json').stat().st_size>config['max_clip_bytes']:raise ValueError('Recording exceeds this renderer’s playback feed limit.')
    remember(config,path)
    key=report['recording_sha256']
    run=ROOT/'sessions'/datetime.now().strftime('%Y%m%d_%H%M%S_%f');run.mkdir(parents=True)
    control=run/'control';control.mkdir();profile=run/'profiles';profile.mkdir();settings=run/'settings.json'
    native_settings=legacy.baseline.make_settings(assets,'',profile)
    native_settings['is_win_maximized']=config.get('start_maximized',True) is not False
    settings.write_text(json.dumps(native_settings,indent=2),encoding='utf-8')
    (run/'recording-diagnostics.json').write_text(json.dumps(dict(recording_sha256=key,packet_count=report['packet_count'],poison_protocol=report['poison_protocol']),indent=2),encoding='utf-8')
    env=legacy.environment(prepared,report,control)
    for k in list(env):
        if k.upper().startswith(('DOTNET_','CUO_RPV_EXPORT')) or k.upper() in ('CORECLR_ENABLE_PROFILING','CORECLR_PROFILER','CORECLR_PROFILER_PATH','COREHOST_TRACE'):env.pop(k,None)
    env.update(CUO_RPV_DOCKED='1',CUO_RPV_FILENAME=path.name,DOTNET_ROOT=str(dotnet_host().parent),DOTNET_MULTILEVEL_LOOKUP='0',DOTNET_CLI_TELEMETRY_OPTOUT='1')
    env.pop('CUO_RPV_RESUME_MS',None)
    cmd=[str(dotnet_host()),str(dll),'-settings',str(settings),'-no_server_ping']
    with (run/'preview.log').open('w',encoding='utf-8') as log:
        child=subprocess.Popen(cmd,cwd=dll.parent,env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            action=legacy.wait_native(control,child)
            if child.poll() not in (None,0):raise RuntimeError(f'Renderer exited with code {child.returncode}. Log: {run / "preview.log"}')
            return action
        finally:
            if child.poll() is None:
                child.terminate()
                try:child.wait(timeout=10)
                except subprocess.TimeoutExpired:child.kill();child.wait()

def export_video(root,config,selected=None):
    """Export a full recording or short opening test. First use sets up an isolated renderer."""
    import export157 as e
    from native_export_build import build_renderer,locate_project
    try:
        value=filedialog.askopenfilename(parent=root,title='Choose RPV to export',initialdir=str(selected.parent if selected and selected.is_file() else config.get('last_folder',Path.home())),initialfile=selected.name if selected and selected.is_file() else '',filetypes=[('Razor Packet Video','*.rpv *.RPV')])
        if not value:return
        path=Path(value).resolve()
        assets=Path(config['asset_dir'])
        if not valid_assets(assets):
            assets=select_assets(root,config)
            if assets is None:return
        prepared,report=progress_prepare(root,path)
        dialog=tk.Toplevel(root);dialog.title('Export MP4 — preview');dialog.transient(root);dialog.grab_set();dialog.resizable(False,False)
        frame=ttk.Frame(dialog,padding=18);frame.pack(fill='both',expand=True)
        ttk.Label(frame,text=path.name,font=('Segoe UI',11,'bold'),wraplength=480).pack(anchor='w',pady=(0,10))
        ttk.Label(frame,text='Native UO canvas, without Windows chrome or playback controls.\nFast export uses an experimental simulated clock; source timing is preserved by design.',wraplength=480).pack(anchor='w')
        scope=tk.StringVar(dialog,'test');fps=tk.IntVar(dialog,30);sound=tk.BooleanVar(dialog,True);mode=tk.StringVar(dialog,'fast');start_text=tk.StringVar(dialog,'00:00');end_text=tk.StringVar(dialog,e.format_time(report['duration_ms']));accepted=[]
        ttk.Radiobutton(frame,text='First 30 seconds (recommended first test)',variable=scope,value='test').pack(anchor='w',pady=(10,0))
        ttk.Radiobutton(frame,text='Entire recording',variable=scope,value='full').pack(anchor='w')
        ttk.Radiobutton(frame,text='Custom start and end',variable=scope,value='range').pack(anchor='w')
        bounds=ttk.Frame(frame);bounds.pack(fill='x',pady=4)
        ttk.Label(bounds,text='Start:').pack(side='left');ttk.Entry(bounds,textvariable=start_text,width=14).pack(side='left',padx=4)
        ttk.Label(bounds,text='End:').pack(side='left');ttk.Entry(bounds,textvariable=end_text,width=16).pack(side='left',padx=4)
        ttk.Label(frame,text='Recording duration: '+e.format_time(report['duration_ms'])).pack(anchor='w')
        ttk.Radiobutton(frame,text='Render as fast as possible (experimental)',variable=mode,value='fast').pack(anchor='w')
        ttk.Radiobutton(frame,text='Paced export (approximately real time)',variable=mode,value='paced').pack(anchor='w')
        row=ttk.Frame(frame);row.pack(fill='x',pady=8);ttk.Label(row,text='Output frame rate:').pack(side='left')
        for n in (15,30):ttk.Radiobutton(row,text=f'{n} FPS',variable=fps,value=n).pack(side='left',padx=6)
        quality=tk.StringVar(dialog,config.get('export_quality','high'))
        if quality.get() not in e.QUALITY_LABELS:quality.set('high')
        ttk.Label(frame,text='Video quality:').pack(anchor='w',pady=(3,0))
        for k,description in e.QUALITY_LABELS.items():ttk.Radiobutton(frame,text=description,variable=quality,value=k).pack(anchor='w')
        ttk.Label(frame,text='Native framebuffer size; no upscaling. Higher quality increases file size and may slow export.',wraplength=480).pack(anchor='w',pady=(3,6))
        ttk.Checkbutton(frame,text='Include recorded sound effects (approximate volume mix)',variable=sound).pack(anchor='w')
        def accept():
            try:offset,duration=e.export_range(scope.get(),start_text.get(),end_text.get(),report['duration_ms'])
            except ValueError as exc:messagebox.showwarning('Export range',str(exc),parent=dialog);return
            accepted.append((scope.get(),fps.get(),sound.get(),offset,duration,mode.get(),quality.get()));dialog.destroy()
        buttons=ttk.Frame(frame);buttons.pack(fill='x',pady=(14,0));ttk.Button(buttons,text='Continue…',command=accept).pack(side='right');ttk.Button(buttons,text='Cancel',command=dialog.destroy).pack(side='right',padx=8)
        root.wait_window(dialog)
        if not accepted:return
        scope,fps,sound,start_offset,duration,mode,quality=accepted[0]
        selected_output=filedialog.asksaveasfilename(parent=root,title='Save MP4',defaultextension='.mp4',initialfile=path.stem+(' - preview' if scope=='test' else '')+'.mp4',filetypes=[('MP4 video','*.mp4')],confirmoverwrite=True)
        if not selected_output:return
        output=Path(selected_output).resolve()
        if output.suffix.lower()!='.mp4':raise ValueError('Choose a filename ending in .mp4.')
        export_dll=e.export_renderer(ROOT,config);project=None
        if export_dll is None:
            if not messagebox.askokcancel('Enable video export','First use builds a separate export renderer automatically from your original development folder. Your normal player stays unchanged. An internet connection may be needed for .NET package restore. No batch files required.',parent=root):return
            old=config.get('native_project') or config.get('export_project') or str(Path.home()/'Desktop')
            try:project,_=locate_project(Path(old),ROOT,config)
            except ValueError:
                folder=filedialog.askdirectory(parent=root,title='Select RPV_Offline_Player_v59 (contains classicuo_build_v149)',initialdir=old)
                if not folder:return
                project,_=locate_project(Path(folder),ROOT,config)
        encoder=e.find_encoder(ROOT,config);download=False
        if encoder is None:
            choice=messagebox.askyesnocancel('MP4 encoder','FFmpeg is required for MP4 export. Download the pinned Windows x64 encoder package from PyPI (about 39 MB) and keep it locally?\n\nYes: download once.\nNo: select an existing FFmpeg executable.\nCancel: return to player.',parent=root)
            if choice is None:return
            if choice:download=True
            else:
                name=filedialog.askopenfilename(parent=root,title='Select FFmpeg executable',filetypes=[('Executable','*.exe')])
                if not name:return
                encoder=e.check_encoder(name)
        # Preparation uses exactly the same v156 cache, field and death corrections as normal playback.
        e.expected_frames(duration,fps)
        win=tk.Toplevel(root);win.title('Exporting RPV');win.geometry('570x180');win.resizable(False,False);win.transient(root);win.grab_set();win.protocol('WM_DELETE_WINDOW',lambda:None)
        ttk.Label(win,text='Exporting MP4',font=('Segoe UI',15,'bold')).pack(anchor='w',padx=18,pady=(17,8));label=ttk.Label(win,text='Preparing encoder…',wraplength=530);label.pack(fill='x',padx=18);bar=ttk.Progressbar(win,mode='indeterminate');bar.pack(fill='x',padx=18,pady=12);bar.start(12)
        cancel=threading.Event()
        ttk.Button(win,text='Cancel export',command=lambda:(cancel.set(),label.config(text='Cancelling…'))).pack(anchor='e',padx=18)
        q=queue.Queue();result=[]
        def worker():
            nonlocal export_dll,encoder
            new=dict(config)
            try:
                progress=lambda s:q.put(('progress',s))
                if cancel.is_set():raise RuntimeError('Export cancelled.')
                if download:encoder=e.download_encoder(ROOT,progress)
                if cancel.is_set():raise RuntimeError('Export cancelled.')
                if project is not None:
                    folder,manifest=build_renderer(project,ROOT,config,progress,ROOT/'export-v159-build.log')
                    export_dll=folder/'cuo.dll';new.update(export_renderer_slot=folder.name,export_renderer_manifest=manifest,export_project=str(project))
                new['export_ffmpeg']=str(encoder);new['export_quality']=quality
                if cancel.is_set():raise RuntimeError('Export cancelled.')
                q.put(('config',new))
                r=e.run_export(sys.modules[__name__],path,prepared,report,assets,export_dll,encoder,output,duration,fps,sound,progress,start_offset=start_offset,mode=mode,cancel=cancel,quality=quality)
                q.put(('done',r))
            except Exception:q.put(('error',traceback.format_exc()))
        def poll():
            while not q.empty():
                kind,data=q.get_nowait()
                if kind=='progress':label.config(text=data);continue
                if kind=='config':
                    config.update(data)
                    try:write_config(config)
                    except OSError as exc:print('Export preferences could not be saved:',exc,flush=True)
                    continue
                result.append((kind,data));win.destroy();return
            win.after(100,poll)
        threading.Thread(target=worker,daemon=True).start();win.after(100,poll);root.wait_window(win)
        if result and result[0][0]=='done':
            r=result[0][1];audio=r['audio'];detail=f"\nSound effects mixed: {audio.get('mixed',0)}/{audio.get('events',0)}" if sound else ''
            messagebox.showinfo('MP4 saved',f"{output}\n\n{r['width']} × {r['height']} • {r['fps']} FPS • {r['frames']:,} frames • {r['wall_seconds']:.1f}s rendering{detail}",parent=root)
        elif result:messagebox.showerror('Export failed',result[0][1]+'\n\nNormal RPV playback is unchanged.',parent=root)
    except Exception as exc:
        traceback.print_exc();messagebox.showerror('Export failed',str(exc),parent=root)


def home(root,config):
    """Return a chosen path or None on close. Never blocks on a file dialog at launch."""
    for child in root.winfo_children():child.destroy()
    root.title('Offline RPV Player');root.geometry('760x540');root.minsize(560,440)
    result=[];finished=tk.BooleanVar(root,False)
    frame=ttk.Frame(root,padding=18);frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='Offline RPV Player',font=('Segoe UI',21,'bold')).pack(anchor='w')
    ttk.Label(frame,text='1.0 Preview 3  •  Local playback',foreground='#666666').pack(anchor='w',pady=(0,14))
    asset_status=ttk.Label(frame,text='',wraplength=660,foreground='#666666')
    asset_status.pack(anchor='w',pady=(0,12))
    def update_asset_status():
        folder=Path(config.get('asset_dir',''))
        if valid_assets(folder):asset_status.config(text='UO Classic Client: '+str(folder))
        else:asset_status.config(text='UO Classic Client: NOT SET UP — select the installed game folder to play RPVs.')
    update_asset_status()
    def choose(p):
        if p.suffix.lower()!='.rpv' or not p.is_file():
            messagebox.showwarning('Offline RPV Player','This RPV could not be found. Choose another file or remove its recent entry.',parent=root);return
        result.append(p);finished.set(True)
    def browse():
        start=config.get('last_folder',str(Path.home()))
        if not Path(start).is_dir():start=str(Path.home())
        value=filedialog.askopenfilename(parent=root,title='Open Razor Packet Video',initialdir=start,filetypes=[('Razor Packet Video','*.rpv *.RPV'),('All files','*.*')])
        if value:choose(Path(value))
    openrow=ttk.Frame(frame);openrow.pack(fill='x',pady=(0,12))
    ttk.Button(openrow,text='Open RPV…',command=browse).pack(side='left',fill='x',expand=True,ipady=6)
    ttk.Button(openrow,text='Export MP4…',command=lambda:export_video(root,config,selected())).pack(side='left',fill='x',expand=True,ipady=6,padx=(8,0))
    ttk.Label(frame,text='Recent recordings',font=('Segoe UI',11,'bold')).pack(anchor='w')
    listing=ttk.Treeview(frame,columns=('file','folder'),show='headings',height=7,selectmode='browse')
    listing.heading('file',text='Recording');listing.heading('folder',text='Folder');listing.column('file',width=325);listing.column('folder',width=235);listing.pack(fill='both',expand=True,pady=(5,6))
    paths={}
    def refresh():
        for item in listing.get_children():listing.delete(item)
        paths.clear()
        for i,p in enumerate(recent_paths(config)):
            key=str(i);paths[key]=p;listing.insert('','end',iid=key,values=(p.name,str(p.parent)))
    def selected():
        ids=listing.selection();return paths.get(ids[0]) if ids else None
    def open_selected(event=None):
        p=selected()
        if p:choose(p)
    def remove():
        p=selected()
        if p:
            config['recent_files']=[str(x) for x in recent_paths(config) if x!=p];write_config(config);refresh()
    listing.bind('<Double-1>',open_selected);listing.bind('<Return>',open_selected)
    row=ttk.Frame(frame);row.pack(fill='x')
    ttk.Button(row,text='Play selected',command=open_selected).pack(side='left')
    ttk.Button(row,text='Remove from list',command=remove).pack(side='left',padx=6)
    ttk.Button(row,text='Clear history',command=lambda:clear_history()).pack(side='left')
    def details():
        p=selected()
        if p and p.is_file():show_recording_details(root,p)
        else:messagebox.showinfo('Recording details','Select an existing recent recording first.',parent=root)
    ttk.Button(row,text='Recording details',command=details).pack(side='left',padx=6)
    def clear_history():
        if messagebox.askyesno('Clear recent recordings','Clear the list? Your RPV files and cached playback data will not be deleted.',parent=root):
            config['recent_files']=[];write_config(config);refresh()
    status=ttk.Label(frame,text='',foreground='#666666');status.pack(anchor='w',pady=(12,4))
    def cache_status():
        entries=cache_entries(ROOT/'cache');status.config(text=f'Prepared recording cache: {len(entries)} entries  •  {sum(n for _,n in entries)/1048576:,.1f} MiB')
    def cleanup():
        entries=cache_entries(ROOT/'cache')
        if not entries:return
        if messagebox.askyesno('Clear prepared recording cache',f'Delete {len(entries)} generated cache entries? Your original RPV files, preferences and UO assets will not be deleted. Recordings will be prepared again when opened.',parent=root):
            try:clear_cache(ROOT/'cache');cache_status()
            except Exception as exc:messagebox.showerror('Cache cleanup',str(exc),parent=root)
    def associate():
        try:
            register_open_with();messagebox.showinfo('Open with Offline RPV Player','Registered for your Windows account. Right-click an RPV, choose Open with, and select Offline RPV Player. Windows lets you choose whether to use it by default.',parent=root)
        except Exception as exc:messagebox.showerror('File association',str(exc),parent=root)
    bottom=ttk.Frame(frame);bottom.pack(fill='x')
    ttk.Button(bottom,text='Clear cache',command=cleanup).pack(side='left')
    def change_assets():
        select_assets(root,config)
        update_asset_status()
    ttk.Button(bottom,text='Locate / change UO Classic Client…',command=change_assets).pack(side='left',padx=6)
    ttk.Button(bottom,text='Add to Open with',command=associate).pack(side='left')
    max_var=tk.BooleanVar(root,config.get('start_maximized',True))
    def toggle_max():
        config['start_maximized']=max_var.get();write_config(config)
    ttk.Checkbutton(frame,text='Start playback maximized',variable=max_var,command=toggle_max).pack(anchor='w',pady=(3,0))
    root.protocol('WM_DELETE_WINDOW',lambda:finished.set(True));root.bind('<Control-o>',lambda e:browse())
    refresh();cache_status();root.deiconify();root.lift();root.update_idletasks()
    if config.get('standalone_preview') and not valid_assets(Path(config.get('asset_dir',''))):
        select_assets(root,config)
        update_asset_status()
    root.wait_variable(finished)
    root.unbind('<Control-o>');root.withdraw()
    return result[0] if result else None

def main():
    if '--self-test' in sys.argv:
        from rpv_product_v149 import prepare
        from rpv_open_v148 import prepare as p
        import PIL.Image,numpy,visibility154,fields155,deaths156,export157,native_export_build,worldsave158
        assert (APP/"OfflineVideoExportV157.cs").is_file() and (APP/"OfflineWorldSaveV158.cs").is_file()
        assert (APP/'rpv_quality_encoder.exe').is_file()
        legacy.require_dependencies();return 0
    with single_instance():return run_player()

def run_player():
    config=read(ROOT/'installed.json');dll=check_install(config)
    root=tk.Tk();root.withdraw();root.title('Offline RPV Player')
    path=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None
    try:
        while True:
            if path is None:path=home(root,config)
            if path is None:return 0
            try:
                if not path.is_file() or path.suffix.lower()!='.rpv':raise ValueError('Select an existing .RPV file.')
                assets=Path(config['asset_dir'])
                if not valid_assets(assets):
                    root.deiconify();root.lift();assets=select_assets(root,config);root.withdraw()
                    if assets is None:path=None;continue
                play(root,path,assets,dll,config)
            except Exception as exc:
                traceback.print_exc();messagebox.showerror('Offline RPV Player',f'Could not play {path.name}:\n{exc}',parent=root)
            path=None
    finally:root.destroy()

if __name__=='__main__':
    if '--self-test' in sys.argv:sys.exit(main())
    log=(ROOT/'player.log').open('a',encoding='utf-8',buffering=1);sys.stdout=log;sys.stderr=log
    try:sys.exit(main())
    except Exception:
        details=traceback.format_exc();print(details);r=tk.Tk();r.withdraw();messagebox.showerror('Offline RPV Player',details,parent=r);r.destroy();sys.exit(1)
