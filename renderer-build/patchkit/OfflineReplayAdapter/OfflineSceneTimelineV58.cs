// Offline RPV Player v0.58, SOURCE ONLY: neutral timeline/controller for a future ClassicUO fork.
// This does NOT initialize ClassicUO GameScene; it deliberately contains no sockets/network calls.
// Requires .NET 8 for System.Text.Json. Not compiled in the current build environment.
using System;
using System.Collections.Generic;
using System.IO;
using System.Text.Json;
using System.Threading;

namespace ClassicUO.Game.OfflineReplay
{
    /// <summary>
    /// ClassicUO's host must implement these on its GAME THREAD. ResetWorld
    /// must clear the prior scene/recreate it before applying the new snapshot;
    /// ApplyDelta must use the typed normalized scene semantics. Neither may
    /// call live packet handlers or network APIs. RenderAt must NOT synthesize
    /// positions or sprite phases not present in the recorded scene model.
    /// JsonElements passed to these methods are only valid during the call;
    /// clone any properties that the sink needs to retain.
    /// </summary>
    internal interface IOfflineSceneSinkV58
    {
        void ResetWorld(JsonElement snapshot);
        void ApplyDelta(JsonElement delta);
        void PresentAt(long replayTimeMs);
    }

    internal sealed class OfflineSceneTimelineV58
    {
        private sealed record Packet(long TimeMs, string Json);
        private sealed record Checkpoint(long TimeMs, int PacketIndex, string WorldJson);
        private readonly List<Packet> _packets = new();
        private readonly List<Checkpoint> _checkpoints = new();
        private readonly IOfflineSceneSinkV58 _sink;
        private readonly int _gameThread;
        private readonly long _durationMs;
        private int _nextPacket;
        private long _positionMs;
        private bool _initialized;
        private bool _playing;
        private decimal _subMs;
        private decimal _rate = 1m;

        public long PositionMs => _positionMs;
        public bool IsPlaying => _playing;
        public int AppliedPacketCount => _nextPacket;
        public int PacketCount => _packets.Count;
        public long DurationMs => _durationMs;

        /// <summary>
        /// An explicit, required integrity validator runs BEFORE this controller
        /// accepts the feed. Wire to the v0.56 SceneFeedValidator.Check after
        /// making it available in the ClassicUO fork. Do not pass a no-op.
        /// </summary>
        public OfflineSceneTimelineV58(string path, Action<string> validateFeed,
                                       IOfflineSceneSinkV58 sink)
        {
            if (string.IsNullOrWhiteSpace(path)) throw new ArgumentException("Feed path required");
            if (validateFeed == null) throw new ArgumentNullException(nameof(validateFeed));
            _sink = sink ?? throw new ArgumentNullException(nameof(sink));
            _gameThread = Thread.CurrentThread.ManagedThreadId;
            validateFeed(path); // A validation FAILURE must throw. No partial use.

            using var lines = File.ReadLines(path).GetEnumerator();
            if (!lines.MoveNext()) throw new InvalidDataException("Missing manifest");
            using var manifest = JsonDocument.Parse(lines.Current);
            JsonElement root = manifest.RootElement;
            if (root.GetProperty("kind").GetString() != "manifest" ||
                root.GetProperty("schema").GetString() != "offline-rpv-scene-mutations/1" ||
                root.GetProperty("server_connection_required").ValueKind != JsonValueKind.False)
                throw new InvalidDataException("Unexpected or network-requiring replay feed");
            _durationMs = root.GetProperty("duration_ms").GetInt64();
            int expected = root.GetProperty("packet_count").GetInt32();
            if (_durationMs < 0 || _durationMs > 48L * 60 * 60 * 1000 || expected < 0 || expected > 2000000)
                throw new InvalidDataException("Feed capacity exceeded");

            if (!lines.MoveNext()) throw new InvalidDataException("Missing initial world");
            using var initial = JsonDocument.Parse(lines.Current);
            if (initial.RootElement.GetProperty("kind").GetString() != "snapshot")
                throw new InvalidDataException("Expected initial snapshot");
            JsonElement initialWorld = initial.RootElement.GetProperty("world");
            if (initialWorld.GetProperty("packet_index").GetInt32() != 0)
                throw new InvalidDataException("Bad initial snapshot cursor");
            _checkpoints.Add(new Checkpoint(initialWorld.GetProperty("time_ms").GetInt64(), 0,
                                            initialWorld.GetRawText()));

            long lastMs = -1;
            bool complete = false;
            while (lines.MoveNext())
            {
                using var parsed = JsonDocument.Parse(lines.Current);
                var entry = parsed.RootElement;
                string? kind = entry.GetProperty("kind").GetString();
                if (kind == "delta")
                {
                    int idx = entry.GetProperty("index").GetInt32();
                    long t = entry.GetProperty("time_ms").GetInt64();
                    if (idx != _packets.Count || t < lastMs || t > _durationMs)
                        throw new InvalidDataException("Scene feed event order error");
                    _packets.Add(new Packet(t, entry.GetRawText()));
                    lastMs = t;
                }
                else if (kind == "checkpoint")
                {
                    var world = entry.GetProperty("world");
                    long t = world.GetProperty("time_ms").GetInt64();
                    int idx = world.GetProperty("packet_index").GetInt32();
                    if (idx != _packets.Count || t < lastMs || t > _durationMs)
                        throw new InvalidDataException("Checkpoint cursor mismatch");
                    _checkpoints.Add(new Checkpoint(t, idx, world.GetRawText()));
                }
                else if (kind == "end")
                {
                    if (entry.GetProperty("packet_count").GetInt32() != expected ||
                        _packets.Count != expected ||
                        entry.GetProperty("last_packet_time_ms").GetInt64() != lastMs ||
                        lines.MoveNext())
                        throw new InvalidDataException("Invalid final record or trailing feed data");
                    complete = true;
                    break;
                }
                else throw new InvalidDataException("Unexpected feed record");
            }
            if (!complete) throw new InvalidDataException("Truncated feed");
            // Checkpoints are sorted naturally by packet index as the reader proceeds.
        }

