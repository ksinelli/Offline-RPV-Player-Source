// Offline replay test controller. Requires compilation against the pinned ClassicUO source.
using System;
using System.IO;
using System.Security.Cryptography;
using System.Text.Json;
using ClassicUO.Game.OfflineReplay;

namespace ClassicUO.Game.OfflineReplay
{
    internal sealed class OfflineClipPlayerV60 : IDisposable
    {
        private readonly OfflineBootstrapWorldImporter _importer;
        private readonly JsonDocument _document;
        private readonly JsonElement _events;
        private readonly long _start, _end;
        private double _position;
        private int _next;
        private long _lastTitle = -1;
        private bool _playing, _failed;
        public string Status => $"RPV {TimeSpan.FromMilliseconds(_position):mm\\:ss\\.fff} / {TimeSpan.FromMilliseconds(_end):mm\\:ss} | {(_failed ? "STOPPED - ERROR" : _position >= _end ? "COMPLETE" : _playing ? "PLAYING" : "PAUSED (F8)")}";
        public OfflineClipPlayerV60(OfflineBootstrapWorldImporter importer, string bootstrapPath, string clipPath)
        {
            _importer = importer;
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
            Console.WriteLine($"Offline RPV: {_events.GetArrayLength()} packets ready; F8 starts/pauses the clip at {_start} ms");
        }
        public void Toggle()
        {
            if (_failed || _position >= _end) return;
            _playing = !_playing;
            _lastTitle = -1;
            Console.WriteLine($"Offline RPV: {Status}");
        }
        // Only called on the game thread. On mutation failure, stop rather than advancing
        // the cursor or concealing a corrupted world. Restart the test to recover.
        public bool Tick(double elapsedMs)
        {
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
            long title = (long)_position / 1000;
            if (title == _lastTitle) return false;
            _lastTitle = title;
            return true;
        }
        public void Dispose() => _document.Dispose();
    }
}
