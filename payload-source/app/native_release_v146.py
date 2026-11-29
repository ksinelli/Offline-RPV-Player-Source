"""Release validation for v146; original Arch Enemy feed remains unchanged."""
import json
from native_release_v137 import ROOT,digest,validate_data as validate_base_data,pink_environment
def select_build(root=ROOT):
    def ready(d):
        try:
            return (d/'ClassicUO_RPV_experimental/bin/Debug/net10.0/cuo.dll').is_file() and json.loads((d/'patch_v146_report.json').read_text(encoding='utf-8-sig')).get('compiled') is True and 'BUILD PASSED.' in (d/'build_v146_log.txt').read_text(encoding='utf-8-sig')
        except (OSError,ValueError):return False
    choices=[d for d in root.glob('classicuo_build_v146*') if d.is_dir() and ready(d)]
    if not choices:raise FileNotFoundError('No successful v146 build. Run Build_ClassicUO_Playback_v146.bat first.')
    return max(choices,key=lambda d:d.stat().st_mtime)
def validate_build(build):
    fork=build/'ClassicUO_RPV_experimental';report=json.loads((build/'patch_v146_report.json').read_text(encoding='utf-8-sig'))
    if report.get('release')!='v146' or report.get('source_overlay')!='v146' or report.get('compiled') is not True or 'BUILD PASSED.' not in (build/'build_v146_log.txt').read_text(encoding='utf-8-sig'):raise ValueError('Incomplete v146 build')
    required={'Game/OfflineReplay/OfflineBootstrapWorldImporter.cs','Game/OfflineReplay/OfflineClipPlayerV62.cs','Game/OfflineReplay/OfflineMountedLocomotionV136.cs','Game/GameObjects/MobileAnimation.cs','Network/PacketHandlers.cs','Game/OfflineReplay/OfflineReplayMode.cs','Game/OfflineReplay/OfflineVisibilityV146.cs','Game/GameObjects/Mobile.cs','Game/GameObjects/Views/MobileView.cs'}
    manifest=report['source_manifest']; prefix='src/ClassicUO.Client/'
    if not {prefix+r for r in required}<=set(manifest):raise ValueError('Missing required patched source')
    if set(report['output_manifest'])!={'bin/Debug/net10.0/'+n for n in ('cuo.dll','cuo.runtimeconfig.json','cuo.deps.json')}:raise ValueError('Missing compiled output manifest')
    for rel,expected in {**manifest,**report['output_manifest']}.items():
        p=fork/rel
        if not p.resolve().is_relative_to(fork.resolve()) or digest(p)!=expected:raise ValueError('Build checksum mismatch: '+str(p))
    if (fork/(prefix+'Game/OfflineReplay/OfflineReplayMode.cs')).read_bytes()!=(ROOT/'integration/classicuo/OfflineReplayPatcher/OfflineReplayMode.cs').read_bytes():raise ValueError('Offline guard mismatch')
    return fork/'bin/Debug/net10.0/cuo.dll'

PINK_SHA='84a89351229daaad59d3d1ea8cf2139c369efa5482dd5bc400cce99666236667'
def validate_data(name):
    snap,base,sha,counts=validate_base_data(name)
    if name!='pink':return snap,base,sha,counts
    clip=ROOT/'analysis/movement_reconstruction_v146/clip_pink_v146.json'
    if digest(clip)!=PINK_SHA:raise ValueError('v146 preview checksum mismatch')
    original=json.loads(base.read_bytes()); revised=json.loads(clip.read_bytes()); active=set(); hidden=shown=retired=0
    if original.keys()!=revised.keys() or any(original[k]!=revised[k] for k in original if k!='events') or len(original['events'])!=len(revised['events']):raise ValueError('v146 feed identity mismatch')
    for a,b in zip(original['events'],revised['events']):
        b=dict(b);changes=b.pop('visibility_v146',None)
        if changes:
            h=set(changes['hide']);s=set(changes['show'])
            if not s<=active or h&(active-s) or 126163 in h:raise ValueError('Invalid visibility lifecycle')
            active.difference_update(s);active.update(h);hidden+=len(h);shown+=len(s)
        old=a['items_remove']; new=b['items_remove']
        if new[:len(old)]!=old:raise ValueError('Recorded removals changed')
        retired+=len(new)-len(old);b['items_remove']=old
        if a!=b:raise ValueError('Original event changed')
    if active or (hidden,shown,retired)!=(118,118,45):raise ValueError('v146 annotation counts mismatch')
    return snap,clip,PINK_SHA,counts|dict(visibility_spans=hidden,wall_retirements=retired)
