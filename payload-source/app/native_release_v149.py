"""Release validation for v149; original Arch Enemy feed remains unchanged."""
import json
from native_release_v146 import ROOT,digest,validate_data as validate_base_data,pink_environment as base_env
def select_build(root=ROOT):
    def ready(d):
        try:
            return (d/'ClassicUO_RPV_experimental/bin/Debug/net10.0/cuo.dll').is_file() and json.loads((d/'patch_v149_report.json').read_text(encoding='utf-8-sig')).get('compiled') is True and 'BUILD PASSED.' in (d/'build_v149_log.txt').read_text(encoding='utf-8-sig')
        except (OSError,ValueError):return False
    choices=[d for d in root.glob('classicuo_build_v149*') if d.is_dir() and ready(d)]
    if not choices:raise FileNotFoundError('No successful v149 build. Run Build_ClassicUO_Playback_v149.bat first.')
    return max(choices,key=lambda d:d.stat().st_mtime)
def validate_build(build):
    fork=build/'ClassicUO_RPV_experimental';report=json.loads((build/'patch_v149_report.json').read_text(encoding='utf-8-sig'))
    if report.get('product_hotfix')!=149 or report.get('release')!='v149' or report.get('source_overlay')!='v149' or report.get('compiled') is not True or 'BUILD PASSED.' not in (build/'build_v149_log.txt').read_text(encoding='utf-8-sig'):raise ValueError('Incomplete v149 build')
    required={'Game/OfflineReplay/OfflineBootstrapWorldImporter.cs','Game/OfflineReplay/OfflineClipPlayerV62.cs','Game/OfflineReplay/OfflineMountedLocomotionV136.cs','Game/GameObjects/MobileAnimation.cs','Network/PacketHandlers.cs','Game/OfflineReplay/OfflineReplayMode.cs','Game/OfflineReplay/OfflineVisibilityV146.cs','Game/GameObjects/Mobile.cs','Game/GameObjects/Views/MobileView.cs','Game/OfflineReplay/OfflineInventoryV119.cs','Game/GameActions.cs','Game/UI/Gumps/HealthBarGump.cs','Game/Managers/DelayedObjectClickManager.cs','Game/OfflineReplay/OfflinePlaybackBarV149.cs','Game/UI/Gumps/StandardSkillsGump.cs'}
    manifest=report['source_manifest']; prefix='src/ClassicUO.Client/'
    if not {prefix+r for r in required}<=set(manifest):raise ValueError('Missing required patched source')
    if set(report['output_manifest'])!={'bin/Debug/net10.0/'+n for n in ('cuo.dll','cuo.runtimeconfig.json','cuo.deps.json')}:raise ValueError('Missing compiled output manifest')
    for rel,expected in {**manifest,**report['output_manifest']}.items():
        p=fork/rel
        if not p.resolve().is_relative_to(fork.resolve()) or digest(p)!=expected:raise ValueError('Build checksum mismatch: '+str(p))
    if (fork/(prefix+'Game/OfflineReplay/OfflineReplayMode.cs')).read_bytes()!=(ROOT/'integration/classicuo/OfflineReplayPatcher/OfflineReplayMode.cs').read_bytes():raise ValueError('Offline guard mismatch')
    return fork/'bin/Debug/net10.0/cuo.dll'