        private void RequireGameThread()
        {
            if (Thread.CurrentThread.ManagedThreadId != _gameThread)
                throw new InvalidOperationException("Offline scene must be driven by ClassicUO game thread");
        }

        private int LastIndexThrough(long targetMs)
        {
            int left = 0, right = _packets.Count;
            while (left < right)
            {
                int mid = left + (right - left) / 2;
                if (_packets[mid].TimeMs <= targetMs) left = mid + 1;
                else right = mid;
            }
            return left; // Includes ALL same-timestamp packet records.
        }

        private Checkpoint LatestCheckpoint(long targetMs)
        {
            Checkpoint best = _checkpoints[0];
            foreach (Checkpoint point in _checkpoints)
            {
                if (point.TimeMs <= targetMs && point.PacketIndex >= best.PacketIndex)
                    best = point;
            }
            return best;
        }

        public void Seek(long targetMs)
        {
            RequireGameThread();
            long target = Math.Clamp(targetMs, 0, _durationMs);
            int through = LastIndexThrough(target);
            Checkpoint checkpoint = LatestCheckpoint(target);
            bool restore = !_initialized || target < _positionMs ||
                (checkpoint.PacketIndex > _nextPacket &&
                 through - _nextPacket > through - checkpoint.PacketIndex + 128);
            if (restore)
            {
                using var snap = JsonDocument.Parse(checkpoint.WorldJson);
                _sink.ResetWorld(snap.RootElement);
                _nextPacket = checkpoint.PacketIndex;
                _initialized = true;
            }
            for (; _nextPacket < through; _nextPacket++)
            {
                using var record = JsonDocument.Parse(_packets[_nextPacket].Json);
                _sink.ApplyDelta(record.RootElement);
            }
            _positionMs = target;
            _sink.PresentAt(target);
        }

        public void Play() { RequireGameThread(); if (_positionMs < _durationMs) _playing = true; }
        public void Pause() { RequireGameThread(); _playing = false; }
        public void SetSpeed(decimal speed)
        {
            RequireGameThread();
            if (speed != 0.25m && speed != 0.5m && speed != 1m && speed != 2m && speed != 4m)
                throw new ArgumentOutOfRangeException(nameof(speed));
            _rate = speed;
        }
        public void Tick(int elapsedMs)
        {
            RequireGameThread();
            if (elapsedMs < 0 || elapsedMs > 60000) throw new ArgumentOutOfRangeException(nameof(elapsedMs));
            if (!_playing) return;
            _subMs += elapsedMs * _rate;
            long wholeMs = decimal.ToInt64(decimal.Floor(_subMs));
            _subMs -= wholeMs;
            Seek(Math.Min(_durationMs, _positionMs + wholeMs));
            if (_positionMs >= _durationMs) _playing = false;
        }
    }
}
