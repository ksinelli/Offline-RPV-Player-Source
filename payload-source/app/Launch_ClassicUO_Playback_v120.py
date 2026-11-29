"""Launch v120 reconstructed endpoint playback and live coordinate verification; existing v120 sound/effect/animation-enabled native client."""
import argparse
import hashlib
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import traceback

ROOT = Path(__file__).resolve().parent
def select_build():
    candidates = [d for d in ROOT.glob('classicuo_build_v120*') if d.is_dir()]
    for d in sorted(candidates, key=lambda x: x.stat().st_mtime, reverse=True):
        log = d / 'build_v120_log.txt'
        dll = d / 'ClassicUO_RPV_experimental/bin/Debug/net10.0/cuo.dll'
        if log.is_file() and dll.is_file() and 'BUILD PASSED.' in log.read_text(encoding='utf-8-sig', errors='replace'):
            return d
    return ROOT / 'classicuo_build_v120'

BUILD = select_build()
FORK = BUILD / 'ClassicUO_RPV_experimental'
DLL = FORK / 'bin' / 'Debug' / 'net10.0' / 'cuo.dll'
SNAP = ROOT / 'analysis/classicuo_full_v66/bootstrap.json'
CLIP = ROOT / 'analysis/movement_reconstruction_v108/clip_status_text.json'
TIMELINE_SHA = '8cb89683e1b040ac766116df27d5a0a4d871ad41a4184d2b614c5b616973e11c'
CLIP_SHA = '55233a7048b36b3eb87c3b2a1a4b9084e3c2c3e49b932b83cbb0a20b632c1371'
DEFAULT_ASSETS = Path(r'C:\Program Files (x86)\Electronic Arts\Ultima Online Classic')
SNAP_SHA = '45f89241aaeea14c4adba719465f67cadec172efec56ef5b0aca7eae3ea1fab5'
RUN = BUILD / 'offline_launch_xyz_v120'
LOG = RUN / 'offline_launch_log.txt'

