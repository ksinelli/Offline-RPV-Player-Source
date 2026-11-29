"""Private, opt-in native-packet experiment for an installed standalone player.

Builds an isolated fork, extracts raw packet tape, launches ClassicUO via
existing verified offline bootstrap/clip transport. NO mutation of production
renderer, source tree, existing caches, game assets or personal recordings.
"""
from __future__ import annotations
import hashlib,importlib,json,os,shutil,subprocess,sys,tempfile,traceback,uuid,queue,threading
from pathlib import Path
import tkinter as tk
from tkinter import filedialog,messagebox,ttk

APPROOT=Path(sys.argv[1]).resolve()
PATCH=Path(sys.argv[2]).resolve()
CS=Path(sys.argv[3]).resolve()
PACKER=Path(sys.argv[4]).resolve()
TESTROOT=Path(os.environ.get('LOCALAPPDATA',str(APPROOT)))/'Offline RPV Player'/'release-1.0.0-beta.4-data'
if len(sys.argv)>5 and sys.argv[5]=='--preflight': TESTROOT=Path(sys.argv[8]).resolve()
TESTROOT.mkdir(parents=True,exist_ok=True)
APP=APPROOT/'app'
sys.path[:0]=[str(PATCH.parent),str(APP),str(APP/'source')]
from external_dotnet import dotnet_host, require_dotnet
from native_source_patch_v167 import patch_fork
from native_packet_tape_v164 import make_tape,validate_tape
from recording_preparation_v199 import prepare_clock, read_recording, install_legacy_bridge, verify_legacy_clip
from release_cleanup_v214 import capture, finish, diagnostic_mode, friendly_error
import rpv_inspector as installed_inspector
install_legacy_bridge(installed_inspector)
import player
import Open_RPV_v149 as legacy

CONFIG=TESTROOT/'native-v213-layout-preferences-experiment.json'
LOG=TESTROOT/'native-v210-integrated-session.log'

