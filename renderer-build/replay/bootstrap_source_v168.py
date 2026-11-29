"""v167 self-recovering native experiment compiler.

Downloads the pinned ClassicUO source from its public source repository, applies
our historical offline patch chain, then builds an isolated native-packet fork.
Does not modify installed player, existing compiled engines, RPV, or UO assets.
"""
from __future__ import annotations
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
import uuid

REVISION='ee79d7ebc1cc0e53ff84fe6cae17d389e2737f93'
URL='https://github.com/ClassicUO/ClassicUO.git'
EXPECTED={
 'src/ClassicUO.Client/GameController.cs': '3a9131b33c3ee0b49ca1c4dfb5a8049a618fb13a5343209ab1bfa1a25724b1f3',
 'src/ClassicUO.Client/Game/Scenes/GameScene.cs':'ab11e9fadd3bd0c9ea25e790309c215ac2a77ef79bddcb3f5cedbad18d9fb490',
}
REQUIRED=('cuo.dll','cuo.runtimeconfig.json','cuo.deps.json')


def sha(path):
    with open(path,'rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()


def require_tools():
    git=shutil.which('git')
    if not git:raise RuntimeError('Git was not found. The original project folder is NOT needed, but Git is required to fetch the exact historical ClassicUO source (https://git-scm.com/downloads/win).')
    options=[shutil.which('dotnet'),Path(os.environ.get('ProgramFiles','C:/Program Files'))/'dotnet/dotnet.exe']
    for dotnet in options:
        if not dotnet or not Path(dotnet).is_file():continue
        cp=subprocess.run([str(dotnet),'--list-sdks'],capture_output=True,text=True,check=False,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if cp.returncode==0 and any(line.startswith('10.') for line in cp.stdout.splitlines()):return str(git),str(dotnet)
    raise RuntimeError('A .NET 10 SDK was not found. Your installed player only bundles the runtime; to build this one-time experiment, install .NET 10 SDK from Microsoft. The working player is unaffected.')


def command(cmd,cwd,log,env=None):
    with Path(log).open('a',encoding='utf-8') as out:
        out.write('RUN: '+subprocess.list2cmdline([str(x) for x in cmd])+'\n')
        out.flush()
        subprocess.run([str(x) for x in cmd],cwd=str(cwd),check=True,stdout=out,stderr=subprocess.STDOUT,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))


def fetch_source(home,git,log,report):
    source=home/'pinned-upstream'
    good=(source/'.git').is_dir() and (source/'src/ClassicUO.Client/GameController.cs').is_file()
    if good:
        actual=subprocess.check_output([git,'-C',str(source),'rev-parse','HEAD'],text=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).strip()
        good=actual==REVISION
    if not good:
        # This is our private experiment cache, never a user project folder.
        if source.exists():shutil.rmtree(source)
        source.mkdir(parents=True)
        report('Downloading pinned ClassicUO source (only on first build)…')
        command([git,'init',source],home,log)
        command([git,'-C',source,'remote','add','origin',URL],home,log)
        command([git,'-C',source,'fetch','--depth','1','origin',REVISION],home,log)
        command([git,'-C',source,'checkout','--detach','FETCH_HEAD'],home,log)
    report('Checking source revision and submodules…')
    command([git,'-C',source,'submodule','update','--init','--recursive'],home,log)
    actual=subprocess.check_output([git,'-C',str(source),'rev-parse','HEAD'],text=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).strip()
    if actual != REVISION:raise RuntimeError('ClassicUO checkout revision mismatch. The downloaded source was not used.')
    # Only the isolated pinned source cache is ever restored. Prior trials or
    # interrupted runs must not leave locally changed animation code behind.
    # This also prevents a later overlay from encountering a previously patched
    # Mobile.cs before the v140 stage is reached.
    mobile_rel='src/ClassicUO.Client/Game/GameObjects/Mobile.cs'
    command([git,'-C',source,'restore','--source=HEAD','--',mobile_rel],home,log)
    for relative,expected in EXPECTED.items():
        raw=(source/relative).read_text(encoding='utf-8-sig').encode('utf-8')
        if hashlib.sha256(raw).hexdigest()!=expected:raise RuntimeError('Pinned source integrity mismatch: '+relative)
    return source


def patch_fork_from_kit(source,work,kit,cs,log,report):
    fork=work/'ClassicUO_RPV_experimental'
    patcher=kit/'OfflineReplayPatcher'
    original_patcher=patcher/'patch_classicuo_offline_v65.py'
    base_report=work/'v65.json'
    command([sys.executable,original_patcher,'--source',source,'--output',fork,'--report',base_report,'--dry-run'],work,log)
    report('Applying original offline integration patches…')
    command([sys.executable,original_patcher,'--source',source,'--output',fork,'--report',base_report],work,log)
    sys.path.insert(0,str(patcher))
    # IMPORTANT: v146 is cumulative: v146 -> v141 -> v140 -> v136 -> ... -> v109.
    # Running v136 separately would replay the entire v109+ chain and fail
    # closed on the v65 adapter equality guards. v148 and v149 are incremental
    # overlays, so only the v146 entry point is a cumulative apply here.
    for module in ('patch_native_release_v146','patch_inspection_v148','patch_product_v149'):
        report('Applying historical client compatibility: '+module.rsplit('_',1)[-1]+'…')
        output=importlib.import_module(module).apply(fork)
        with Path(log).open('a',encoding='utf-8') as out:out.write('PATCH '+module+': '+json.dumps(output,sort_keys=True)+'\n')
    sys.path.insert(0,str(cs.parent))
    from patch_seek_resume_v167 import apply as repair_seek
    repaired = repair_seek(fork)
    with Path(log).open('a',encoding='utf-8') as out:out.write('SEEK STATE PATCH: '+repr(repaired)+'\n')
    from native_source_patch_v167 import patch_fork
    patched=patch_fork(fork,cs)
    with Path(log).open('a',encoding='utf-8') as out:out.write('NATIVE PATCH: '+repr(patched)+'\n')
    from native_fidelity_patch_v167 import apply as fidelity_patch
    fidelity = fidelity_patch(fork)
    with Path(log).open('a',encoding='utf-8') as out:out.write('FIDELITY PATCH v167: '+repr(fidelity)+'\n')
    from native_motion_text_patch_v168 import apply as motion_text_patch
    display = motion_text_patch(fork)
    with Path(log).open('a',encoding='utf-8') as out:out.write('DISPLAY PATCH v168: '+repr(display)+'\n')
    from native_locomotion_patch_v169 import apply as locomotion_patch
    locomotion = locomotion_patch(fork)
    with Path(log).open('a',encoding='utf-8') as out:out.write('LOCOMOTION PATCH v169: '+repr(locomotion)+'\n')
    from native_motion_continuity_v170 import apply as continuity_patch
    continuity = continuity_patch(fork)
    with Path(log).open('a',encoding='utf-8') as out:out.write('CONTINUITY PATCH v170: '+repr(continuity)+'\n')
    from native_lifecycle_patch_v171 import apply as lifecycle_patch
    lifecycle = lifecycle_patch(fork)
    with Path(log).open('a',encoding='utf-8') as out:
        out.write('LIFECYCLE PATCH v171: '+repr(lifecycle)+'\n')
    from native_lifecycle_death_v173 import apply as death_lifecycle_patch
    death_lifecycle = death_lifecycle_patch(fork)
    with Path(log).open('a',encoding='utf-8') as out:
        out.write('DEATH LIFECYCLE PATCH v173: '+repr(death_lifecycle)+'\n')
    from native_seek_visibility_v174 import apply as seek_visibility_v174
    visibility = seek_visibility_v174(fork)
    with Path(log).open('a',encoding='utf-8') as out:
        out.write('SEEK VISIBILITY PATCH v174: '+repr(visibility)+'\n')
    from native_seek_parity_v175 import apply as parity_patch_v175
    parity = parity_patch_v175(fork)
    with Path(log).open('a',encoding='utf-8') as out:
        out.write('SEEK PARITY PATCH v175: '+repr(parity)+'\n')
    from native_seek_atomic_v176 import apply as atomic_seek_v176
    atomic = atomic_seek_v176(fork)
    with Path(log).open('a',encoding='utf-8') as out:
        out.write('SEEK ATOMIC PRESENTATION v176: '+repr(atomic)+'\n')
    from native_seek_effect_cleanup_v177 import apply as effect_seek_cleanup_v177
    effect_cleanup = effect_seek_cleanup_v177(fork)
    with Path(log).open('a',encoding='utf-8') as out:
        out.write('SEEK EFFECT CLEANUP v177: '+repr(effect_cleanup)+'\n')
    from native_seek_audio_damage_v178 import apply as seek_audio_damage_v178
    cleaned = seek_audio_damage_v178(fork)
    with Path(log).open('a',encoding='utf-8') as out:
        out.write('SEEK AUDIO/DAMAGE CLEANUP v178: '+repr(cleaned)+'\n')
    from native_seek_text_v179 import apply as seek_text_v179
    quiet = seek_text_v179(fork)
    with Path(log).open('a',encoding='utf-8') as out:
        out.write('SEEK TEXT CLEANUP v179: '+repr(quiet)+'\n')
    from native_defiance_wall_skills_v180 import apply as wall_skills_v180
    walls_and_skills = wall_skills_v180(fork)
    with Path(log).open('a',encoding='utf-8') as out:
        out.write('DEFIANCE WALL / SKILLS FIX v180: '+repr(walls_and_skills)+'\n')
    # v182 is an optional offline adaptation of ClassicUO's native map step
    # validator, never replacing the v181 movement path unless explicitly
    # enabled for one recording by the session launcher.
    from native_offline_walker_v182 import apply as native_walk_v182
    walked = native_walk_v182(fork)
    with Path(log).open('a', encoding='utf-8') as out:
        out.write('NATIVE WALK LAB v182: ' + repr(walked) + '\n')
    from native_route_audit_v183 import apply as native_audit_v183
    audited = native_audit_v183(fork)
    with Path(log).open('a', encoding='utf-8') as out:
        out.write('READ-ONLY ROUTE AUDIT v183: ' + repr(audited) + '\n')
    from native_reference_trace_v184 import apply as reference_trace
    with Path(log).open("a", encoding="utf-8") as out:
        out.write("REFERENCE TRACE v184: " + repr(reference_trace(fork)) + "\n")
    from native_historical_elevation_v191 import apply as historical_z
    with Path(log).open("a", encoding="utf-8") as out:
        out.write("HISTORICAL ELEVATION v191: " + repr(historical_z(fork)) + "\n")
    from native_animation_state_v193 import apply as animation_state
    with Path(log).open("a", encoding="utf-8") as out:
        out.write("ANIMATION STATE v193: " + repr(animation_state(fork)) + "\n")
    from native_animation_continuity_v194 import apply as animation_continuity
    with Path(log).open("a", encoding="utf-8") as out:
        out.write("ANIMATION CONTINUITY v194: " + repr(animation_continuity(fork)) + "\n")
    from native_ui_compat_v197 import apply as ui_compat
    with Path(log).open("a", encoding="utf-8") as out:
        out.write("UI COMPAT v197: " + repr(ui_compat(fork)) + "\n")
    from native_health_persistence_v198 import apply as health_persistence
    with Path(log).open("a", encoding="utf-8") as out:
        out.write("HEALTH PERSISTENCE v198: " + repr(health_persistence(fork)) + "\n")
    from native_export_patch_v202 import apply as export_patch_v202
    with Path(log).open("a", encoding="utf-8") as out:
        out.write("NATIVE EXPORT v202: " + repr(export_patch_v202(fork)) + "\n")
    from native_export_integration_v208 import apply as integrated_export
    with Path(log).open("a", encoding="utf-8") as out:
        out.write("INTEGRATED EXPORT v208: " + repr(integrated_export(fork)) + "\n")
    from native_export_gumps_v210 import apply as export_gumps
    with Path(log).open("a", encoding="utf-8") as out:
        out.write("EXPORT GUMPS v210: " + repr(export_gumps(fork)) + "\n")
    from native_preferences_v213 import apply as preferences
    with Path(log).open("a", encoding="utf-8") as out:
        out.write("PREFERENCES v213: " + repr(preferences(fork)) + "\n")
    return fork


def validate_patch_kit(kit):
    """Fail before Git/.NET work if historical source package is incomplete.

    Checks static source references plus the adapters copied by the incremental
    v148/v149 patch stages. This is package integrity, not a substitute for
    a successful Windows compile or visual replay test.
    """
    kit = Path(kit)
    scripts = kit / 'OfflineReplayPatcher'
    adapter = kit / 'OfflineReplayAdapter'
    required_scripts = ('patch_classicuo_offline_v65.py', 'patch_native_release_v146.py',
                        'patch_inspection_v148.py', 'patch_product_v149.py')
    missing = [str(scripts / name) for name in required_scripts
               if not (scripts / name).is_file()]
    if not scripts.is_dir() or not adapter.is_dir():
        raise FileNotFoundError('Incomplete historical patchkit: missing patcher or adapter directory')
    required_adapters = {
        'OfflineInventoryV148.cs',  # from RPV v148 General File Opening Update
        'OfflineGenericLocomotionV148.cs',
        'OfflineGenericStatusV148.cs',
        'OfflineSkillsV148.cs',
        'OfflineNativeSkillsV149.cs',
        'OfflinePlaybackBarV149.cs',
    }
    for script in scripts.glob('patch_*.py'):
        code = script.read_text(encoding='utf-8-sig')
        compile(code, str(script), 'exec')
        # Discover all literal ADAPTER/'file.cs' accesses in historical patches.
        required_adapters.update(re.findall(r"ADAPTER\s*/\s*['\"]([^'\"]+\.cs)['\"]", code))
    missing.extend(str(adapter / name) for name in sorted(required_adapters)
                   if not (adapter / name).is_file())
    if missing:
        raise FileNotFoundError('Incomplete historical patchkit; missing files:\n' +
                                '\n'.join(missing))
    return {'checked_scripts': len(list(scripts.glob('patch_*.py'))),
            'required_adapters': len(required_adapters)}


def rebuild(install_root,test_root,log,kit,cs,report):
    test_root=Path(test_root);test_root.mkdir(parents=True,exist_ok=True)
    log=Path(log);log.write_text('Offline RPV Player v210 gump layout, pinned source recreation\n',encoding='utf-8')
    work_root=test_root/'source-cache';work_root.mkdir(exist_ok=True)
    stage=None
    try:
        validation=validate_patch_kit(kit)
        with log.open('a',encoding='utf-8') as output:
            output.write('SOURCE KIT PREFLIGHT: '+json.dumps(validation,sort_keys=True)+'\n')
        git,dotnet=require_tools()
        source=fetch_source(work_root,git,log,report)
        work=Path(tempfile.mkdtemp(prefix='native-build-',dir=work_root))
        try:
            fork=patch_fork_from_kit(source,work,kit,cs,log,report)
            from remove_imagesharp_experiment import apply as remove_imagesharp
            remove_imagesharp(fork)
            from remove_cuoapi import apply as remove_cuoapi
            remove_cuoapi(fork)
            from native_presentation_v216 import apply as presentation_v216
            presentation_v216(fork)
            from native_presentation_v217 import apply as presentation_v217
            presentation_v217(fork)
            from native_item_labels_v218 import apply as labels_v218
            labels_v218(fork)
            with log.open('a',encoding='utf-8') as output:
                output.write('EXPERIMENT: dependency-free world map PNG cache\n')
            project=fork/'src/ClassicUO.Client/ClassicUO.Client.csproj'
            report('Compiling the isolated native-packet renderer…')
            env={k:v for k,v in os.environ.items() if not k.upper().startswith(('DOTNET_','CORECLR_'))}
            env['DOTNET_CLI_TELEMETRY_OPTOUT']='1'
            command([dotnet,'build','-c','Debug',project,'--nologo','-v','minimal','-p:RestoreIgnoreFailedSources=true'],fork,log,env=env)
            out=fork/'bin/Debug/net10.0'
            if any(p.name.lower()=='cuoapi.dll' for p in out.rglob('*')):raise RuntimeError('Unexpected cuoapi binary')
            deps=json.loads((out/'cuo.deps.json').read_text('utf-8-sig'))
            if any(k.lower().startswith('cuoapi/') for k in deps['libraries']):raise RuntimeError('Unexpected cuoapi dependency')
            if not all((out/n).is_file() for n in REQUIRED):raise RuntimeError('Native renderer compilation did not produce the required files.')
            stage=test_root/('renderer-native-v213-layout-preferences-'+uuid.uuid4().hex)
            # Carry the full native output and dependency libraries, not only
            # cuo.dll/deps/runtimeconfig. This mirrors the proven export build
            # packaging and avoids missing FNA/SDL/native dependencies.
            shutil.copytree(out,stage,ignore=shutil.ignore_patterns('*.pdb','*.log','settings.json','profiles','sessions','*.rpv','*.mp4'))
            cfg={'renderer_slot':stage.name,'manifest':{n:sha(stage/n) for n in REQUIRED},'pinned_revision':REVISION,'format':'RPN1','replay_fidelity_revision':'v213-layout-preferences'}
            config=test_root/'native-v213-layout-preferences-experiment.json'
            temp=config.with_suffix('.tmp')
            temp.write_text(json.dumps(cfg,indent=2)+'\n',encoding='utf-8')
            os.replace(temp,config)
            report('Native renderer compiled and verified.')
            return stage/'cuo.dll'
        finally:
            shutil.rmtree(work,ignore_errors=True)
    except Exception as exc:
        if stage:shutil.rmtree(stage,ignore_errors=True)
        with log.open('a',encoding='utf-8') as out:out.write('\n'+traceback.format_exc()+'\n')
        raise RuntimeError(f'Native experiment build did not complete: {exc}\n\nDiagnostic log: {log}') from exc