def validate_build(clip=CLIP, clip_sha=CLIP_SHA):
    report = json.loads((BUILD / 'patch_v120_report.json').read_text(encoding='utf-8-sig'))
    if report.get('operation') != 'copy_and_patch' or report.get('sound_overlay') != 'v101' or report.get('effects_overlay') != 'v102' or report.get('animations_overlay') != 'v103' or report.get('deaths_overlay') != 'v104' or report.get('corpses_overlay') != 'v105' or report.get('midpoints_overlay') != 'v106' or report.get('diagnostics_overlay') != 'v107' or report.get('status_text_overlay') != 'v108' or report.get('presentation_overlay') != 'v109' or report.get('remote_sprite_overlay') != 'v110' or report.get('local_sprite_overlay') != 'v111' or report.get('inferred_running_overlay') != 'v113' or report.get('corner_running_overlay') != 'v114' or report.get('legacy_status_ghost_overlay') != 'v116' or report.get('inventory_overlay') != 'v119' or report.get('landmark_overlay') != 'v120' or report.get('compiled') is not True:
        raise ValueError('Expected the successful v120 copy-and-patch report.')
    for key, rel in [('mouse','Input/Mouse.cs'), ('viewport','Game/UI/Gumps/WorldViewportGump.cs'), ('controller','GameController.cs'), ('scene','Game/Scenes/GameScene.cs'), ('netclient','Network/NetClient.cs'), ('entity','Game/GameObjects/Entity.cs'), ('world','Game/World.cs')]:
        path = FORK / 'src' / 'ClassicUO.Client' / rel
        if hashlib.sha256(path.read_bytes()).hexdigest() != report['patched_hashes'][key]:
            raise ValueError(f'Patched source does not match report: {path}')
    transport = FORK / 'src/ClassicUO.Client/Game/OfflineReplay/OfflineClipPlayerV62.cs'
    if hashlib.sha256(transport.read_bytes()).hexdigest() != report['clip_player_sha256']:
        raise ValueError('Playback transport source does not match the v120 patch report.')
    importer = FORK / 'src/ClassicUO.Client/Game/OfflineReplay/OfflineBootstrapWorldImporter.cs'
    if hashlib.sha256(importer.read_bytes()).hexdigest() != report['importer_sha256']:
        raise ValueError('Sound importer source does not match v120 report')
    if 'BUILD PASSED.' not in (BUILD / 'build_v120_log.txt').read_text(encoding='utf-8-sig',errors='replace'):
        raise ValueError('Successful v120 build log not found.')
    midpoint_source = FORK / 'src/ClassicUO.Client/Game/OfflineReplay/OfflineObservedMidpointsV106.cs'
    if hashlib.sha256(midpoint_source.read_bytes()).hexdigest() != report['midpoint_source_sha256']:
        raise ValueError('Midpoint source does not match build report')
    for key, rel in [('mobile_view_sha256','Game/GameObjects/Views/MobileView.cs'), ('message_manager_sha256','Game/Managers/MessageManager.cs'), ('visibility_source_sha256','Game/OfflineReplay/OfflineCtfVisibilityV109.cs'), ('remote_sprite_source_sha256','Game/OfflineReplay/OfflineRemoteSpritesV110.cs'), ('local_sprite_source_sha256','Game/OfflineReplay/OfflineLocalSpritesV111.cs'), ('inferred_running_source_sha256','Game/OfflineReplay/OfflineLocalRunningV113.cs'), ('corner_running_source_sha256','Game/OfflineReplay/OfflineLocalRunningV114.cs'), ('terminal_running_source_sha256','Game/OfflineReplay/OfflineLocalRunningV115.cs'), ('legacy_status_source_sha256','Game/OfflineReplay/OfflineLegacyStatusV116.cs'), ('ghost_running_source_sha256','Game/OfflineReplay/OfflineGhostRunningV116.cs'), ('mobile_status_sha256','Game/GameObjects/Mobile.cs'), ('healthbar_sha256','Game/UI/Gumps/HealthBarGump.cs')]:
        p = FORK / 'src/ClassicUO.Client' / rel
        if hashlib.sha256(p.read_bytes()).hexdigest() != report[key]:
            raise ValueError('Presentation source does not match build report: '+str(p))
    for key, rel in [('inventory_actions_sha256','Game/GameActions.cs'),('inventory_source_sha256','Game/OfflineReplay/OfflineInventoryV119.cs'),('inventory_container_sha256','Game/UI/Gumps/ContainerGump.cs')]:
        p = FORK / 'src/ClassicUO.Client' / rel
        if hashlib.sha256(p.read_bytes()).hexdigest() != report[key]: raise ValueError('Inventory source checksum mismatch: '+str(p))
    landmark = FORK / 'src/ClassicUO.Client/Game/OfflineReplay/OfflineLandmarksV120.cs'
    if hashlib.sha256(landmark.read_bytes()).hexdigest() != report['landmark_source_sha256']: raise ValueError('Landmark source checksum mismatch')
    mode = FORK / 'src/ClassicUO.Client/Game/OfflineReplay/OfflineReplayMode.cs'
    expected_mode = ROOT / 'integration/classicuo/OfflineReplayPatcher/OfflineReplayMode.cs'
    if mode.read_bytes() != expected_mode.read_bytes():
        raise ValueError('Offline replay mode guard does not match the verified source.')
    for p in (DLL, DLL.with_name('cuo.runtimeconfig.json'), SNAP):
        if not p.is_file():
            raise FileNotFoundError(p)
    if hashlib.sha256(clip.read_bytes()).hexdigest() != clip_sha:
        raise ValueError("Unexpected clip checksum")
    if hashlib.sha256(SNAP.read_bytes()).hexdigest() != SNAP_SHA:
        raise ValueError('Unexpected full-recording bootstrap checksum')
    snapshot = json.loads(SNAP.read_text(encoding='utf-8'))
    if snapshot.get('server_connection_required') is not False or snapshot.get('time_ms') != 0:
        raise ValueError('Expected the local zero-second bootstrap snapshot.')

def make_settings(assets, version, profiles):
    return {'ultimaonlinedirectory':str(assets), 'clientversion':version, 'profilespath':str(profiles), 'username':'', 'password':'', 'ip':'127.0.0.1', 'port':2593, 'autologin':False, 'reconnect':False, 'saveaccount':False, 'login_music':False, 'plugins':[], 'lang':'ENU', 'fps':30, 'is_win_maximized':True, 'screen_scale':1.0}

