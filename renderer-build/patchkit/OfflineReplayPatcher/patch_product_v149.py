"""Incremental changes to verified v148 hotfix4. Guard all source anchors."""
import re
from patch_presentation_v109 import ADAPTER, once, sha
G='ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled'

SEEK='''        private bool _seeking, _resumeAfterSeek;
        private long _seekTarget;
        public bool IsSeeking => _seeking;
        public bool Playing => _playing;
        public long PositionMs => (long)_position;
        public long EndMs => _end;
        public long StartMs => _start;
        public bool IntegratedControls => Environment.GetEnvironmentVariable("CUO_RPV_DOCKED") == "1";
        public string RecordingName => Path.GetFileName(Environment.GetEnvironmentVariable("CUO_RPV_FILENAME") ?? "RPV");
        public void RequestSeek(long target) => Seek(target);
        public void Pause()
        {
            _playing = false;
            _resumeAfterSeek = false;
            _importer.StopRecordedSounds();
            _importer.ClearRecordedEffects();
            _importer.ClearRecordedAnimations();
            _importer.ClearRecordedDeathPoses();
        }
        public void Fit() => _fitViewport();
        public void OpenAnother()
        {
            Pause();
            try
            {
                if (!string.IsNullOrEmpty(_controlPath))
                    File.WriteAllText(Path.Combine(_controlPath, "open_next.txt"), "1");
            }
            catch (Exception ex) when (IsTransportError(ex)) { TransportWarning("open file", ex); }
        }
        private void Seek(long requested, bool resume = false)
        {
            try
            {
                Pause();
                long target = Math.Clamp(requested, _start, _end);
                // Rebuild from the original snapshot for deterministic seek semantics.
                // Do not reuse a world that has received transient animation dispatch.
                if (!_seeking) _importer.CaptureReplayInventoryGumps();
                _seeking = true;
                _importer.ResetSnapshot(_bootstrapPath);
                _next = 0;
                _position = _start;
                _seekTarget = target;
                _resumeAfterSeek = resume;
                _failed = false;
                _lastTitle = -1;
                Console.WriteLine($"RPV seek requested: {target} ms (from packet {_next})");
            }
            catch (Exception ex) { _failed = true; _seeking = false; _lastTitle = -1; Console.WriteLine($"RPV seek failed: {ex}"); }
        }
        private void PumpSeek()
        {
            try
            {
                var watch = System.Diagnostics.Stopwatch.StartNew();
                int batch = 0;
                while (_next < _events.Length && _times[_next] <= _seekTarget)
                {
                    _importer.ApplyDelta(_events[_next]);
                    _position = _times[_next];
                    ++_next;
                    // Avoid a long synchronous freeze; don't dispatch transient
                    // playback audio/effects/animations during reconstruction.
                    if (++batch >= 2048 || watch.ElapsedMilliseconds >= 12) break;
                }
                if (_next < _events.Length && _times[_next] <= _seekTarget) return;
                _position = _seekTarget;
                _importer.RestoreReplayInventoryGumps();
                _seeking = false;
                _playing = _resumeAfterSeek && _position < _end;
                _resumeAfterSeek = false;
                _lastTitle = -1;
                Console.WriteLine($"RPV seek complete: {_seekTarget} ms; {_next} packets");
            }
            catch (Exception ex)
            {
                _seeking = false; _playing = false; _failed = true; _lastTitle = -1;
                Console.WriteLine($"RPV seek failed at {_next}: {ex}");
            }
        }
'''

