"""Private v229 test. Copies beta.3, validates the new renderer, never changes installation."""
from pathlib import Path
import os,sys,json,shutil,subprocess,zipfile,hashlib,traceback
ROOT=Path(__file__).resolve().parent
LOCAL=Path(os.environ['LOCALAPPDATA'])/'Offline RPV Player'
ORIGINAL=LOCAL/'1.0.0-beta.3'
PYTHON=LOCAL/'release-1.0.0-beta.3-data'/'runtime'/'Scripts'/'python.exe'
LOG=ROOT/'fast-range-startup.log'

def say(s):
    print(s,flush=True)
    with LOG.open('a',encoding='utf-8') as f:f.write(str(s)+'\n')

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def once(s,a,b):
    if s.count(a)!=1:raise ValueError('Unexpected beta.3 source version: '+a[:90])
    return s.replace(a,b,1)

def main():
    LOG.write_text('',encoding='utf-8')
    if not ORIGINAL.is_dir() or not PYTHON.is_file():raise RuntimeError('Install beta.3 and run Prepare_Runtime.cmd first.')
    with zipfile.ZipFile(ROOT/'Progress_Build_Output.zip') as z:
        if z.testzip():raise ValueError('Damaged build output ZIP')
        report=json.loads(z.read('build-report.json'))
        if not report.get('native_build_completed') or not report.get('native_probe',{}).get('probe_passed'):raise ValueError('Build or native audio probe did not pass. Upload the build output ZIP.')
        if 'native_export_progress_v229' not in report['preflight']['late_overlays']:raise ValueError('Wrong renderer build')
        names={**report['actual_hashes'],'FNA.dll':report['fna_sha256']}
        if set(names)!={'cuo.dll','cuo.deps.json','cuo.runtimeconfig.json','FNA.dll'}:raise ValueError('Unexpected renderer files')
        payload={n:z.read(n) for n in names}
        if any(hashlib.sha256(payload[n]).hexdigest()!=h for n,h in names.items()):raise ValueError('Build output hash mismatch')
    # Create one isolated copy for both modes. If a previous generated copy is
    # present, use it without changing it. Do not delete user-selected folders.
    import tempfile
    player=Path(tempfile.mkdtemp(prefix='v229-player-',dir=ROOT))
    say('Copying installed beta.3 application into isolated test folder...')
    for n in ('app','replay','renderer','ffmpeg'):
        shutil.copytree(ORIGINAL/n,player/n,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    for n in ('installed.json','renderer-manifest.json','native-dependencies.json'):
        shutil.copy2(ORIGINAL/n,player/n)
    for n,spec in json.loads((player/'native-dependencies.json').read_text()).items():
        if sha(player/'renderer'/n)!=spec['sha256']:raise ValueError('Native dependency mismatch: '+n)
    for n,data in payload.items():(player/'renderer'/n).write_bytes(data)
    manifest=player/'renderer-manifest.json';m=json.loads(manifest.read_text());m['manifest']=report['actual_hashes'];manifest.write_text(json.dumps(m,indent=2)+'\n')
    launch=player/'replay/native_trial_v168.py';s=launch.read_text(encoding='utf-8-sig');s=once(s,"/'release-1.0.0-beta.3-data'", "/'v229-fast-range-test-data'");launch.write_text(s,encoding='utf-8')
    export=player/'replay/export_launch_v203.py';s=export.read_text(encoding='utf-8-sig')
    s=once(s,"        revised['CUO_RPV_EXPORT_NATIVE_PCM']=str(staging/'native-mix.f32')", "        revised['CUO_RPV_EXPORT_NATIVE_PCM']=str(staging/'native-mix.f32')\n        revised['CUO_RPV_EXPORT_FULL_PREROLL']='1' if os.environ.get('RPV_V228_REFERENCE')=='1' else '0'")
    s=once(s,"        revised['RPV_AUDIO_MUX_FFMPEG']=str(Path(ffmpeg).resolve())", "        revised['RPV_AUDIO_MUX_FFMPEG']=str(Path(ffmpeg).resolve())\n        revised['CUO_RPV_EXPORT_DEFER_SHOW']='1'")
    s=once(s,"'Replaying earlier recording (preroll)…'","'Recreating world state…'")
    s=once(s,"report('Starting isolated native renderer…')","report('Recreating world state…' if spec.start_ms else 'Starting native renderer…')")
    s=once(s,"'percent':100*t/spec.end_ms","'percent':100*t/spec.start_ms")
    s=once(s,"'percent':min(99,100*fraction)","'percent':min(99,100*done/total)")
    export.write_text(s,encoding='utf-8')
    ui=player/'replay/export_ui_v203.py';s=ui.read_text(encoding='utf-8-sig')
    s=once(s,"    threading.Thread(target=run,daemon=True).start();root.after(100,poll);root.wait_variable(finished)","    # Paint and raise the cancelable progress dialog before launching the worker.\n    w.attributes('-topmost',True);w.deiconify();w.lift();w.update_idletasks()\n    threading.Thread(target=run,daemon=True).start();root.after(100,poll);root.wait_variable(finished)")
    ui.write_text(s,encoding='utf-8')
    mode='reference' if '--reference' in sys.argv else 'fast'
    say('Launching '+mode+' range test. Export the identical recording, range, quality, FPS and dimensions in both modes.')
    env=dict(os.environ,RPV_V228_REFERENCE='1' if mode=='reference' else '0')
    cmd=[str(PYTHON),'-I','-u',str(launch),str(player),str(player/'replay/native_source_patch_v167.py'),str(player/'replay/OfflineNativePacketsV164.cs'),str(player/'replay/native_packet_tape_v164.py')]
    data=LOCAL/'v229-fast-range-test-data';prior=set(data.rglob('export_profile_v208.json')) if data.exists() else set()
    result=subprocess.run(cmd,cwd=player,env=env).returncode
    reports=[]
    for p in sorted(set(data.rglob('export_profile_v208.json'))-prior):
        try:
            profile=json.loads(p.read_text());reports.append(profile)
        except (OSError,ValueError):pass
    dest=ROOT/('Progress_Profile_'+mode+'.json')
    dest.write_text(json.dumps({'mode':mode,'renderer_sha256':names['cuo.dll'],'profiles':reports},indent=2)+'\n',encoding='utf-8')
    say('Profile report: '+str(dest))
    return result

if __name__=='__main__':
    try:sys.exit(main())
    except Exception:
        say(traceback.format_exc());sys.exit(1)
