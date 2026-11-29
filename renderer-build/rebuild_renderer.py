"""Private, isolated native renderer reconstruction. Never changes installed player."""
import argparse, hashlib, json, os, shutil, sys, tempfile, traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'replay'))
import bootstrap_source_v168 as base
OVERLAYS=('remove_imagesharp_experiment','remove_cuoapi','native_presentation_v216','native_presentation_v217','native_item_labels_v218','native_seek_ui_v222','native_seek_gumps_v223','native_seek_inventory_v224','native_seek_pose_sound_v225','native_audio_capture_v226','native_export_preroll_v227','native_export_fast_range_v228','native_export_progress_v229')

def preflight():
    manifest=json.loads((ROOT/'source-hashes.json').read_text())
    for n,h in manifest.items():
        p=ROOT/n
        if not p.is_file() or base.sha(p)!=h:
            raise ValueError('Source integrity mismatch: '+n)
    return {**base.validate_patch_kit(ROOT/'patchkit'),'verified_source_files':len(manifest),'pinned_revision':base.REVISION,'late_overlays':list(OVERLAYS)}

def run():
    p=argparse.ArgumentParser(description=__doc__)
    modes=p.add_mutually_exclusive_group(); modes.add_argument('--preflight',action='store_true'); modes.add_argument('--source-only',action='store_true')
    a=p.parse_args(); checks=preflight(); print(json.dumps(checks,indent=2),flush=True)
    if a.preflight:return
    git=shutil.which('git')
    if not git:raise RuntimeError('Git is required. Install Git for Windows and reopen this terminal.')
    if not a.source_only:git,dotnet=base.require_tools()
    work=Path(tempfile.mkdtemp(prefix='renderer-recovery-',dir=ROOT)); log=work/'build.log'; print('Output folder:',work,flush=True)
    def report(msg):print(msg,flush=True)
    try:
        source=base.fetch_source(work,git,log,report)
        fork=base.patch_fork_from_kit(source,work,ROOT/'patchkit',ROOT/'replay/OfflineNativePacketsV164.cs',log,report)
        import importlib
        for name in OVERLAYS:
            report('Applying '+name)
            result=importlib.import_module(name).apply(fork)
            with log.open('a',encoding='utf8') as f:f.write(name+': '+repr(result)+'\n')
        result={'preflight':checks,'source_tree':fork.name,'source_reconstructed':True,'native_build_completed':False,'public_distribution_approved':False}
        if not a.source_only:
            project=fork/'src/ClassicUO.Client/ClassicUO.Client.csproj'
            env={k:v for k,v in os.environ.items() if not k.upper().startswith(('DOTNET_','CORECLR_'))};env['DOTNET_CLI_TELEMETRY_OPTOUT']='1'
            base.command([dotnet,'build','-c','Debug',project,'--nologo','-v','minimal'],fork,log,env=env)
            out=fork/'bin/Debug/net10.0'
            if not all((out/n).is_file() for n in base.REQUIRED):raise RuntimeError('Expected build output missing')
            deps=json.loads((out/'cuo.deps.json').read_text('utf-8-sig'))
            if any(k.lower().startswith('cuoapi/') for k in deps['libraries']) or any(x.name.lower()=='cuoapi.dll' for x in out.rglob('*')):raise RuntimeError('Unexpected cuoapi dependency')
            actual={n:base.sha(out/n) for n in base.REQUIRED}; expected=json.loads((ROOT/'reference-renderer-manifest.json').read_text())['manifest']
            result.update(native_build_completed=True,actual_hashes=actual,reference_hashes=expected,hash_matches={n:actual[n]==expected[n] for n in actual},output_directory=str(out))
            result['fna_sha256']=base.sha(out/'FNA.dll')
            try:
                from run_native_probe import run as probe
                result['native_probe']=probe(ROOT/'replay',out,work,dotnet,log)
            except Exception as error:
                result['native_probe']={'probe_passed':False,'error':str(error)}
                with log.open('a',encoding='utf8') as f:f.write(traceback.format_exc())
        (work/'build-report.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf8'); print(json.dumps(result,indent=2))
        if not a.source_only:
            import zipfile
            with zipfile.ZipFile(ROOT/'Progress_Build_Output.zip','w',zipfile.ZIP_DEFLATED) as z:
                for n in tuple(base.REQUIRED)+('FNA.dll',):z.write(out/n,n)
                z.write(work/'build-report.json','build-report.json')
                z.write(log,'build.log')
            print('Upload Progress_Build_Output.zip for packaging and verification.',flush=True)
    except BaseException:
        with log.open('a',encoding='utf8') as f:f.write(traceback.format_exc())
        print('Build did not finish. Retained logs and partial source:',work,file=sys.stderr);raise
if __name__=='__main__':run()