def patch_transport(s):
    s=once(s,'private readonly JsonElement _events;', 'private readonly JsonElement[] _events;\n        private readonly long[] _times;')
    s=once(s,'_events = root.GetProperty("events");','''var eventArray = root.GetProperty("events");
            _events = new JsonElement[eventArray.GetArrayLength()];
            _times = new long[_events.Length];
            int slot = 0;
            foreach (var packet in eventArray.EnumerateArray())
            {
                _events[slot] = packet; // references original document, not deep clones
                _times[slot++] = packet.GetProperty("time_ms").GetInt64();
            }''')
    s=s.replace('_events.GetArrayLength()', '_events.Length').replace('_events.EnumerateArray()', '_events')
    s=s.replace('_events[_next].GetProperty("time_ms").GetInt64()', '_times[_next]')
    # Replace only the old, complete seek routine, leaving all playback dispatch intact.
    a=s.index('        private void Seek(long requested)'); b=s.index('        private void PollControls()',a)
    old=s[a:b]
    if old.count('_importer.ResetSnapshot(_bootstrapPath)')!=1 or old.count('_importer.ApplyDelta')!=1 or old.count('_importer.RestoreReplayInventoryGumps()')!=1:raise ValueError('Unexpected seek pipeline')
    # Preserve the old full reset policy; the transport yields between batches.
    s=s[:a]+SEEK+s[b:]
    s=once(s,'            if (_failed) return;\n            if (_position >= _end) { Seek(_start); if (_failed) return; }','            if (_failed || _seeking) return;\n            if (_position >= _end) { Seek(_start, true); return; }')
    s=once(s,'            PollControls();\n            if (_playing)','''            PollControls();
            if (_seeking)
            {
                PumpSeek();
                PublishStatus();
                long seekSecond = (long)_position / 1000;
                if (_seeking && seekSecond == _lastTitle) return false;
                _lastTitle = seekSecond;
                return true;
            }
            if (_playing)''')
    # No file transport is needed with the docked controls; keep external mode for debugging.
    s=once(s,'if (string.IsNullOrEmpty(_controlPath) || Environment.TickCount64 - _lastStatusWrite < 100) return;','if (IntegratedControls || string.IsNullOrEmpty(_controlPath) || Environment.TickCount64 - _lastStatusWrite < 100) return;')
    s=once(s,'if (string.IsNullOrEmpty(_controlPath) || Environment.TickCount64 - _lastControlPoll < 40) return;','if (IntegratedControls || string.IsNullOrEmpty(_controlPath) || Environment.TickCount64 - _lastControlPoll < 40) return;')
    s=once(s,'writer.WriteBoolean("playing", _playing);','writer.WriteBoolean("playing", _playing);\n                    writer.WriteBoolean("seeking", _seeking);\n                    writer.WriteNumber("seek_target", _seekTarget);')
    # Cancel automatic resume if external controls pause during seek.
    s,n=re.subn(r'else if \(cmd == "pause"\) \{ _playing = false;[^\n]*\}', 'else if (cmd == "pause") Pause();',s)
    if n!=1:raise ValueError('Unexpected pause branch')
    # Preserve existing status text structure but add filename and progress.
    s,n=re.subn(r'        public string Status => [^\n]*;', '''        public string ShortStatus => $"{FormatTime(PositionMs)} / {FormatTime(_end)} | {(_failed ? "ERROR" : _seeking ? "SEEKING to " + FormatTime(_seekTarget) : _position >= _end ? "COMPLETE" : _playing ? "PLAYING" : "PAUSED")}";
        public string Status => $"{RecordingName} | RPV {ShortStatus}";
        private static string FormatTime(long ms) => $"{ms / 60000:00}:{ms / 1000 % 60:00}.{ms % 1000:000}";''',s)
    if n!=1:raise ValueError('Unexpected title status field')
    return s

def patch_importer(s):
    # Snapshot stats and skills restored on both initial load and reset.
    s=once(s,'            OfflineInventoryV119.Reset(_world);','            OfflineInventoryV119.Reset(_world);\n            OfflineSkillsV148.LoadSnapshot(_world);')
    s=once(s,'            ApplyRecordedStatusAndName(delta);','            ApplyRecordedStatusAndName(delta);\n            OfflineSkillsV148.ApplyStats(_world, delta);')
    # Only verbose per-step traces, no error or summary logs removed.
    for prefix in ('RPV v133 conditional ACK','RPV v134 PROVISIONAL ACK'):
        s,n=re.subn(r'(?m)^(\s*)Console\.WriteLine\(\$"'+re.escape(prefix)+r'[^\n]*\);',lambda m:m[1]+'if (Environment.GetEnvironmentVariable("CUO_RPV_VERBOSE_STEPS") == "1") '+m[0].lstrip(),s)
        if n!=1:raise ValueError('Unexpected movement trace '+prefix)
    return s

