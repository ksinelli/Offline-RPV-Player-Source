"""Apply only to a separate, fully patched v199 ClassicUO fork. Source-only."""
from pathlib import Path
import argparse, json

HERE=Path(__file__).resolve().parent

def once(s,a,b):
    if s.count(a)!=1: raise ValueError(f'v202 expected one anchor ({s.count(a)} found): {a[:150]!r}')
    return s.replace(a,b,1)

def patch_clip(s):
    # Reuse the entire forward packet dispatch path (including lifecycle sweep),
    # never a seek, and never accumulate floating-point packet-clock drift.
    a='        public bool Tick(double elapsedMs)\n        {\n            PollControls();'
    s=once(s,a,'''        public bool TickExportV202(long targetMs)
        {
            if (_start != 0 || _seeking || _failed || targetMs < _position || targetMs > _end)
                throw new InvalidOperationException("Invalid export playback cursor");
            bool changed = Tick(0, targetMs);
            if (_failed || _position != targetMs) throw new InvalidDataException("Native export packet dispatch failed");
            return changed;
        }
        public bool Tick(double elapsedMs, long? exportTargetMs = null)
        {
            if (exportTargetMs.HasValue) _playing = true;
            else PollControls();''')
    return once(s,'double target = Math.Min(_end, _position + Math.Max(0, elapsedMs));',
                'double target = exportTargetMs.HasValue ? exportTargetMs.Value : Math.Min(_end, _position + Math.Max(0, elapsedMs));')

