"""Shared validation for the two prepared native regression recordings."""
import hashlib,json,os
from pathlib import Path
ROOT=Path(__file__).resolve().parent
DATA={
 'arch':('analysis/classicuo_full_v66/bootstrap.json','analysis/movement_reconstruction_v108/clip_status_text.json','45f89241aaeea14c4adba719465f67cadec172efec56ef5b0aca7eae3ea1fab5','55233a7048b36b3eb87c3b2a1a4b9084e3c2c3e49b932b83cbb0a20b632c1371',46109,917423,2727,523245),
 'pink':('analysis/movement_reconstruction_v135/pink/bootstrap.json','analysis/movement_reconstruction_v136/clip_housing_ack_mounts.json','4ede140e92d2c6761bcdd423cfa9695d8db36016777be6748864fb4056ce09b6','21d9150c58b26cc28e5f6dd13ccd9941ef2a55b6bbdcd9dbc4e56b317bf4e9cf',24993,673640,2724,126163),
}
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def select_build(root=ROOT):
    def ready(d):
        try:
            return (d/'ClassicUO_RPV_experimental/bin/Debug/net10.0/cuo.dll').is_file() and json.loads((d/'patch_v137_report.json').read_text(encoding='utf-8-sig')).get('compiled') is True and 'BUILD PASSED.' in (d/'build_v137_log.txt').read_text(encoding='utf-8-sig')
        except (OSError,ValueError):return False
    choices=[d for d in root.glob('classicuo_build_v137*') if d.is_dir() and ready(d)]
    if not choices:raise FileNotFoundError('No successful v137 build. Run Build_ClassicUO_Playback_v137.bat first.')
    return max(choices,key=lambda d:d.stat().st_mtime)
def validate_build(build):
    fork=build/'ClassicUO_RPV_experimental';report=json.loads((build/'patch_v137_report.json').read_text(encoding='utf-8-sig'))
    if report.get('release')!='v137' or report.get('source_overlay')!='v136' or report.get('compiled') is not True or 'BUILD PASSED.' not in (build/'build_v137_log.txt').read_text(encoding='utf-8-sig'):raise ValueError('Incomplete v137 build')
    required={'Game/OfflineReplay/OfflineBootstrapWorldImporter.cs','Game/OfflineReplay/OfflineClipPlayerV62.cs','Game/OfflineReplay/OfflineMountedLocomotionV136.cs','Game/GameObjects/MobileAnimation.cs','Network/PacketHandlers.cs','Game/OfflineReplay/OfflineReplayMode.cs'}
    manifest=report['source_manifest']; prefix='src/ClassicUO.Client/'
    if not {prefix+r for r in required}<=set(manifest):raise ValueError('Missing required patched source')
    if set(report['output_manifest'])!={'bin/Debug/net10.0/'+n for n in ('cuo.dll','cuo.runtimeconfig.json','cuo.deps.json')}:raise ValueError('Missing compiled output manifest')
    for rel,expected in {**manifest,**report['output_manifest']}.items():
        p=fork/rel
        if not p.resolve().is_relative_to(fork.resolve()) or digest(p)!=expected:raise ValueError('Build checksum mismatch: '+str(p))
    if (fork/(prefix+'Game/OfflineReplay/OfflineReplayMode.cs')).read_bytes()!=(ROOT/'integration/classicuo/OfflineReplayPatcher/OfflineReplayMode.cs').read_bytes():raise ValueError('Offline guard mismatch')
    return fork/'bin/Debug/net10.0/cuo.dll'
def validate_data(name):
    snap,clip,ss,cs,n,end,steps,player=DATA[name];snap=ROOT/snap;clip=ROOT/clip
    if digest(snap)!=ss or digest(clip)!=cs:raise ValueError('Prepared feed checksum mismatch: '+name)
    b=json.loads(snap.read_bytes());c=json.loads(clip.read_bytes())
    if b['server_connection_required'] is not False or b['time_ms']!=0 or b['world']['player_serial']!=player or c['bootstrap_sha256']!=ss or c['schema']!='offline-rpv-native-clip/1' or c['initial_packet_index']!=0 or c['start_ms']!=0 or c['end_ms']!=end or len(c['events'])!=n:raise ValueError('Feed identity mismatch: '+name)
    prev=0;count=0;house=0;mount=0;ack=0
    for i,e in enumerate(c['events']):
        if e['index']!=i or not prev<=e['time_ms']<=end or e['kind']!='delta':raise ValueError('Bad event order')
        prev=e['time_ms'];count+=e.get('recorded_packet_id',e['packet_id'])==0x97;house+='recorded_house' in e;mount+=len(e.get('mounted_locomotion',[]));ack+='ack_reconstruction' in e
        if name=='pink' and 'recorded_packet_id' in e:raise ValueError('Unexpected Arch Enemy coordinate overlay')
    if count!=steps or (name=='pink' and (house,mount,ack)!=(4,4302,993)):raise ValueError(f'Annotation/movement count mismatch {(count,house,mount,ack)}')
    return snap,clip,cs,dict(events=n,directions=count,house=house,mount=mount,ack=ack)
def pink_environment(snap,clip,sha,control,environ=None):
    env={k:v for k,v in (os.environ if environ is None else environ).items() if not k.upper().startswith('CUO_RPV_')}
    env.update(CUO_RPV_OFFLINE='1',CUO_RPV_BOOTSTRAP=str(snap),CUO_RPV_CLIP=str(clip),CUO_RPV_CLIP_SHA256=sha,CUO_RPV_CONTROL=str(control),DOTNET_CLI_TELEMETRY_OPTOUT='1')
    return env