def patch_health(s):
    a=f'if ({G} && button == MouseButtonType.Left && ClassicUO.Game.OfflineReplay.OfflineInventoryV119.TryPaperdoll(World, LocalSerial)) return true;'
    return once(s,a,f'if ({G} && button == MouseButtonType.Left && World.Player != null && LocalSerial != World.Player.Serial && ClassicUO.Game.OfflineReplay.OfflineInventoryV119.TryPaperdoll(World, LocalSerial)) return true;')

def patch_skills_gump(s):
    # Keep the original native skills UI. Omit skills absent from the recording
    # and prevent skill use or lock changes via the native controls.
    s=once(s,'if (index < Client.Game.UO.FileManager.Skills.SkillsCount)',f'if (index < Client.Game.UO.FileManager.Skills.SkillsCount && (!{G} || ClassicUO.Game.OfflineReplay.OfflineSkillsV148.Known(index)))')
    s=once(s,'                if (buttonID == 0) // use',f'                if ({G}) return;\n                if (buttonID == 0) // use')
    s=once(s,'                if (UIManager.LastControlMouseDown(MouseButtonType.Left) == this && _gump.World.Player.Skills[Index].IsClickable)',f'                if (!{G} && UIManager.LastControlMouseDown(MouseButtonType.Left) == this && _gump.World.Player.Skills[Index].IsClickable)')
    return s

def patch_controller(s):
    anchor='                    SetWindowTitle(_offlineClip.Status);'
    # On startup, create the actual in-client controls after the scene is loaded.
    # Subsequent ticks recreate only if a world reset disposed the UI.
    a='                if (_offlineClip.Tick(gameTime.ElapsedGameTime.TotalMilliseconds)) SetWindowTitle(_offlineClip.Status);'
    return once(s,a,a+'\n                if (_offlineClip.IntegratedControls) ClassicUO.Game.OfflineReplay.OfflinePlaybackBarV149.Ensure(UO.World, _offlineClip);')

def patch_viewport(s):
    a='available.Y - ScreenCoordinateY - margin.Y)))'
    return once(s,a,'available.Y - ScreenCoordinateY - margin.Y - (System.Environment.GetEnvironmentVariable("CUO_RPV_DOCKED") == "1" ? 58 : 0))))')

def apply(fork):
    root=fork/'src/ClassicUO.Client';d=root/'Game/OfflineReplay'
    files=[(d/'OfflineClipPlayerV62.cs',patch_transport),(d/'OfflineBootstrapWorldImporter.cs',patch_importer),(root/'Game/UI/Gumps/HealthBarGump.cs',patch_health),(root/'Game/UI/Gumps/StandardSkillsGump.cs',patch_skills_gump),(root/'GameController.cs',patch_controller),(root/'Game/UI/Gumps/WorldViewportGump.cs',patch_viewport)]
    updates=[(p,fn(p.read_text(encoding='utf-8-sig'))) for p,fn in files]
    for p,s in updates:p.write_text(s,encoding='utf-8',newline='\n')
    for src,name in [('OfflineNativeSkillsV149.cs','OfflineSkillsV148.cs'),('OfflinePlaybackBarV149.cs','OfflinePlaybackBarV149.cs')]:
        (d/name).write_bytes((ADAPTER/src).read_bytes())
    return {'product_hotfix':149,'seek_index':'array_refs_and_times','seek_batches':True,'native_controls':True,'native_skills':True,'native_stats':True}
