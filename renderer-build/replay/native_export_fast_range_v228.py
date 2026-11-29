# v228: skip expensive pre-range graphics; keep every virtual update and audio step.
## Full-render reference mode: CUO_RPV_EXPORT_FULL_PREROLL=1. Experimental;
# compare against reference on real recordings before adopting for publication.
from pathlib import Path

def once(s,a,b):
    if s.count(a)!=1: raise ValueError(f'v228 expected one anchor, got {s.count(a)}: {a[:100]!r}')
    return s.replace(a,b,1)

def patch_worker(s):
    s=once(s,'        public bool IsPreparingRange => TargetMs < _start;', '''        public bool IsPreparingRange => TargetMs < _start;
        // Retain two seconds of ordinary hidden composition before capture to
        // warm up render-only alpha, lighting and texture/mesh caches. This does
        // not alter any virtual update, packet, gump or native mixer timestamp.
        private const long RenderWarmupMs = 2000;
        private readonly bool _fullPreroll = Environment.GetEnvironmentVariable("CUO_RPV_EXPORT_FULL_PREROLL") == "1";
        public bool ScheduledComposition { get; private set; }
        public bool SkippedPrerollComposition => ScheduledComposition && !_pending;
        public bool CanBatchPreroll => !_fullPreroll && IsPreparingRange && TargetMs < _start - RenderWarmupMs;
        private long _skippedPrerollDraws;''')
    s=once(s,'            _pending = step.draw;', '''            ScheduledComposition = step.draw;
            _pending = step.draw && (_fullPreroll || step.capture >= 0 ||
                step.numerator >= Math.Max(0L, _start - RenderWarmupMs) * _fps);
            if (SkippedPrerollComposition) ++_skippedPrerollDraws;''')
    s=once(s,'                writer.WriteNumber("preroll_draws", _prerollDraws);', '''                writer.WriteNumber("preroll_draws", _prerollDraws);
                writer.WriteNumber("preroll_skipped_draws", _skippedPrerollDraws);
                writer.WriteBoolean("full_preroll_reference", _fullPreroll);''')
    return s

def patch_weather(s):
    # Weather.Draw contains simulation, random wind and sound calls. Null batcher
    # omits ONLY the two graphics submissions, retaining the original loop.
    s=once(s,'                        batcher.DrawLine\n','                        if (batcher != null) batcher.DrawLine\n')
    s=once(s,'                        batcher.Draw\n','                        if (batcher != null) batcher.Draw\n')
    return s

def patch_scene(s):
    return once(s,'        public override bool Draw(UltimaBatcher2D batcher, RenderTargets renderTargets)', '''        internal void AdvanceOfflinePrerollWeatherV228()
        {
            if (!_world.InGame) return;
            // Same predicate as CheckDeathScreen: normal Draw would return
            // before drawing the world (and weather) in this case.
            if (ProfileManager.CurrentProfile != null &&
                ProfileManager.CurrentProfile.EnableDeathScreen &&
                _world.Player.IsDead && _world.Player.DeathScreenTimer > Time.Ticks)
                return;
            _world.Weather.Draw(null, 0, 0, MAX_LAYER_DEPTH - 1);
        }

        public override bool Draw(UltimaBatcher2D batcher, RenderTargets renderTargets)''')

