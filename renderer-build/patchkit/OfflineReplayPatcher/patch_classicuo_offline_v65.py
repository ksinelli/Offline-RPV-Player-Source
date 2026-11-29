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
    'mouse': Path('src/ClassicUO.Client/Input/Mouse.cs'),
    'viewport': Path('src/ClassicUO.Client/Game/UI/Gumps/WorldViewportGump.cs'),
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
                // Historical replay uses immediate object appearance, not ClassicUO's default fade.
                ProfileManager.CurrentProfile.UseObjectsFading = false;
                // Offline historical presentation: these newer ClassicUO features
                // were not available in the original Razor-era recording.
                ProfileManager.CurrentProfile.SmoothMovements = false;
                ProfileManager.CurrentProfile.ShowDPSWithDamageNumbers = false;
                ProfileManager.CurrentProfile.UseCircleOfTransparency = false;
                ProfileManager.CurrentProfile.FieldsType = 0;
                ProfileManager.CurrentProfile.HighlightGameObjects = false;
                Console.WriteLine("RPV visual profile: object fading off; circle of transparency off; normal field graphics; hover highlighting off");
                ProfileManager.CurrentProfile.GameWindowFullSize = false;
                ProfileManager.CurrentProfile.GameWindowLock = false;
                ProfileManager.CurrentProfile.GameWindowPosition = new Point(12, 55);
                ProfileManager.CurrentProfile.GameWindowSize = new Point(640, 480);
                // Normalize to physical-pixel scale for classic sprites. Fit after GameScene.Load.
                ScreenScale = 1f; // Fixed offline physical-pixel canvas.
                _displayScale = DpiScale; // Do not let an obsolete DPI value resize the startup window again.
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
    s = once(s, '        private SDL_EventFilter _filter;', '        private SDL_EventFilter _filter;\n        private OfflineClipPlayerV62 _offlineClip;\n        private bool _offlineF8Down;\n        private bool _offlineF9Down;\n        private bool _offlineFitRequested;\n        private Point _offlineLastFitSize;\n        private float _offlineLastFitDpi;\n        private Point _offlineObservedPixels;\n        private Point _offlineAttemptedPixels;\n        private long _offlinePixelChangeAt;', 'clip fields')
    s = once(s, '                SetScene(new GameScene(UO.World));', '''                SetScene(new GameScene(UO.World));
                FitOfflineViewport();
                string clipPath = Environment.GetEnvironmentVariable("CUO_RPV_CLIP");
                if (!string.IsNullOrWhiteSpace(clipPath))
                {
                    _offlineClip = new OfflineClipPlayerV62(importer, OfflineReplayMode.BootstrapPath, clipPath, FitOfflineViewport);
                    SetWindowTitle(_offlineClip.Status);
                }''', 'start clip controller')
    s = once(s, '            Mouse.Update();\n\n            if (!OfflineReplayMode.Enabled)', '''            if (_offlineClip != null) SyncOfflineBackbuffer();
            Mouse.Update();

            if (_offlineClip != null)
            {
                var fitSize = OfflineViewportAvailableSize;
                if (_offlineFitRequested || fitSize != _offlineLastFitSize || DpiScale != _offlineLastFitDpi)
                {
                    _offlineFitRequested = false;
                    FitOfflineViewport(); // SDL maximize/back-buffer changes can arrive after scene load.
                }
                if (_offlineClip.Tick(gameTime.ElapsedGameTime.TotalMilliseconds)) SetWindowTitle(_offlineClip.Status);
                if (Scene is GameScene replayScene) replayScene.UpdateDrawPosition = true;
            }

            if (!OfflineReplayMode.Enabled)''', 'tick clip on game thread')
    s = once(s, '                case SDL_EventType.SDL_EVENT_KEY_DOWN:', '''                case SDL_EventType.SDL_EVENT_KEY_DOWN:
                    if (_offlineClip != null && (SDL_Keycode)sdlEvent->key.key == SDL_Keycode.SDLK_F9)
                    {
                        if (!_offlineF9Down) _offlineFitRequested = true;
                        _offlineF9Down = true;
                        break;
                    }
                    if (_offlineClip != null && (SDL_Keycode)sdlEvent->key.key == SDL_Keycode.SDLK_F8)
                    {
                        if (!_offlineF8Down) { _offlineClip.Toggle(); SetWindowTitle(_offlineClip.Status); }
                        _offlineF8Down = true;
                        break;
                    }''', 'F8 playback control')
    s = once(s, '                case SDL_EventType.SDL_EVENT_KEY_UP:', '''                case SDL_EventType.SDL_EVENT_KEY_UP:
                    if (_offlineClip != null && (SDL_Keycode)sdlEvent->key.key == SDL_Keycode.SDLK_F9)
                    {
                        _offlineF9Down = false;
                        break;
                    }
                    if (_offlineClip != null && (SDL_Keycode)sdlEvent->key.key == SDL_Keycode.SDLK_F8)
                    {
                        _offlineF8Down = false;
                        break;
                    }''', 'F8 release')
    s = once(s, '            Scene?.Dispose();\n\n            base.OnExiting(sender, args);', '            _offlineClip?.Dispose();\n            Scene?.Dispose();\n\n            base.OnExiting(sender, args);', 'clip disposal')
    s = once(s, '        public void SetVSync(bool value)', """        public Point OfflineViewportAvailableSize
        {
            get
            {
                Point pixels = OfflineDrawableSize;
                var pp = GraphicsDevice.PresentationParameters;
                int width = Math.Min(pixels.X, Math.Min(GraphicManager.PreferredBackBufferWidth, pp.BackBufferWidth));
                int height = Math.Min(pixels.Y, Math.Min(GraphicManager.PreferredBackBufferHeight, pp.BackBufferHeight));
                return new Point(Math.Max(0, width), Math.Max(0, height));
            }
        }

        private Point OfflineDrawableSize
        {
            get
            {
                SDL_GetWindowSizeInPixels(Window.Handle, out int w, out int h);
                return new Point(w, h);
            }
        }

        private void SyncOfflineBackbuffer()
        {
            Point pixels = OfflineDrawableSize;
            if (pixels.X < 1 || pixels.Y < 1) return;
            long now = Environment.TickCount64;
            if (pixels != _offlineObservedPixels)
            {
                _offlineObservedPixels = pixels;
                _offlineAttemptedPixels = Point.Zero;
                _offlinePixelChangeAt = now;
                return;
            }
            // SDL maximization/resize can report old dimensions during LoadContent.
            // Wait for the real drawable to settle; never apply every frame.
            if (now - _offlinePixelChangeAt < 150 || pixels == _offlineAttemptedPixels) return;
            _offlineAttemptedPixels = pixels;
            var pp = GraphicsDevice.PresentationParameters;
            SDL_GetWindowSize(Window.Handle, out int logicalW, out int logicalH);
            Console.WriteLine($"RPV surface before: SDL={logicalW}x{logicalH}, pixels={pixels.X}x{pixels.Y}, FNA={Window.ClientBounds.Width}x{Window.ClientBounds.Height}, preferred={GraphicManager.PreferredBackBufferWidth}x{GraphicManager.PreferredBackBufferHeight}, actual={pp.BackBufferWidth}x{pp.BackBufferHeight}, SDL display scale={SDL_GetWindowDisplayScale(Window.Handle)}, effective dpi={DpiScale}");
            if (GraphicManager.PreferredBackBufferWidth != pixels.X || GraphicManager.PreferredBackBufferHeight != pixels.Y || pp.BackBufferWidth != pixels.X || pp.BackBufferHeight != pixels.Y)
            {
                // This is the native device manager resize path, not a camera zoom.
                SetWindowSize(pixels.X, pixels.Y);
            }
            pp = GraphicsDevice.PresentationParameters;
            Console.WriteLine($"RPV surface after: preferred={GraphicManager.PreferredBackBufferWidth}x{GraphicManager.PreferredBackBufferHeight}, actual={pp.BackBufferWidth}x{pp.BackBufferHeight}, drawable={OfflineDrawableSize.X}x{OfflineDrawableSize.Y}");
            _offlineFitRequested = true;
        }

        private void FitOfflineViewport()
        {
            var viewport = UIManager.GetGump<WorldViewportGump>();
            Point available = OfflineViewportAvailableSize;
            if (viewport == null || available.X < 1 || available.Y < 1) return;
            _offlineLastFitSize = available;
            _offlineLastFitDpi = DpiScale;
            ProfileManager.CurrentProfile.GameWindowLock = false;
            viewport.FitOfflineGameWindow(available);
            Scene.Camera.Zoom = 1f;
            var camera = Scene.Camera.Bounds;
            Console.WriteLine($"RPV fit v65: window={Window.ClientBounds.Width}x{Window.ClientBounds.Height}, backbuffer={GraphicsDevice.PresentationParameters.BackBufferWidth}x{GraphicsDevice.PresentationParameters.BackBufferHeight}, dpi={DpiScale}, available={available.X}x{available.Y}, camera={camera.X},{camera.Y},{camera.Width}x{camera.Height}, gump={viewport.X},{viewport.Y},{viewport.Width}x{viewport.Height}, zoom={Scene.Camera.Zoom}");
        }

        public void SetVSync(bool value)""", 'fit offline viewport')
    s = once(s, 'get => SDL_GetWindowDisplayScale(Window.Handle) * ScreenScale;',
             'get => OfflineReplayMode.Enabled ? 1f : SDL_GetWindowDisplayScale(Window.Handle) * ScreenScale;', 'offline pixel scale')
    s = once(s, '                var window_rectangle = Window.ClientBounds;',
             '                if (OfflineReplayMode.Enabled) { Point size = OfflineDrawableSize; if (size.X > 0 && size.Y > 0) return new Rectangle(0, 0, size.X, size.Y); }\n                var window_rectangle = Window.ClientBounds;', 'offline logical bounds')
    s = once(s, '            SDL_MaximizeWindow(Window.Handle);',
             '            SDL_MaximizeWindow(Window.Handle);\n            if (OfflineReplayMode.Enabled) return; // sync actual drawable after maximize, not stale FNA bounds', 'defer maximize buffer')
    s = once(s, '            SetWindowSize(width, height);\n\n            WorldViewportGump viewport = UIManager.GetGump<WorldViewportGump>();\n\n            if (viewport != null && ProfileManager.CurrentProfile != null',
             '            if (OfflineReplayMode.Enabled) return; // synchronize drawable on the update thread\n            SetWindowSize(width, height);\n\n            WorldViewportGump viewport = UIManager.GetGump<WorldViewportGump>();\n\n            if (viewport != null && ProfileManager.CurrentProfile != null', 'defer resize buffer')
    s = once(s, '                    Mouse.ButtonPress(buttonType);\n                    Mouse.Update();',
             '                    if (OfflineReplayMode.Enabled) Mouse.Update(); // accurate drag origin\n                    Mouse.ButtonPress(buttonType);\n                    Mouse.Update();\n                    if (OfflineReplayMode.Enabled && buttonType == MouseButtonType.Left) Console.WriteLine($"RPV pointer down: {Mouse.Position.X},{Mouse.Position.Y}");', 'pointer down')
    return s