def select_asset_version(assets, settings):
    """Use ClassicUO's native EXE detector; do not guess the recording version.

    An asset-only directory can reuse an explicit version saved by the earlier
    successful launcher for that same directory. Never transfer that version
    to a different set of assets.
    """
    if (assets / 'client.exe').is_file():
        return '', 'automatic from local client.exe (read as data, not executed)'
    if settings.is_file():
        previous = json.loads(settings.read_text(encoding='utf-8-sig'))
        old_path = previous.get('ultimaonlinedirectory')
        old_version = previous.get('clientversion')
        if isinstance(old_path, str) and old_path and Path(old_path).resolve() == assets.resolve() and isinstance(old_version, str) and old_version.strip():
            return old_version.strip(), 'reusing version saved for this same asset directory'
    raise ValueError('This asset folder has no client.exe and no saved matching asset version. Select the complete original UO installation folder. The RPV recording version is not required.')


def archive_log(log):
    if log.is_file():
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        dest = log.with_name(f'{log.stem}_{stamp}{log.suffix}')
        shutil.copy2(log, dest)
        return dest
    return None


def main():
    global RUN, LOG
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--assets', type=Path, default=DEFAULT_ASSETS, help='Optional UO asset-directory override')
    parser.add_argument('--unresolved', choices=['legacy','hold'], default='legacy', help='Legacy pathfinder (default) or explicitly uncertain stationary display until resync')
    parser.add_argument('--preflight', action='store_true', help='Validate build and recording without starting the renderer')
    parser.add_argument('--death-preview', action='store_true', help='Experimental native dying actors, disabled by default')
    parser.add_argument('--observed-phases', action='store_true', help='Sparse measured OBS midpoint diagnostic; not a complete historical timing schedule')
    parser.add_argument('--show-garbage-collectors', action='store_true', help='Diagnostic: display four confirmed invisible CTF cleanup entities')
    parser.add_argument('--smoke', action='store_true', help='Run automated native diagnostics and exit; no visual verification')
    parser.add_argument('--remote-sprites', action='store_true', help='Conditional remote sprite compatibility experiment; not historical timing')
    parser.add_argument('--local-observed-sprites', action='store_true', help='Sparse local sprite observations, not a full locomotion schedule')
    parser.add_argument('--inferred-running', action='store_true', help='Opt-in Arch Enemy probable-running hypothesis; candidate 100ms clock, not historical timing')
    options = parser.parse_args()
    if options.inferred_running and (options.unresolved != 'legacy' or options.smoke): parser.error('Running hypothesis requires normal verified feed and manual playback')
    if options.local_observed_sprites and (options.unresolved != 'legacy' or options.smoke): parser.error('Local sprite experiment requires verified feed and manual playback')
    if options.remote_sprites and (options.unresolved != 'legacy' or options.smoke): parser.error('Remote sprite experiment requires normal verified feed and manual playback')
    if options.smoke and (options.unresolved != 'legacy' or options.preflight): parser.error('Smoke test requires normal playback and no preflight')
    if options.observed_phases and options.unresolved != 'legacy': parser.error('Observed phase track requires the original verified feed')
    clip, clip_sha = CLIP, CLIP_SHA
    RUN.mkdir(parents=True, exist_ok=True)
    archive = archive_log(LOG)
    with LOG.open('w', encoding='utf-8', buffering=1) as log:
        def say(s):
            print(s, flush=True); log.write(s+'\n')
        try:
            say('Offline RPV v120 - integrated XYZ endpoint playback, isolated v120 sound/effect/animation-enabled native client')
            if archive: say('Prior launch log preserved: '+str(archive))
            if not DLL.is_file():
                raise RuntimeError('No compiled client found. Run Build_ClassicUO_Playback_v120.bat first (restore may require internet).')
            validate_build(clip, clip_sha)
            from native_position_monitor_v100 import verify_feed, make_hold_feed, Monitor
            timeline_path = ROOT / 'analysis/movement_reconstruction_v85/position_timeline.json'
            if hashlib.sha256(timeline_path.read_bytes()).hexdigest() != TIMELINE_SHA:
                raise ValueError('Movement timeline checksum mismatch')
            entries = json.loads(timeline_path.read_text(encoding='utf-8'))
            player = json.loads(SNAP.read_text(encoding='utf-8'))['world']['player_serial']
            feed = json.loads(clip.read_text(encoding='utf-8'))
            hold = options.unresolved == 'hold'
            if hold:
                make_hold_feed(feed,entries,player)
                clip = RUN / 'clip_uncertain_hold.json'
                clip.write_text(json.dumps(feed,separators=(',',':')),encoding='utf-8')
                clip_sha=hashlib.sha256(clip.read_bytes()).hexdigest()
            track, counts = verify_feed(feed,entries,player,hold)
            from source.rpv_landmark_corrections_v120 import adjust_monitor
            correction_bytes = (ROOT / 'analysis/movement_reconstruction_v120/report.json').read_bytes()
            if hashlib.sha256(correction_bytes).hexdigest() != '7561e71fbd0385dc3c4cc938d6a97ab32acdf8998a44f603feeba04324481a7b': raise ValueError('Correction report checksum mismatch')
            correction_report = json.loads(correction_bytes)
            if correction_report['clip_sha256'] != CLIP_SHA: raise ValueError('Correction report identity mismatch')
            track = adjust_monitor(track, entries, correction_report)
            from native_smoke_v107 import PacketPrefix, run_smoke
            prefix = PacketPrefix(feed['events']) if options.smoke else None
            del feed
            say('Verified presentation endpoints: '+str(counts)); say('1,098 sound, 1,288 effect and 1,636 character animation triggers; native compatibility timing. Transients clear on pause/seek. No inferred historical locomotion timing.')
            observed = ROOT / 'analysis/movement_reconstruction_v109/observed_midpoints.json'
            observed_sha = '71f2b1edfd75c8f87efa94e543ec4cef296f2889c33a42c98b443430bdc3eba2'
            if options.observed_phases:
                if hashlib.sha256(observed.read_bytes()).hexdigest() != observed_sha: raise ValueError('Observed midpoint checksum mismatch')
                say('Optional sparse midpoint preview: 10 windows, estimated video alignment, no extrapolation.')
            remote = ROOT / 'analysis/movement_reconstruction_v110/remote_sprite_track.json'
            remote_sha = 'bbfc866403ba89a1961ba0d939fbb03e6924b89d87ed8dcd9bf2e416ddd73263'
            if options.remote_sprites and hashlib.sha256(remote.read_bytes()).hexdigest() != remote_sha: raise ValueError('Remote sprite track digest mismatch')
            local = ROOT / 'analysis/movement_reconstruction_v111/local_observed_sprite_track.json'
            local_sha = 'cdfa89072a81e300a8a15e2f733766a6ee810838e3aaf0cb4fa9e3cab3649913'
            if options.local_observed_sprites and hashlib.sha256(local.read_bytes()).hexdigest() != local_sha: raise ValueError('Local sprite track digest mismatch')
            inferred = ROOT / 'analysis/movement_reconstruction_v120/local_terminal_track.json'
            inferred_sha = '86fbc0a45ef89ff3c0a70b3ef3a54f931223f32c0cfb85f02b2f8b3c782e2856'
            if options.inferred_running and hashlib.sha256(inferred.read_bytes()).hexdigest() != inferred_sha: raise ValueError('Inferred running track digest mismatch')
            inventory = ROOT / 'analysis/movement_reconstruction_v117/inventory_track.json'
            if hashlib.sha256(inventory.read_bytes()).hexdigest() != 'c999f154db6faf3106b857899e8876a13166c9edf89ce6780acb27fa09f05b0a': raise ValueError('Inventory track digest mismatch')
            if hold: raise ValueError('Native inventory currently requires the verified legacy fallback feed')
            if options.preflight:
                say('Preflight passed; renderer not launched.'); return 0
            dotnet = shutil.which('dotnet')
            if not dotnet: raise RuntimeError('dotnet not found on PATH')
            assets = options.assets.resolve()
            if not (assets / 'tiledata.mul').is_file():
                raise ValueError(f'UO assets not found at {assets}. Use --assets "C:\\path\\to\\Ultima Online" to override.')
            say('Selected local assets automatically: ' + str(assets))
            settings = RUN / 'settings.json'
            version, version_source = select_asset_version(assets, settings if settings.is_file() else BUILD / 'offline_launch_test/settings.json')
            say('Asset version selection: '+version_source)
            say('Experimental reconstructed XYZ: 2353 endpoint-matched directional events; nine additional scoped ghost candidates; 374 original unresolved, policy=' + options.unresolved + '. Not historical animation, Windows runtime unverified.')
            say('Offline replay mode is mandatory: loopback settings, plugins disabled, no login, network polling disabled. For additional protection, disconnect networking; full network-path audit is not complete.')
            profiles = RUN / 'profiles'; profiles.mkdir(exist_ok=True)
            settings.write_text(json.dumps(make_settings(assets, version, profiles),indent=2), encoding='utf-8')
            control = RUN / ('control_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f')); control.mkdir();
            env = {k:v for k,v in os.environ.items() if not k.startswith('CUO_RPV_')}; env.update(CUO_RPV_CONTROL=str(control),CUO_RPV_OFFLINE='1',CUO_RPV_BOOTSTRAP=str(SNAP),CUO_RPV_CLIP=str(clip),CUO_RPV_CLIP_SHA256=clip_sha,DOTNET_CLI_TELEMETRY_OPTOUT='1')
            env.update(CUO_RPV_INVENTORY=str(inventory))
            if options.observed_phases: env.update(CUO_RPV_OBSERVED_PHASES='1', CUO_RPV_OBSERVED_TRACK=str(observed), CUO_RPV_OBSERVED_SHA256=observed_sha)
            if options.remote_sprites:
                env.update(CUO_RPV_REMOTE_SPRITES='1', CUO_RPV_REMOTE_TRACK=str(remote), CUO_RPV_REMOTE_SHA256=remote_sha)
                say('REMOTE SPRITE EXPERIMENT: only recorded remote walk/run modes; hypothetical 62ms clock, not historical timing; no coordinate change.')
            if options.local_observed_sprites:
                env.update(CUO_RPV_LOCAL_SPRITES='1', CUO_RPV_LOCAL_TRACK=str(local), CUO_RPV_LOCAL_SHA256=local_sha)
                say('LOCAL OBSERVED SPRITE EXPERIMENT: sparse measured candidate frames, estimated video clock, no extrapolation.')
            if options.inferred_running:
                env.update(CUO_RPV_INFERRED_RUN_SPRITES='1', CUO_RPV_INFERRED_RUN_TRACK=str(inferred), CUO_RPV_INFERRED_RUN_SHA256=inferred_sha)
                say('LOCAL RUNNING TERMINAL HYPOTHESIS: 1479 living windows plus 70 conditional ghost windows, user recollection probable, 100ms candidate sprite clock, not verified historical timing; no coordinate change.')
            if options.death_preview: env['CUO_RPV_DEATH_PREVIEW']='1'
            if options.show_garbage_collectors: env['CUO_RPV_SHOW_GARBAGE_COLLECTORS']='1'
            say('CTF collector visibility override: '+str(options.show_garbage_collectors)+'; spell text uses recorded literal presentation.')
            say('Optional native death preview: '+str(options.death_preview))
            cmd = [dotnet,str(DLL),'-settings',str(settings),'-no_server_ping']
            say('Use playback controls, or F8 to play/pause and F9 to fit the viewport in the client.'); say('Clip: '+str(clip)); say('Snapshot: '+str(SNAP)); say('Assets: '+str(assets)); say('Asset version: '+(version or '(automatic)')); say('Command: '+subprocess.list2cmdline(cmd))
            with subprocess.Popen(cmd,cwd=DLL.parent,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace') as child:
                try:
                    from playback_controls_v120 import run_controls
                    import threading
                    def drain():
                        for line in child.stdout:
                            say(line.rstrip('\r\n'))
                    reader = threading.Thread(target=drain, daemon=True)
                    reader.start()
                    monitor=Monitor(track,control / 'position_audit.jsonl')
                    if options.smoke:
                        try:
                            run_smoke(control, child, monitor, prefix)
                        finally:
                            if child.poll() is None: child.terminate()
                            child.wait(); reader.join()
                        say('Automated native smoke test passed; renderer closed deliberately. Visual verification still required.')
                        return 0
                    run_controls(control, child, monitor)
                    say('Native position samples: '+str(dict(monitor.counts)))
                    rc=child.wait(); reader.join()
                except BaseException:
                    if child.poll() is None: child.terminate()
                    child.wait(); raise
            say(f'Client exit code: {rc}'); return rc
        except Exception:
            say(traceback.format_exc()); return 1
        finally:
            say('Diagnostic log: '+str(LOG))
if __name__ == '__main__':
    sys.exit(main())