def patch_controller(s):
    s=once(s,'        protected override void Update(GameTime gameTime)\n        {', '''        protected override void Update(GameTime gameTime)
        {
            if (_offlineExportV202 == null)
            {
                UpdateReplayStepV228(gameTime);
                return;
            }
            // Run the same original updates, including FrameworkDispatcher,
            // in bounded batches before the range. No clock jumps, no dropped
            // packet steps, no skipping audio. Return to SDL regularly.
            long deadline = System.Diagnostics.Stopwatch.GetTimestamp() +
                System.Diagnostics.Stopwatch.Frequency / 100;
            for (int i = 0; i < 128; ++i)
            {
                UpdateReplayStepV228(gameTime);
                if (_offlineExportV202.Complete || _offlineExportV202.NeedsDraw ||
                    !_offlineExportV202.CanBatchPreroll ||
                    System.Diagnostics.Stopwatch.GetTimestamp() >= deadline) break;
            }
            // SuppressDraw is sticky until FNA's next Tick. Only set it after
            // the batch, or a required boundary frame could be suppressed.
            if (!_offlineExportV202.NeedsDraw) SuppressDraw();
        }

        private void UpdateReplayStepV228(GameTime gameTime)
        {''')
    s=once(s,'                    if (_offlineExportV202.NeedsDraw)\n                        ClassicUO.Game.OfflineReplay.OfflineExportGumpsV210.Apply', '                    if (_offlineExportV202.ScheduledComposition)\n                        ClassicUO.Game.OfflineReplay.OfflineExportGumpsV210.Apply')
    s=once(s,'                _suppressedDraw = !_offlineExportV202.NeedsDraw;\n                if (_suppressedDraw) SuppressDraw();','                _suppressedDraw = !_offlineExportV202.NeedsDraw;')
    s=once(s,'             base.Update(gameTime);\n        }', '''             base.Update(gameTime);

            if (_offlineExportV202 != null && _offlineExportV202.SkippedPrerollComposition)
            {
                if (Scene is GameScene scene && scene.IsLoaded && !scene.IsDestroyed)
                    scene.AdvanceOfflinePrerollWeatherV228();
                ReportOfflinePreparationV228();
            }
        }''')
    # The v227 hidden-composition path has the same progress title; share it
    # with skipped samples. No GPU operations on a skipped sample.
    a=s.index('            // Preserve every historical composition and mixer update')
    b=s.index('        private float _screenScale',a)
    old=s[a:b]
    if 'GraphicsDevice.Clear(Color.Black);' not in old or 'SetWindowTitle("Exporting selected range");' not in old:raise ValueError('v227 presentation anchor missing')
    new='''            if (_offlineExportV202 != null)
            {
                if (_offlineExportV202.IsPreparingRange) GraphicsDevice.Clear(Color.Black);
                ReportOfflinePreparationV228();
            }
        }

        private void ReportOfflinePreparationV228()
        {
            if (_offlineExportV202.IsPreparingRange)
            {
                long second = _offlineExportV202.TargetMs / 1000;
                if (second != _offlineExportPreparationSecond)
                {
                    _offlineExportPreparationSecond = second;
                    string current = TimeSpan.FromMilliseconds(_offlineExportV202.TargetMs).ToString("c");
                    string target = TimeSpan.FromMilliseconds(_offlineExportV202.RangeStartMs).ToString("c");
                    SetWindowTitle($"Preparing export start {current} / {target}");
                }
            }
            else if (_offlineExportPreparationSecond >= 0)
            {
                _offlineExportPreparationSecond = -1;
                SetWindowTitle("Exporting selected range");
            }
        }

'''
    return s[:a]+new+s[b:]

def apply(root):
    root=Path(root)/'src/ClassicUO.Client'
    edits={'Game/OfflineReplay/OfflineNativeExportV202.cs':patch_worker,
           'GameController.cs':patch_controller,
           'Game/Weather.cs':patch_weather,
           'Game/Scenes/GameScene.cs':patch_scene}
    changes=[(root/n,fn((root/n).read_text(encoding='utf-8-sig'))) for n,fn in edits.items()]
    for p,s in changes:p.write_text(s,encoding='utf-8',newline='\n')
    return {'skip_bulk_preroll_graphics':True,'render_warmup_ms':2000,'update_and_audio_schedule_unchanged':True,'weather_simulated_without_graphics':True,'bounded_batches':128,'reference_mode':'CUO_RPV_EXPORT_FULL_PREROLL=1','native_compiled':False}