def digest(path):
    with open(path,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def check_existing():
    folder=APPROOT/'renderer'
    try:
        state=json.loads((APPROOT/'renderer-manifest.json').read_text('utf-8'))
        if state.get('replay_fidelity_revision')!='v213-layout-preferences':return None
        if set(state['manifest'])!={'cuo.dll','cuo.deps.json','cuo.runtimeconfig.json'}:return None
        if all((folder/k).is_file() and digest(folder/k)==h for k,h in state['manifest'].items()):return folder/'cuo.dll'
    except (OSError,ValueError,KeyError,TypeError):pass
    return None


def build_native(root,installed,report):
    dll=check_existing()
    if dll is None:raise RuntimeError('Installed native renderer is missing or corrupt. Reinstall the release candidate; no compilation is attempted.')
    report('Using the packaged native renderer.')
    return dll

def prepare_native_session(rpv,assets,installed,report):
    from datetime import datetime
    session=TESTROOT/'sessions'/('native-v210-integrated-'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    session.mkdir(parents=True)
    from effect_calibration_v187 import prepare as calibrate_movement
    from legacy_rpv_v220 import prepare_legacy
    original_for_detection,legacy_audit=prepare_legacy(rpv,session)
    (session/'legacy_preparation_v220.json').write_text(json.dumps(legacy_audit,indent=2),encoding='utf-8')
    if legacy_audit['policy']=='legacy_structural_conversion':
        report('Converted legacy recording structure; original packet bytes, delays and source unchanged.')
    report('Checking recorded movement...')
    effective_rpv,calibration,mid=calibrate_movement(original_for_detection,session)
    if calibration['status']=='apply':
        report('Verified starting-position correction: '+str(calibration['offset'])+'; original RPV unchanged.')
    else:
        report('No supported starting-position correction.')
    report('Mid-recording calibration: '+str(len(mid.get('insertions',[])) if mid.get('verified') else 0)+' inferred steps applied.')
    effective_rpv,clock_audit=prepare_clock(effective_rpv,session)
    (session/'clock_preparation_v199.json').write_text(json.dumps(clock_audit,indent=2),encoding='utf-8')
    if clock_audit['policy']!='original_recorded_delays':
        report('Recovered one negative recorded clock delay; source unchanged. Effective duration '+str(clock_audit['effective_duration_ms'])+' ms.')
    info,layout,parsed=read_recording(effective_rpv)
    tape=session/'effective-packets.rpn'
    inspection=make_tape(effective_rpv,tape)
    inspection['clock_preparation']=clock_audit
    inspection['legacy_preparation']=legacy_audit
    if clock_audit['policy']!='original_recorded_delays':
        inspection['timestamp_policy']=clock_audit['policy']
        inspection['timing_recovery']=clock_audit
    report('Preparing recorded world and inventory...')
    # Only this process's parser is changed. A fresh cache avoids stale timing/layout products.
    if isinstance(getattr(installed_inspector,'FIXED',None),dict):installed_inspector.FIXED[0x25]=layout
    prepared,source_report=player.get_worldsave_prepared(effective_rpv,TESTROOT/'cache-v199',report)
    legacy.verify_prepared(prepared,source_report)
    from ctf_detection_v195 import detect
    arena = detect(original_for_detection)
    shard_name_v172 = arena['shard']
    is_ctf_v172 = arena['ctf']
    (session/'ctf_detection_v195.json').write_text(json.dumps(arena, indent=2), encoding='utf-8')
    report('Initial location: '+('Defiance CtF arena' if is_ctf_v172 else 'outside detected CtF arena')+'; runtime rules use object location and hue.')
    if inspection['source_sha256']!=source_report['recording_sha256']:raise ValueError('RPV identity changed while preparing native tape')
    verified=validate_tape(tape,source_report['recording_sha256'])
    if verified['packet_count']!=source_report['packet_count']:
        raise ValueError('The normalized clip packet count disagrees with the original raw packet tape')
    (session/'native_packet_audit.json').write_text(json.dumps(inspection,indent=2),encoding='utf-8')
    ctrl=session/'control';ctrl.mkdir();profiles=session/'profiles';profiles.mkdir();settings=session/'settings.json'
    profile=legacy.baseline.make_settings(assets,'',profiles)
    profile['is_win_maximized']=installed.get('start_maximized',True) is not False
    settings.write_text(json.dumps(profile,indent=2),encoding='utf-8')
    env=legacy.environment(prepared,source_report,ctrl)
    parity=verify_legacy_clip(env,info,parsed,inspection['source_sha256'])
    (session/'clip_parity_v199.json').write_text(json.dumps(parity,indent=2),encoding='utf-8')
    report('Legacy clip packet order and timestamps verified against native tape.')
    for name in list(env):
        if name.upper().startswith(('DOTNET_','CORECLR_','CUO_RPV_EXPORT')):env.pop(name,None)
    env.update(CUO_RPV_NATIVE_PACKET_EXPERIMENT='1',CUO_RPV_NATIVE_TAPE=str(tape),
               CUO_RPV_DOCKED='1',CUO_RPV_CONTROL=str(ctrl),CUO_RPV_FILENAME=rpv.name,
               CUO_RPV_REPLAY_SHARD=shard_name_v172,
               CUO_RPV_NATIVE_WALK_V182='0', CUO_RPV_ROUTE_AUDIT_V183='0', CUO_RPV_REFERENCE_TRACE_V184='1' if diagnostic_mode() else '0',
               CUO_RPV_ANIMATION_V193='1', CUO_RPV_ANIMATION_CONTINUITY_V194='1', CUO_RPV_VERBOSE_STEPS='1' if diagnostic_mode() else '0', CUO_RPV_ELEVATION_V191='1',
               DOTNET_ROOT=str(dotnet_host().parent),DOTNET_MULTILEVEL_LOOKUP='0',DOTNET_CLI_TELEMETRY_OPTOUT='1')
    return session,ctrl,settings,env,parity,arena,inspection,verified


def native_session(rpv,assets,dll,installed,report,request_ui):
    session,ctrl,settings,env,parity,arena,inspection,verified=prepare_native_session(rpv,assets,installed,report)
    transient=capture(session,rpv)
    cmd=[str(dotnet_host()),str(dll),'-settings',str(settings),'-no_server_ping']
    from integration_v208 import REQUEST, Layout
    from preferences_v213 import restore_layout, save_layout, MARKER
    identity=inspection['source_sha256']
    env.pop('CUO_RPV_LAYOUT_RESTORE_V213',None)
    try: env.update(restore_layout(TESTROOT,identity,ctrl,parity['clip_end_ms']))
    except (OSError,ValueError): pass
    import time
    report('__hide__')
    with (session/'native-preview.log').open('wb') as stream:
        child=subprocess.Popen(cmd,cwd=dll.parent,env=env,stdout=stream,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        marker=ctrl/REQUEST
        try:
            while child.poll() is None and not (ctrl/'open_next.txt').exists():
                if marker.is_file():
                    try:
                        layout=Layout.read(marker,parity['clip_end_ms'])
                        request_ui((rpv,assets,dll,env,session,layout))
                    except Exception:
                        report('EXPORT_ERROR:'+traceback.format_exc())
                    finally: marker.unlink(missing_ok=True)
                time.sleep(.1)
            if child.poll() not in (None,0):raise RuntimeError('Native renderer failed; see '+str(session/'native-preview.log'))
        finally:
            if child.poll() is None:
                child.terminate()
                try:child.wait(timeout=10)
                except subprocess.TimeoutExpired:child.kill();child.wait()
    try: save_layout(TESTROOT,identity,ctrl/MARKER,parity['clip_end_ms'])
    except (OSError,ValueError): pass
    if not diagnostic_mode():
        finish(transient,session)
        return session,(ctrl/'open_next.txt').exists()
    # v191: bounded diagnostic extraction, with effective source identity.
    # Logs the historical Z fallback; packet order and XY unchanged.
    try:
        prefixes = ('RPV HEALTH198 ', 'RPV UI197 ', 'RPV ANIM193 ', 'RPV ANIM194 ', 'RPV v134 PROVISIONAL ACK', 'RPV v133 conditional ACK', 'RPV v191 HISTORICAL Z',
                    'RPV REF184 ', 'RPV V120 landmark candidate',
                    'RPV NATIVE v164: rewind', 'RPV NATIVE v170 at ',
                    'RPV NATIVE v167 at ')
        with (session/'animation_trace_v210.txt').open('w',encoding='utf-8') as trace:
            trace.write('RPV ANIMATION TRACE v210\n')
            trace.write('recording='+rpv.name+'\n')
            trace.write('ctf_detection='+json.dumps(arena,sort_keys=True)+'\n')
            trace.write('effective_sha256='+inspection['source_sha256']+'\n')
            trace.write('effective_packet_count='+str(verified['packet_count'])+'\n')
            count=0
            with (session/'native-preview.log').open('r',encoding='utf-8',errors='replace') as source:
                for line in source:
                    if line.startswith(prefixes):
                        trace.write(line); count+=1
            trace.write('diagnostic_lines='+str(count)+'\n')
    except Exception as exc:
        (session/'elevation_trace_error.txt').write_text(repr(exc),encoding='utf-8')
    return session,(ctrl/'open_next.txt').exists()


def ask_export(root,rpv,duration,layout=None):
    from export_ui_v203 import ask_request
    ffmpeg=str(APPROOT/'ffmpeg/ffmpeg.exe')
    from preferences_v213 import load_export,save_export
    request=ask_request(root,rpv,duration,APPROOT,ffmpeg,layout,load_export(TESTROOT))
    if request is not None:
        try:save_export(TESTROOT,request[0],request[1],layout is not None)
        except (OSError,ValueError):pass
    return request


def log_error(details):
    try:
        with LOG.open('a',encoding='utf-8') as out:out.write('\n'+details+'\n')
    except OSError:pass

def show_export_outcome(root,kind,result):
    if kind=='done':messagebox.showinfo('Export complete',f"Saved: {result['output']}\n\n{result['frames']} frames; {result['seconds']:.2f} seconds.",parent=root)
    elif kind=='cancelled':messagebox.showinfo('Export cancelled','No new final MP4 was published.',parent=root)
    else:
        log_error(result)
        messagebox.showerror('Export failed',friendly_error(result,'Export')+'\n\nDiagnostic log: '+str(LOG),parent=root)


def run_export(dll,job,settings,env,request,report,progress,cancel,stage):
    from export_launch_v203 import launch
    cmd=[str(dotnet_host()),str(dll),'-settings',str(settings),'-no_server_ping']
    return launch(cmd,dll.parent,env,job,request,report,progress,cancel,stage)


def export_from_player(root,context):
    from export_ui_v203 import progress_run, Cancelled
    from integration_v208 import prepare_export
    rpv,assets,dll,env,session,layout=context
    request=ask_export(root,rpv,layout.duration,layout)
    if request is None:return
    def work(report,progress,cancel):
        if cancel.is_set():raise Cancelled()
        job,settings,revised,stage=prepare_export(session,lambda profiles:legacy.baseline.make_settings(assets,'',profiles),env,layout,request)
        return run_export(dll,job,settings,revised,request,report,progress,cancel,stage)
    show_export_outcome(root,*progress_run(root,work))


def export_from_home(root,rpv,installed,assets):
    from export_ui_v203 import progress_run, Cancelled
    from export_launch_v203 import configure
    # Prepare once, then show the actual verified clip duration, including clock recovery.
    def prepare(report,progress,cancel):
        if cancel.is_set():raise Cancelled()
        result=prepare_native_session(rpv,assets,installed,report)
        if cancel.is_set():raise Cancelled()
        return result
    kind,result=progress_run(root,prepare)
    if kind!='done':show_export_outcome(root,kind,result);return
    session,ctrl,settings,env,parity,arena,inspection,verified=result
    transient=capture(session,rpv)
    request=ask_export(root,rpv,parity['clip_end_ms'])
    if request is None:
        finish(transient,session);return
    if not confirm_build(root):return
    def work(report,progress,cancel):
        if cancel.is_set():raise Cancelled()
        dll=build_native(APPROOT,installed,report)
        if cancel.is_set():raise Cancelled()
        revised,stage=configure(env,session,settings,request)
        return run_export(dll,session,settings,revised,request,report,progress,cancel,stage)
    kind,result=progress_run(root,work)
    if kind in ('done','cancelled'):finish(transient,session)
    show_export_outcome(root,kind,result)

def progress_window(root):
    w=tk.Toplevel(root);w.title('Offline RPV Player — Opening recording');w.geometry('620x185');w.resizable(False,False)
    f=ttk.Frame(w,padding=16);f.pack(fill='both',expand=True)
    ttk.Label(f,text='Preparing recording',font=('Segoe UI',13,'bold')).pack(anchor='w',pady=(0,12))
    lbl=ttk.Label(f,text='',wraplength=570);lbl.pack(anchor='w',fill='x')
    bar=ttk.Progressbar(f,mode='indeterminate');bar.pack(fill='x',pady=15);bar.start(12)
    w.protocol('WM_DELETE_WINDOW',lambda:None);w.update()
    def callback(s):
        if s=='__hide__':w.withdraw();return
        lbl.config(text=s);w.update()
    return w,callback


def play_one(root, rpv, installed, assets):
    """Run one session while the original Tk application stays alive.

    The native window is a child process; its Open RPV button requests another
    file via open_next.txt. Our launcher, not the renderer, owns that dialog.
    """
    window, display = progress_window(root)
    updates = queue.Queue()
    outcome = []
    finished = tk.BooleanVar(root, False)
    def report(message): updates.put(('progress', message))
    def request_ui(context):
        done=threading.Event();updates.put(('export',(context,done)));done.wait()
    def work():
        try:
            dll = build_native(APPROOT, installed, report)
            result = native_session(rpv, assets, dll, installed, report, request_ui)
            updates.put(('done', result))
        except Exception:
            updates.put(('error', traceback.format_exc()))
    def poll():
        while True:
            try: kind, value = updates.get_nowait()
            except queue.Empty: break
            if kind == 'progress':
                if value.startswith('EXPORT_ERROR:'):
                    log_error(value);messagebox.showerror('Export request failed',friendly_error(value,'Export')+'\n\nDiagnostic log: '+str(LOG),parent=root)
                else:display(value)
            elif kind == 'export':
                context,done=value
                try:export_from_player(root,context)
                except Exception:
                    details=traceback.format_exc();log_error(details);messagebox.showerror('Export error',friendly_error(details,'Export')+'\n\nDiagnostic log: '+str(LOG),parent=root)
                finally:done.set()
            elif kind in ('done', 'error'):
                outcome.append((kind, value))
                window.destroy()
                finished.set(True)
                return
        root.after(100, poll)
    threading.Thread(target=work, daemon=True).start()
    root.after(100, poll)
    root.wait_variable(finished)
    kind, value = outcome[0]
    if kind == 'error':
        try:
            with LOG.open('a', encoding='utf-8') as f: f.write('\n' + value + '\n')
        except OSError: pass
        messagebox.showerror('Native replay failed',
            friendly_error(value,'Playback') +
            '\n\nDiagnostic log: ' + str(LOG), parent=root)
        return None
    return value


def choose_next_file(root, installed):
    """Use the ordinary file picker for a native Open RPV request."""
    folder = Path(installed.get('last_folder') or Path.home())
    if not folder.is_dir(): folder = Path.home()
    value = filedialog.askopenfilename(parent=root, title='Open another Razor Packet Video',
        initialdir=str(folder), filetypes=[('Razor Packet Video', '*.rpv *.RPV'), ('All files', '*.*')])
    return Path(value).resolve() if value else None


def confirm_build(root):
    if check_existing() is not None:return True
    messagebox.showerror('Incomplete installation','The packaged renderer is missing or corrupt. Reinstall the release candidate.',parent=root)
    return False


def save_installed(installed):
    p=APPROOT/'installed.json';tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(installed,indent=2),encoding='utf-8');tmp.replace(p)


def choose_assets(root,installed):
    folder=filedialog.askdirectory(parent=root,title='Select your Ultima Online Classic game folder')
    if not folder:return None
    path=Path(folder).resolve()
    if not player.valid_assets(path):
        messagebox.showerror('Game assets','Select a valid Ultima Online Classic installation folder.',parent=root);return None
    installed['asset_dir']=str(path);save_installed(installed);return path


def main():
    global root_gui
    from home_v209 import choose_action,remember_recent
    root_gui=tk.Tk();root_gui.withdraw()
    installed=json.loads((APPROOT/'installed.json').read_text('utf-8'))
    if sys.version_info[:2] not in ((3,13),(3,14),(3,15)):
        raise RuntimeError('Python 3.13, 3.14 or 3.15 is required. Run Prepare_Runtime.cmd.')
    try: require_dotnet()
    except RuntimeError as exc:
        messagebox.showerror('Microsoft .NET 10 Runtime required', str(exc), parent=root_gui)
        root_gui.destroy()
        return
    recents=TESTROOT/'recent-native-v209.json'
    try:
        action,rpv=choose_action(root_gui,installed,recents)
        while action!='quit':
            if action=='assets':
                choose_assets(root_gui,installed)
            elif action in ('play','export'):
                rpv=Path(rpv).resolve()
                if not rpv.is_file() or rpv.suffix.lower()!='.rpv':
                    messagebox.showerror('Offline RPV Player','Select an existing .RPV file.',parent=root_gui)
                else:
                    assets=Path(installed.get('asset_dir') or '')
                    if not player.valid_assets(assets):assets=choose_assets(root_gui,installed)
                    if assets is not None:
                        installed['last_folder']=str(rpv.parent);save_installed(installed);remember_recent(recents,rpv)
                        if action=='export':export_from_home(root_gui,rpv,installed,assets)
                        elif confirm_build(root_gui):
                            result=play_one(root_gui,rpv,installed,assets)
                            if result is not None and result[1]:
                                rpv=choose_next_file(root_gui,installed)
                                if rpv is not None:continue
            action,rpv=choose_action(root_gui,installed,recents)
    finally:root_gui.destroy()


if __name__ == '__main__':
    try:
        if len(sys.argv)>5 and sys.argv[5]=='--preflight':
            installed=json.loads((APPROOT/'installed.json').read_text('utf-8'))
            assert check_existing() is not None, 'Packaged renderer integrity failure'
            prepare_native_session(Path(sys.argv[6]),Path(sys.argv[7]),installed,print)
            print('RELEASE215 PREFLIGHT OK')
        else:main()
    except Exception:
        details = traceback.format_exc()
        traceback.print_exc()
        try:
            if LOG.is_file():
                with LOG.open('a', encoding='utf-8') as f: f.write('\n' + details)
            else: LOG.write_text(details, encoding='utf-8')
        except OSError: pass
        try: messagebox.showerror('Offline RPV Player', friendly_error(details,'The player')+'\n\nDiagnostic log: '+str(LOG), parent=root_gui)
        except Exception: pass
        sys.exit(1)