def patch_mouse(s: str) -> str:
    # Upstream divides ints before converting to double. A smaller buffer makes
    # the ratio zero, sending every click to the top-left corner.
    old = """            Position.X = (int) ((double) Position.X * (Client.Game.GraphicManager.PreferredBackBufferWidth / Client.Game.Window.ClientBounds.Width) / Client.Game.DpiScale);

            Position.Y = (int) ((double) Position.Y * (Client.Game.GraphicManager.PreferredBackBufferHeight / Client.Game.Window.ClientBounds.Height) / Client.Game.DpiScale);"""
    new = """            if (ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled)
            {
                SDL.SDL_GetWindowSize(Client.Game.Window.Handle, out int w, out int h);
                if (w > 0 && h > 0)
                {
                    Position.X = (int)(Position.X * ((double)Client.Game.GraphicManager.PreferredBackBufferWidth / w));
                    Position.Y = (int)(Position.Y * ((double)Client.Game.GraphicManager.PreferredBackBufferHeight / h));
                }
            }
            else
            {
""" + old + """
            }"""
    return once(s, old, new, 'offline mouse coordinates')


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


def patch_world(s: str) -> str:
    return once(s, 'bool do_delete = _timeToDelete < Time.Ticks;', 'bool do_delete = !ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled && _timeToDelete < Time.Ticks;', 'offline range eviction')


