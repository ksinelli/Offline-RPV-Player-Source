#!/usr/bin/env python3
"""Fail-closed source patch for a local ClassicUO checkout.

Creates a distinct *experimental* fork; never edits the input checkout.
Targets source anchors verified against the actual user checkout ee79d7ebc1cc0e53ff84fe6cae17d389e2737f93.
The output MUST be compiled and run on a machine with .NET 10 and full sources.
This patch is not proof that an offline ClassicUO renderer already works.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
from typing import Dict

HERE = Path(__file__).resolve().parent
TARGETS = {
    'controller': Path('src/ClassicUO.Client/GameController.cs'),
    'scene': Path('src/ClassicUO.Client/Game/Scenes/GameScene.cs'),
    'netclient': Path('src/ClassicUO.Client/Network/NetClient.cs'),
    'entity': Path('src/ClassicUO.Client/Game/GameObjects/Entity.cs'),
    'world': Path('src/ClassicUO.Client/Game/World.cs'),
    'props': Path('src/Directory.Build.props'),
    'project': Path('src/ClassicUO.Client/ClassicUO.Client.csproj'),
}
SDK_TARGET = '<TargetFramework>net10.0</TargetFramework>'


def once(s: str, old: str, replacement: str, name: str) -> str:
    count = s.count(old)
    if count != 1:
        raise ValueError(f"{name}: expected exactly one anchor, found {count}: {old[:90]!r}")
    return s.replace(old, replacement, 1)


def patch_controller(s: str) -> str:
    s = once(s, 'using ClassicUO.Game.Scenes;',
             'using ClassicUO.Game.Scenes;\nusing ClassicUO.Game.OfflineReplay;', 'controller imports')
    old = '''            Settings.GlobalSettings.Encryption = (byte) NetClient.Socket.Load(UO.FileManager.Version, (EncryptionType) Settings.GlobalSettings.Encryption);

            Log.Trace("Loading plugins...");
            PluginHost?.Initialize();

            foreach (string p in Settings.GlobalSettings.Plugins)
            {
                Plugin.Create(p);
            }
            _pluginsInitialized = true;'''
    new = '''            if (!OfflineReplayMode.Enabled)
            {
                Settings.GlobalSettings.Encryption = (byte) NetClient.Socket.Load(UO.FileManager.Version, (EncryptionType) Settings.GlobalSettings.Encryption);
                Log.Trace("Loading plugins...");
                PluginHost?.Initialize();
                foreach (string p in Settings.GlobalSettings.Plugins)
                    Plugin.Create(p);
                _pluginsInitialized = true;
            }
            else
            {
                // Initialize the packet length table only; Load does not create a transport.
                NetClient.Socket.Load(UO.FileManager.Version, (EncryptionType) 0);
                Log.Trace("Offline RPV: local packet definitions initialized; connection and plugins disabled");
            }'''
    s = once(s, old, new, 'controller live-socket initialization')
    s = once(s, '            SetScene(new LoginScene(UO.World));', '''            if (OfflineReplayMode.Enabled)
            {
                // Intentionally no login or server connection. This is a static
                // first-scene bootstrap, not yet the timed ClassicUO replay.
                ProfileManager.Load("OfflineReplay", "offline-rpv", "RecordedPlayer");
                // Stable initial viewport, independent of the live profile defaults.
                ProfileManager.CurrentProfile.DefaultScale = 1f;
                ProfileManager.CurrentProfile.GameWindowFullSize = false;
                ProfileManager.CurrentProfile.GameWindowLock = false;
                ProfileManager.CurrentProfile.GameWindowPosition = new Point(312, 12);
                ProfileManager.CurrentProfile.GameWindowSize = new Point(932, 704);
                OfflineBootstrapWorldImporter importer = new(UO.World);
                importer.LoadInitialSnapshot(OfflineReplayMode.BootstrapPath);
                SetScene(new GameScene(UO.World));
            }
            else
            {
                SetScene(new LoginScene(UO.World));
            }''', 'controller initial scene')
    s = once(s, '            Plugin.OnClosing();',
             '            if (!OfflineReplayMode.Enabled) Plugin.OnClosing();', 'controller closing plugins')
    old = '''            var data = NetClient.Socket.CollectAvailableData();
            var packetsCount = PacketHandlers.Handler.ParsePackets(NetClient.Socket, UO.World, data);

            NetClient.Socket.Statistics.TotalPacketsReceived += (uint)packetsCount;
            NetClient.Socket.Flush();

            Plugin.Tick();'''
    new = '''            if (!OfflineReplayMode.Enabled)
            {
                var data = NetClient.Socket.CollectAvailableData();
                var packetsCount = PacketHandlers.Handler.ParsePackets(NetClient.Socket, UO.World, data);
                NetClient.Socket.Statistics.TotalPacketsReceived += (uint)packetsCount;
                NetClient.Socket.Flush();
                Plugin.Tick();
            }'''
    s = once(s, old, new, 'controller network polling')
    return s


def patch_scene(s: str) -> str:
    s = once(s, 'using ClassicUO.Game.Data;',
             'using ClassicUO.Game.Data;\nusing ClassicUO.Game.OfflineReplay;', 'scene imports')
    s = once(s, '            NetClient.Socket.Disconnected += SocketOnDisconnected;',
             '            if (!OfflineReplayMode.Enabled) NetClient.Socket.Disconnected += SocketOnDisconnected;',
             'scene disconnect registration')
    s = once(s, '            Plugin.OnConnected();',
             '            if (!OfflineReplayMode.Enabled) Plugin.OnConnected();',
             'scene plugin startup')
    old = '''            try
            {
                Plugin.OnDisconnected();
            }
            catch { }'''
    new = '''            if (!OfflineReplayMode.Enabled)
            {
                try { Plugin.OnDisconnected(); }
                catch { }
            }'''
    s = once(s, old, new, 'scene unload plugin teardown')
    old = '''            NetClient.Socket.Disconnected -= SocketOnDisconnected;
            NetClient.Socket.Disconnect();'''
    new = '''            if (!OfflineReplayMode.Enabled)
            {
                NetClient.Socket.Disconnected -= SocketOnDisconnected;
                NetClient.Socket.Disconnect();
            }'''
    s = once(s, old, new, 'scene unload socket')
    s = once(s, '''        public void RequestQuitGame()
        {
''', '''        public void RequestQuitGame()
        {
            if (OfflineReplayMode.Enabled)
            {
                Client.Game.Exit();
                return;
            }
''', 'scene quit dialog')
    # Return before live network requests, pings and movement input; update
    # client-side world visuals only. Native rendering/animation fidelity is not established.
    s = once(s, '''            base.Update();

            if (_time_cleanup < Time.Ticks)''', '''            base.Update();

            if (OfflineReplayMode.Enabled)
            {
                if (_world.InGame)
                {
                    _world.Update();
                    _animatedStaticsManager?.Process();
                }
                return; // never enter live ping, movement or macro handling
            }

            if (_time_cleanup < Time.Ticks)''', 'scene offline update')
    return s


def patch_netclient(s: str) -> str:
    # These method declarations are checked against the pinned revision on GitHub.
    # Keep outgoing operations inert even if a gump or entity requests them.
    for sig in (
        'public void Connect(string ip, ushort port)',
        'public void Disconnect()',
        'public void Flush()',
        'public void Send(Span<byte> message, bool ignorePlugin = false, bool skipEncryption = false)',
    ):
        anchor = sig + '\n        {'
        s = once(s, anchor, anchor + '\n            if (ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled) return;', 'network guard: ' + sig)
    return s


def patch_entity(s: str) -> str:
    return once(s, '                    Socket.Send_NameRequest(Serial);',
        '                    if (!ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled) Socket.Send_NameRequest(Serial);',
        'entity name request')


def check_source(source: Path) -> Dict[str, str]:
    if not source.is_dir():
        raise ValueError(f"Not a directory: {source}")
    for k, path in TARGETS.items():
        if not (source / path).is_file():
            raise ValueError(f"ClassicUO source missing: {path}")
    props = (source / TARGETS['props']).read_text(encoding='utf-8-sig')
    if SDK_TARGET not in props:
        raise ValueError('Unexpected ClassicUO framework: this patch requires net10.0 upstream')
    controller = (source / TARGETS['controller']).read_text(encoding='utf-8-sig')
    scene = (source / TARGETS['scene']).read_text(encoding='utf-8-sig')
    if 'OfflineReplayMode' in controller or 'OfflineReplayMode' in scene:
        raise ValueError('Checkout already patched or has another offline replay implementation')
    return {'controller': patch_controller(controller), 'scene': patch_scene(scene),
            'netclient': patch_netclient((source / TARGETS['netclient']).read_text(encoding='utf-8-sig')),
            'entity': patch_entity((source / TARGETS['entity']).read_text(encoding='utf-8-sig'))}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def patch(source: Path, output: Path, dry_run: bool = False) -> dict:
    source, output = source.resolve(), output.resolve()
    if source == output or source in output.parents or output in source.parents:
        raise ValueError('Output must be a separate directory, not inside the source tree')
    updated = check_source(source)
    result = {
        'operation': 'validate_only' if dry_run else 'copy_and_patch',
        'validated_source': str(source), 'output': str(output),
        'target_framework': 'net10.0',
        'source_hashes': {k: sha(source / TARGETS[k]) for k in updated},
        'patches': ['GameController.cs', 'GameScene.cs', 'NetClient.cs', 'Entity.cs', 'OfflineReplayMode.cs', 'OfflineBootstrapWorldImporter.cs'],
        'compiled': False, 'classicuo_scene_rendered': False,
        'limitations': [
            'No full ClassicUO checkout or .NET SDK is available in this container to compile this patch.',
            'Static bootstrap only; timed RPV delta feed not yet wired to GameScene. Mobile equipment linked on initial import; inventory gumps not yet implemented.',
            'Network calls in other subsystems and UI interactions require additional audit.',
            'Recorded map facet and historical asset provenance remain unverified.'
        ]
    }
    if dry_run:
        return result
    if output.exists():
        raise FileExistsError(f'Output already exists; refusing to overwrite: {output}')
    shutil.copytree(source, output, ignore=shutil.ignore_patterns('.git', 'bin', 'obj', '.vs'))
    for name in updated:
        (output / TARGETS[name]).write_text(updated[name], encoding='utf-8')
    dest = output / 'src/ClassicUO.Client/Game/OfflineReplay'
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(HERE / 'OfflineReplayMode.cs', dest / 'OfflineReplayMode.cs')
    original_adapter = HERE.parent / 'OfflineReplayAdapter' / 'OfflineBootstrapWorldImporter_patch3.cs'
    if not original_adapter.is_file():
        raise FileNotFoundError(f'Missing prior world importer: {original_adapter}')
    shutil.copy2(original_adapter, dest / 'OfflineBootstrapWorldImporter.cs')
    result['patched_hashes'] = {k: sha(output / TARGETS[k]) for k in updated}
    report = output / 'RPV_OFFLINE_PATCH_STATUS.json'
    report.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--source', required=True, type=Path, help='Local ClassicUO checkout')
    ap.add_argument('--output', required=True, type=Path, help='Separate patched fork destination')
    ap.add_argument('--dry-run', action='store_true', help='Validate anchors without modifying anything')
    ap.add_argument('--report', type=Path, default=None, help='Optional diagnostic JSON report path')
    args = ap.parse_args()
    try:
        result = patch(args.source, args.output, args.dry_run)
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(result, indent=2))
        return 0
    except (ValueError, OSError) as e:
        print(f'FAIL CLOSED: {e}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
