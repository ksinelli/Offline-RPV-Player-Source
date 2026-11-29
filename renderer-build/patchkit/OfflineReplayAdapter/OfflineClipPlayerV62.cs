// Offline replay test controller. Requires compilation against the pinned ClassicUO source.
using System;
using System.IO;
using System.Security.Cryptography;
using System.Text.Json;
using ClassicUO.Game.OfflineReplay;

namespace ClassicUO.Game.OfflineReplay
{
    internal sealed class OfflineClipPlayerV62 : IDisposable
    {
        private readonly OfflineBootstrapWorldImporter _importer;
        private readonly JsonDocument _document;
        private readonly JsonElement _events;
        private readonly long _start, _end;
        private readonly string _bootstrapPath, _controlPath;
        private long _lastStatusWrite, _lastControlPoll;
        private long _statusSequence;
        private long _lastTransportWarning = -10000;
        // Transport faults are independent of replay/world mutations. Never let a
        // transient Windows file lock cause the game loop to terminate.
        private static bool IsTransportError(Exception ex) => ex is IOException || ex is UnauthorizedAccessException;
        private void TransportWarning(string operation, Exception ex)
        {
            long now = Environment.TickCount64;
            if (now - _lastTransportWarning < 5000) return;
            _lastTransportWarning = now;
            Console.WriteLine($"RPV controls: {operation} temporarily unavailable ({ex.GetType().Name}); will retry");
        }
        private readonly Action _fitViewport;
        private double _position;
        private int _next;
        private long _lastTitle = -1;
        private bool _playing, _failed;
        public string Status => $"RPV {TimeSpan.FromMilliseconds(_position):mm\\:ss\\.fff} / {TimeSpan.FromMilliseconds(_end):mm\\:ss} | {(_failed ? "STOPPED - ERROR" : _position >= _end ? "COMPLETE" : _playing ? "PLAYING" : "PAUSED (F8)")}";
        public OfflineClipPlayerV62(OfflineBootstrapWorldImporter importer, string bootstrapPath, string clipPath, Action fitViewport)
        {
            _importer = importer;
            _bootstrapPath = bootstrapPath;
            _fitViewport = fitViewport;
            _controlPath = Environment.GetEnvironmentVariable("CUO_RPV_CONTROL") ?? "";
            var bytes = File.ReadAllBytes(clipPath);
            if (bytes.Length > 64 * 1024 * 1024) throw new InvalidDataException("Clip too large");
            string expected = Environment.GetEnvironmentVariable("CUO_RPV_CLIP_SHA256") ?? "";
            if (!string.Equals(Convert.ToHexString(SHA256.HashData(bytes)), expected, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("Playback clip checksum mismatch");
            _document = JsonDocument.Parse(bytes);
            var root = _document.RootElement;
            if (root.GetProperty("schema").GetString() != "offline-rpv-native-clip/1") throw new InvalidDataException("Wrong clip schema");
            string digest = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(bootstrapPath)));
            if (!string.Equals(digest, root.GetProperty("bootstrap_sha256").GetString(), StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("Playback clip and bootstrap do not match");
            _position = _start = root.GetProperty("start_ms").GetInt64();
            _end = root.GetProperty("end_ms").GetInt64();
            if (_start != importer.CurrentReplayTimeMs || _end <= _start) throw new InvalidDataException("Invalid replay bounds");
            _events = root.GetProperty("events");
            int index = root.GetProperty("initial_packet_index").GetInt32();
            long last = _start;
            foreach (var e in _events.EnumerateArray())
            {
                long t = e.GetProperty("time_ms").GetInt64();
                if (e.GetProperty("index").GetInt32() != index++ || t < last || t > _end || e.GetProperty("kind").GetString() != "delta")
                    throw new InvalidDataException("Invalid clip packet order");
                last = t;
            }
            Console.WriteLine($"Offline RPV: {_events.GetArrayLength()} packets ready; Playback panel or F8 starts/pauses the clip at {_start} ms");
        }
        public void Toggle()
        {
            if (_failed) return;
            if (_position >= _end) { Seek(_start); if (_failed) return; }
            _playing = !_playing;
            _lastTitle = -1;
            Console.WriteLine($"Offline RPV: {Status}");
        }
        // Only called on the game thread. On mutation failure, stop rather than advancing
        // the cursor or concealing a corrupted world. Restart the test to recover.
        private void Seek(long requested)
        {
            _playing = false;
            try
            {
                long target = Math.Clamp(requested, _start, _end);
                _importer.ResetSnapshot(_bootstrapPath);
                _next = 0;
                while (_next < _events.GetArrayLength() && _events[_next].GetProperty("time_ms").GetInt64() <= target)
                { _importer.ApplyDelta(_events[_next]); _next++; }
                _position = target;
                _failed = false;
                _lastTitle = -1;
                Console.WriteLine($"RPV seek to {target} ms: {_importer.PositionStatus}; {_next} packets");
            }
            catch (Exception ex) { _failed = true; _lastTitle = -1; Console.WriteLine($"RPV seek failed: {ex}"); }
        }
        private void PollControls()
        {
            if (string.IsNullOrEmpty(_controlPath) || Environment.TickCount64 - _lastControlPoll < 40) return;
            _lastControlPoll = Environment.TickCount64;
            if (!Directory.Exists(_controlPath)) return;
            string[] files;
            try { files = Directory.GetFiles(_controlPath, "cmd_*.txt"); }
            catch (Exception ex) when (IsTransportError(ex)) { TransportWarning("command listing", ex); return; }
            Array.Sort(files, StringComparer.Ordinal);
            foreach (string file in files)
            {
                string cmd;
                try { cmd = File.ReadAllText(file).Trim(); File.Delete(file); }
                catch (Exception ex) when (IsTransportError(ex))
                {
                    // Retry this command before processing later commands.
                    TransportWarning("command read/delete", ex);
                    break;
                }
                if (cmd == "toggle") Toggle();
                else if (cmd == "pause") _playing = false;
                else if (cmd == "restart") Seek(_start);
                else if (cmd == "fit") _fitViewport();
                else if (cmd.StartsWith("seek ") && long.TryParse(cmd.AsSpan(5), out long t)) Seek(t);
            }
        }
        private void PublishStatus()
        {
            if (string.IsNullOrEmpty(_controlPath) || Environment.TickCount64 - _lastStatusWrite < 100) return;
            _lastStatusWrite = Environment.TickCount64;
            try
            {
                // Alternate slots so a reader of one slot rarely conflicts with the
                // writer of the next. The reader chooses the highest sequence.
                long seq = ++_statusSequence;
                string file = Path.Combine(_controlPath, $"status_{seq % 2}.json");
                // Explicit JSON writer also works when reflection-based JSON is
                // disabled in the eventual native/AOT build.
                using (var stream = File.Create(file + ".tmp"))
                using (var writer = new Utf8JsonWriter(stream))
                {
                    writer.WriteStartObject();
                    writer.WriteNumber("sequence", seq);
                    writer.WriteNumber("position", (long)_position);
                    writer.WriteNumber("start", _start);
                    writer.WriteNumber("end", _end);
                    writer.WriteBoolean("playing", _playing);
                    writer.WriteBoolean("failed", _failed);
                    writer.WriteString("xyz", _importer.PositionStatus);
                    writer.WriteEndObject();
                    writer.Flush();
                }
                File.Move(file + ".tmp", file, true);
            }
            catch (Exception ex) when (IsTransportError(ex))
            {
                // Windows readers, antivirus software, or a temporarily unavailable
                // directory may deny an atomic rename. Leave the last good status
                // visible and retry in the next scheduled publish. Never sleep here.
                TransportWarning("status publish", ex);
            }
        }
        public bool Tick(double elapsedMs)
        {
            PollControls();
            if (_playing)
            {
                double target = Math.Min(_end, _position + Math.Max(0, elapsedMs));
                try
                {
                    while (_next < _events.GetArrayLength() && _events[_next].GetProperty("time_ms").GetInt64() <= target)
                    {
                        _importer.ApplyDelta(_events[_next]);
                        _next++;
                    }
                    _position = target;
                    if (_position >= _end)
                    {
                        _playing = false;
                        Console.WriteLine($"Offline RPV clip complete: {_next} packets applied; position {_position} ms");
                    }
                }
                catch (Exception ex)
                {
                    _failed = true; _playing = false; _lastTitle = -1;
                    Console.WriteLine($"Offline RPV clip failed at event {_next}, target {target} ms: {ex}");
                }
            }
            PublishStatus();
            long title = (long)_position / 1000;
            if (title == _lastTitle) return false;
            _lastTitle = title;
            return true;
        }
        public void Dispose() => _document.Dispose();
    }
}