def patch_viewport(s: str) -> str:
    s = once(s, 'using ClassicUO.Game.Managers;', 'using ClassicUO.Game.Managers;\nusing ClassicUO.Game.OfflineReplay;', 'viewport imports')
    s = once(s, '        public Point ResizeGameWindow(Point newSize)\n        {', """        // Replay is a local viewing tool: unlike the live client it must be able to
        // shrink below the 640x480 network-era minimum and keep the handle on screen.
        private Point OfflineHandleMargin => new Point(BORDER_WIDTH * 2 + (_button.Width + 1) / 2 + 4,
                                                       BORDER_WIDTH * 2 + (_button.Height + 1) / 2 + 4);

        private Point ClampOfflineSize(Point desired)
        {
            Point available = Client.Game.OfflineViewportAvailableSize;
            Point margin = OfflineHandleMargin;
            return new Point(System.Math.Max(1, System.Math.Min(desired.X, available.X - ScreenCoordinateX - margin.X)),
                             System.Math.Max(1, System.Math.Min(desired.Y, available.Y - ScreenCoordinateY - margin.Y)));
        }

        private Point ApplyOfflineSize(Point desired)
        {
            Point size = ClampOfflineSize(desired);
            _lastSize = _savedSize = size;
            Width = size.X + BORDER_WIDTH * 2;
            Height = size.Y + BORDER_WIDTH * 2;
            Resize();
            return size;
        }

        public void FitOfflineGameWindow(Point available)
        {
            Point margin = OfflineHandleMargin;
            int x = available.X >= 1250 ? 240 : 12;
            int y = 60;
            if (available.X - x - margin.X < 320) x = System.Math.Min(4, System.Math.Max(0, available.X - margin.X - 1));
            if (available.Y - y - margin.Y < 240) y = System.Math.Min(4, System.Math.Max(0, available.Y - margin.Y - 1));
            SetGameWindowPosition(new Point(x, y));
            // Keep black canvas and maneuvering room; size the world in real pixels.
            Point actual = ApplyOfflineSize(new Point(System.Math.Max(1, available.X - x - margin.X - 48),
                                                     System.Math.Max(1, available.Y - y - margin.Y - 64)));
            int handleRight = ScreenCoordinateX + _button.X + _button.Width;
            int handleBottom = ScreenCoordinateY + _button.Y + _button.Height;
            bool fits = ScreenCoordinateX >= 0 && ScreenCoordinateY >= 0 &&
                        handleRight <= available.X && handleBottom <= available.Y &&
                        ScreenCoordinateX + Width <= available.X && ScreenCoordinateY + Height <= available.Y;
            System.Console.WriteLine($"RPV viewport result: {actual.X}x{actual.Y}, resize-handle right/bottom={handleRight},{handleBottom}, fully-contained={fits}");
        }

        public Point ResizeGameWindow(Point newSize)
        {
            if (OfflineReplayMode.Enabled)
            {
                float dpi = Client.Game.DpiScale;
                if (dpi <= 0) return _savedSize;
                return ApplyOfflineSize(new Point((int)System.Math.Round(newSize.X / dpi),
                                                  (int)System.Math.Round(newSize.Y / dpi)));
            }""", 'offline resize bypass')
    s = once(s, '                    _lastSize.X = w;\n                    _lastSize.Y = h;', """                    if (OfflineReplayMode.Enabled)
                    {
                        // Use the requested drag delta, not the live client's minimum size.
                        _lastSize = ClampOfflineSize(new Point(_savedSize.X + offset.X, _savedSize.Y + offset.Y));
                    }
                    else
                    {
                        _lastSize.X = w;
                        _lastSize.Y = h;
                    }""", 'offline drag sizing')
    s = once(s, '            Location = position;\n            _scene.Camera.Bounds.X', """            if (OfflineReplayMode.Enabled)
            {
                Point available = Client.Game.OfflineViewportAvailableSize;
                Point margin = OfflineHandleMargin;
                position.X = System.Math.Max(0, System.Math.Min(position.X, available.X - _savedSize.X - margin.X));
                position.Y = System.Math.Max(0, System.Math.Min(position.Y, available.Y - _savedSize.Y - margin.Y));
                Location = position;
                ApplyOfflineSize(_savedSize);
            }
            Location = position;
            _scene.Camera.Bounds.X""", 'offline drag position')
    s = once(s, 'if (Client.Game.UO.Version >= ClientVersion.CV_200)',
             'if (!OfflineReplayMode.Enabled && Client.Game.UO.Version >= ClientVersion.CV_200)', 'no online resize packet')
    s = once(s, '                    _clicked = true;', '                    _clicked = true;\n                    if (OfflineReplayMode.Enabled) System.Console.WriteLine("RPV resize handle pressed");', 'handle diagnostics')
    s = once(s, '                    _clicked = false;', '                    _clicked = false;\n                    if (OfflineReplayMode.Enabled) System.Console.WriteLine($"RPV resize completed: {n.X}x{n.Y}");', 'resize diagnostics')
    s = once(s, '            UpdateGameWindowPos();\n        }\n\n        protected override void OnMove', '            UpdateGameWindowPos();\n            if (OfflineReplayMode.Enabled) System.Console.WriteLine($"RPV viewport moved: {position.X},{position.Y}");\n        }\n\n        protected override void OnMove', 'move diagnostics')
    return s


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
    return {'mouse': patch_mouse((source / TARGETS['mouse']).read_text(encoding='utf-8-sig')), 'viewport': patch_viewport((source / TARGETS['viewport']).read_text(encoding='utf-8-sig')), 'controller': patch_controller(controller), 'scene': patch_scene(scene),
            'netclient': patch_netclient((source / TARGETS['netclient']).read_text(encoding='utf-8-sig')),
            'entity': patch_entity((source / TARGETS['entity']).read_text(encoding='utf-8-sig')), 'world': patch_world((source / TARGETS['world']).read_text(encoding='utf-8-sig'))}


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
        'patches': ['Mouse.cs', 'WorldViewportGump.cs', 'GameController.cs', 'GameScene.cs', 'NetClient.cs', 'Entity.cs', 'World.cs', 'OfflineReplayMode.cs', 'OfflineBootstrapWorldImporter.cs', 'OfflineClipPlayerV62.cs'],
        'compiled': False, 'classicuo_scene_rendered': False,
        'limitations': [
            'No full ClassicUO checkout or .NET SDK is available in this container to compile this patch.',
            'Timed 6–45 second demo; v62 movement and transport unchanged; historical queue timing, effects and audio not established.',
            'ClassicUO object fading disabled; floor-marker provenance audit only, no recorded object removal.',
            'Offline physical-pixel backbuffer sync and fractional pointer mapping; Windows visual validation required.',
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
    original_adapter = HERE.parent / 'OfflineReplayAdapter' / 'OfflineBootstrapWorldImporter_v61.cs'
    if not original_adapter.is_file():
        raise FileNotFoundError(f'Missing prior world importer: {original_adapter}')
    shutil.copy2(original_adapter, dest / 'OfflineBootstrapWorldImporter.cs')
    shutil.copy2(HERE.parent / 'OfflineReplayAdapter' / 'OfflineClipPlayerV62.cs', dest / 'OfflineClipPlayerV62.cs')
    result['patched_hashes'] = {k: sha(output / TARGETS[k]) for k in updated}
    result['clip_player_sha256'] = sha(dest / 'OfflineClipPlayerV62.cs')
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