def patch_controller(s):
    s=once(s,'        private OfflineClipPlayerV62 _offlineClip;', '''        private OfflineClipPlayerV62 _offlineClip;
        private OfflineNativeExportV202 _offlineExportV202;''')
    s=once(s,'        protected override void LoadContent()\n        {', '''        protected override void LoadContent()
        {
            _offlineExportV202 = OfflineNativeExportV202.TryCreate();
            if (_offlineExportV202 != null)
            {
                Time.Ticks = OfflineNativeExportV202.EpochMs;
                Time.Delta = 0;
                Window.AllowUserResizing = false;
            }''')
    s=once(s,'                FitOfflineViewport();\n                string clipPath', '''                if (_offlineExportV202 != null)
                {
                    SetVSync(false);
                    SetWindowSize(_offlineExportV202.Width, _offlineExportV202.Height);
                }
                FitOfflineViewport();
                string clipPath''')
    # LoadContent validates after clip construction, before first Update.
    start=s.index('        protected override void LoadContent()'); end=s.index('        protected override void UnloadContent()',start)
    s=s[:start]+once(s[start:end],'            SetWindowPositionBySettings();','            SetWindowPositionBySettings();\n            _offlineExportV202?.ValidateClip(_offlineClip);')+s[end:]
    s=once(s,'        protected override void Update(GameTime gameTime)\n        {', '''        protected override void Update(GameTime gameTime)
        {
            if (_offlineExportV202 != null)
            {
                if (_offlineExportV202.Complete) { Exit(); return; }
                if (!_offlineExportV202.TryStep()) return;
                gameTime = _offlineExportV202.VirtualTime;
            }''')
    s=once(s,'            if (_offlineClip != null) SyncOfflineBackbuffer();\n            Mouse.Update();', '''            if (_offlineExportV202 == null)
            {
                if (_offlineClip != null) SyncOfflineBackbuffer();
                Mouse.Update();
            }
            else Mouse.MouseInWindow = false;''')
    s=once(s,'                if (_offlineFitRequested || fitSize != _offlineLastFitSize || DpiScale != _offlineLastFitDpi)',
                '                if (_offlineExportV202 == null && (_offlineFitRequested || fitSize != _offlineLastFitSize || DpiScale != _offlineLastFitDpi))')
    s=once(s,'                if (_offlineClip.Tick(gameTime.ElapsedGameTime.TotalMilliseconds)) SetWindowTitle(_offlineClip.Status);', '''                if (_offlineExportV202 != null)
                    _offlineClip.TickExportV202(_offlineExportV202.TargetMs);
                else if (_offlineClip.Tick(gameTime.ElapsedGameTime.TotalMilliseconds)) SetWindowTitle(_offlineClip.Status);''')
    s=once(s,'            if (_totalElapsed > x)', '''            if (_offlineExportV202 != null)
            {
                _suppressedDraw = !_offlineExportV202.NeedsDraw;
                if (_suppressedDraw) SuppressDraw();
            }
            else if (_totalElapsed > x)''')
    s=once(s,'            UO.GameCursor?.Update();','            if (_offlineExportV202 == null) UO.GameCursor?.Update();')
    s=once(s,'        protected override void Draw(GameTime gameTime)\n        {', '''        protected override void Draw(GameTime gameTime)
        {
            if (_offlineExportV202 != null)
            {
                if (!_offlineExportV202.NeedsDraw) return;
                _offlineExportV202.BeginComposition();
                gameTime = _offlineExportV202.VirtualTime;
            }''')
    s=once(s,'            UO.GameCursor?.Draw(_uoSpriteBatch);','            if (_offlineExportV202 == null) UO.GameCursor?.Draw(_uoSpriteBatch);')
    s=once(s,'            _renderTargets.Draw(_uoSpriteBatch);','''            _renderTargets.Draw(_uoSpriteBatch);
            _offlineExportV202?.AcceptDraw(GraphicsDevice);''')
    s=once(s,'            return !_suppressedDraw && base.BeginDraw();', '''            return (_offlineExportV202 != null ? _offlineExportV202.NeedsDraw : !_suppressedDraw) && base.BeginDraw();''')
    s=once(s,'                Point pixels = OfflineDrawableSize;','''                if (_offlineExportV202 != null) return new Point(_offlineExportV202.Width, _offlineExportV202.Height);
                Point pixels = OfflineDrawableSize;''')
    s=once(s,'        private void WindowOnClientSizeChanged(int width, int height)\n        {', '''        private void WindowOnClientSizeChanged(int width, int height)
        {
            if (_offlineExportV202 != null) return;''')
    # Ignore user input only in the isolated worker, including F8/F9/drag.
    # Let close, focus, display and device events continue to reach SDL.
    s=once(s,'        private bool HandleSdlEvent(IntPtr userData, SDL_Event* sdlEvent)\n        {', '''        private bool HandleSdlEvent(IntPtr userData, SDL_Event* sdlEvent)
        {
            if (_offlineExportV202 != null)
            {
                switch ((SDL_EventType)sdlEvent->type)
                {
                    case SDL_EventType.SDL_EVENT_KEY_DOWN:
                    case SDL_EventType.SDL_EVENT_KEY_UP:
                    case SDL_EventType.SDL_EVENT_TEXT_INPUT:
                    case SDL_EventType.SDL_EVENT_MOUSE_MOTION:
                    case SDL_EventType.SDL_EVENT_MOUSE_WHEEL:
                    case SDL_EventType.SDL_EVENT_MOUSE_BUTTON_DOWN:
                    case SDL_EventType.SDL_EVENT_MOUSE_BUTTON_UP:
                        return false;
                }
            }''')
    s=once(s,'            _offlineClip?.Dispose();','''            _offlineExportV202?.Dispose();
            _offlineClip?.Dispose();''')
    return s

def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client'; dest=root/'Game/OfflineReplay'; worker=dest/'OfflineNativeExportV202.cs'
    if worker.exists(): raise FileExistsError(worker)
    paths=[(root/'GameController.cs',patch_controller),(dest/'OfflineClipPlayerV62.cs',patch_clip)]
    # Verify all anchors before writing either file. This is not a general upstream patch.
    revised=[(p,fn(p.read_text(encoding='utf-8-sig'))) for p,fn in paths]
    for p,txt in revised:p.write_text(txt,encoding='utf-8',newline='\n')
    worker.write_bytes((HERE/worker.name).read_bytes())
    return {'source_overlay':202,'opt_in_worker':True,'native_compiled':False,'audio_encoded':False,'interactive_launcher_changed':False}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('isolated_v199_fork',type=Path);a=p.parse_args();print(json.dumps(apply(a.isolated_v199_fork),indent=2))
