"""Select any supported RPV and play it in the isolated v149 offline renderer."""
import argparse,hashlib,json,os,shutil,subprocess,sys,tempfile,traceback,time
from pathlib import Path
from datetime import datetime
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'source'))
from rpv_startup_v148 import require_dependencies

def digest(data):
    return hashlib.sha256(data).hexdigest()

def prepare(*args, **kwargs):
    from rpv_product_v149 import prepare as prepare_recording
    return prepare_recording(*args, **kwargs)
import Launch_ClassicUO_Playback_v120 as baseline
from native_release_v149 import select_build,validate_build
from native_release_v137 import pink_environment as offline_environment
from playback_controls_v148 import run_controls

def choose_file():
    import tkinter as tk
    from tkinter import filedialog
    root=tk.Tk();root.withdraw()
    try:
        selected=filedialog.askopenfilename(parent=root,title='Open Razor Packet Video',filetypes=[('Razor Packet Video','*.rpv *.RPV'),('All files','*.*')])
        return Path(selected) if selected else None
    finally:root.destroy()

def notify_error(message):
    import tkinter as tk
    from tkinter import messagebox
    root=tk.Tk();root.withdraw()
    try:messagebox.showerror('Offline RPV Player',message,parent=root)
    finally:root.destroy()

def verify_prepared(folder,report):
    for name,key in [('bootstrap.json','bootstrap_sha256'),('clip.json','clip_sha256'),('inventory.json','inventory_sha256')]:
        if digest((folder/name).read_bytes())!=report[key]:raise ValueError('Prepared data checksum failed: '+name)
    return report

def environment(folder,report,control,environ=None):
    verify_prepared(folder,report)
    env=offline_environment(folder/'bootstrap.json',folder/'clip.json',report['clip_sha256'],control,environ)
    env.update(CUO_RPV_GENERIC='1',CUO_RPV_INVENTORY=str(folder/'inventory.json'),CUO_RPV_INVENTORY_SHA256=report['inventory_sha256'],CUO_RPV_PACKET_COUNT=str(report['packet_count']),CUO_RPV_RECORDING_SHA256=report['recording_sha256'])
    env['CUO_RPV_LEGACY_POISON']='1' if report.get('legacy_poison') else '0'
    env['CUO_RPV_INITIAL_SKILLS']=json.dumps(report.get('initial_skills',[]),separators=(',',':'))
    env['CUO_RPV_SKILL_UPDATES']=str(report.get('skill_update_packets',0))
    env['CUO_RPV_INITIAL_STATS']=json.dumps(report.get('initial_stats',{}),separators=(',',':'))
    return env

def settings_for(assets,profile_dir):
    if not (assets/'tiledata.mul').is_file():raise ValueError('UO assets not found at '+str(assets)+'. Use --assets to select an installed client directory.')
    # Reuse only settings for the exact supplied asset directory, never assume the RPV client version.
    if (assets/'client.exe').is_file():version=''
    else:
        choices=list(ROOT.glob('classicuo_build_v*/**/settings.json'))
        version=None
        for p in sorted(choices,key=lambda p:p.stat().st_mtime,reverse=True):
            try:version,_=baseline.select_asset_version(assets,p);break
            except (OSError,ValueError):continue
        if version is None:raise ValueError('No client.exe or matching saved version for these assets. Use a complete UO asset installation.')
    return baseline.make_settings(assets,version,profile_dir)

def play(path,build,dll,assets,external_controls=False):
    if json.loads((build/'patch_v149_report.json').read_text(encoding='utf-8-sig')).get('product_hotfix') != 149:
        raise ValueError('Build v149 first.')
    # Per-open directory isolates all controls, source-derived data, logs and profiles.
    run=build/'rpv_sessions'/datetime.now().strftime('%Y%m%d_%H%M%S_%f');run.mkdir(parents=True)
    # The preparation directory must be empty; diagnostics are written only after preparation.
    report=prepare(path,run,lambda s:print(s,flush=True));print('Prepared',report['player_name'],report['packet_count'],'events. Map:',report['map_index'],flush=True)
    if report['warnings']:print('Some optional features are unavailable; see prepared.json.',flush=True)
    native_cap=json.loads((build/'patch_v149_report.json').read_text(encoding='utf-8-sig')).get('max_clip_bytes',64*1024*1024)
    if (run/'clip.json').stat().st_size>native_cap:
        raise ValueError('This recording requires the updated 128 MiB native reader. Run Build_ClassicUO_Playback_v149.bat.')
    control=run/'control';control.mkdir();profiles=run/'profiles';profiles.mkdir()
    settings=run/'settings.json';settings.write_text(json.dumps(settings_for(assets,profiles),indent=2),encoding='utf-8')
    dotnet=shutil.which('dotnet')
    if not dotnet:raise RuntimeError('dotnet not found on PATH.')
    cmd=[dotnet,str(dll),'-settings',str(settings),'-no_server_ping']
    print('Offline renderer. Log:',run/'preview.log',flush=True)
    with (run/'preview.log').open('w',encoding='utf-8') as log:
        env=environment(run,report,control)
        env['CUO_RPV_DOCKED']='0' if external_controls else '1'
        env['CUO_RPV_FILENAME']=path.name
        child=subprocess.Popen(cmd,cwd=dll.parent,env=env,stdout=log,stderr=subprocess.STDOUT)
        try:
            action=run_controls(control,child,path.name,report['duration_ms']) if external_controls else wait_native(control,child)
            if child.poll() not in (None,0):raise RuntimeError(f'Renderer exited with code {child.returncode}. Log: {run / "preview.log"}')
            return action
        finally:
            if child.poll() is None:
                child.terminate()
                try:child.wait(timeout=10)
                except subprocess.TimeoutExpired:child.kill();child.wait()

def wait_native(control,child):
    # The integrated native button requests another file; Python retains file picker
    # and process isolation. Closing native window simply exits.
    while child.poll() is None:
        if (control/'open_next.txt').is_file():return 'open'
        time.sleep(.1)
    return 'exit'

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('rpv',nargs='?',type=Path);p.add_argument('--assets',type=Path,default=baseline.DEFAULT_ASSETS);p.add_argument('--prepare-only',type=Path,metavar='OUTPUT',help='Validate and prepare without the Windows renderer.');p.add_argument('--external-controls',action='store_true',help='Use the previous separate playback panel as a fallback.');a=p.parse_args()
    require_dependencies(gui=not (a.prepare_only and a.rpv))
    path=a.rpv or choose_file()
    if path is None:return 0
    if a.prepare_only:
        print(json.dumps(prepare(path,a.prepare_only),indent=2));return 0
    build=select_build();dll=validate_build(build);assets=a.assets.resolve()
    had_error=False
    while path is not None:
        try:
            if play(path.resolve(),build,dll,assets,a.external_controls)!='open':return 0
        except Exception as exc:
            had_error=True
            traceback.print_exc();notify_error(f'Could not play {path.name}:\n{exc}\n\nYou can select a different RPV.');
        path=choose_file()
    return 1 if had_error else 0
if __name__=='__main__':
    try:sys.exit(main())
    except Exception as exc:
        traceback.print_exc();
        if sys.platform=='win32':
            try:notify_error(str(exc))
            except Exception:pass  # Console diagnostic remains available if Tk is missing.
        sys.exit(1)
