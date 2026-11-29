// Standalone conditional phase reader; NOT wired into ClassicUO or launchers.
// Consumer uses replay-relative time, never a stopwatch or packet arrival.
using System;
using System.IO;
using System.Security.Cryptography;
using System.Text.Json;

namespace ClassicUO.Game.OfflineReplay
{
    internal sealed class OfflineMovementPhaseTrackV93
    {
        internal readonly record struct Pose(long TimeMs, int PacketIndex, long PacketTimeMs,
            string Kind, bool Known, int X, int Y, int Z, int Direction,
            int OffsetX, int OffsetY, int ZOffset, int Progress, int Divisor);
        private readonly Pose[] _rows;
        public long DurationMs { get; }
        public OfflineMovementPhaseTrackV93(string path, string expectedSha256, string expectedManifestSha256)
        {
            if (new FileInfo(path).Length > 32 * 1024 * 1024) throw new InvalidDataException("Phase track too large");
            byte[] data = File.ReadAllBytes(path);
            if (!string.Equals(Convert.ToHexString(SHA256.HashData(data)), expectedSha256, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("Phase track digest mismatch");
            using var doc = JsonDocument.Parse(data);
            var root = doc.RootElement;
            if (root.GetProperty("schema").GetString() != "offline-rpv-conditional-phase-track/1" ||
                root.GetProperty("provenance").GetString() != "conditional_explicit_clock_not_historical_truth" ||
                !string.Equals(root.GetProperty("manifest_sha256").GetString(), expectedManifestSha256, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("Unexpected phase track or manifest");
            DurationMs = root.GetProperty("duration_ms").GetInt64();
            var rows = root.GetProperty("rows");
            if (DurationMs <= 0 || rows.GetArrayLength() == 0) throw new InvalidDataException("Empty phase track");
            _rows = new Pose[rows.GetArrayLength()];
            int i = 0;
            long previousTime = -1, previousPacketTime = -1;
            int previousIndex = -2;
            bool known = false;
            foreach (var row in rows.EnumerateArray())
            {
                long t = row.GetProperty("time_ms").GetInt64(), packetTime = row.GetProperty("packet_time_ms").GetInt64();
                int index = row.GetProperty("packet_index").GetInt32();
                string kind = row.GetProperty("kind").GetString() ?? "";
                if (t < previousTime || t < 0 || t > DurationMs || index < previousIndex || packetTime < 0 || packetTime < previousPacketTime ||
                    (i == 0 && (kind != "bootstrap" || t != 0))) throw new InvalidDataException("Invalid phase order");
                var xyz = row.GetProperty("xyz"); var direction = row.GetProperty("direction");
                var offset = row.GetProperty("native_offset_px");
                if (offset.GetArrayLength() != 2) throw new InvalidDataException("Invalid offset");
                int ox = offset[0].GetInt32(), oy = offset[1].GetInt32(), zoff = row.GetProperty("z_offset").GetInt32();
                int progress = row.GetProperty("progress").GetInt32(), divisor = row.GetProperty("divisor").GetInt32();
                bool isStep = kind == "step_phase" || kind == "step_commit";
                if (kind == "unresolved_barrier")
                {
                    known = false;
                    if (xyz.ValueKind != JsonValueKind.Null || direction.ValueKind != JsonValueKind.Null)
                        throw new InvalidDataException("Unknown barrier cannot claim a position");
                }
                else if (kind == "bootstrap" || kind == "absolute_sync") known = true;
                else if (kind != "turn" && !isStep) throw new InvalidDataException("Unknown action");
                else if (!known) throw new InvalidDataException("Unanchored movement");
                if (kind != "step_phase" && (ox != 0 || oy != 0 || zoff != 0)) throw new InvalidDataException("Stale offsets");
                if (isStep ? (divisor <= 0 || progress <= 0 || progress > divisor || (kind == "step_commit") != (progress == divisor)) : (divisor != 0 || progress != 0))
                    throw new InvalidDataException("Invalid progression");
                int x=0,y=0,z=0,d=0;
                if (known)
                {
                    if (xyz.GetArrayLength() != 3) throw new InvalidDataException("Invalid coordinates");
                    x=xyz[0].GetInt32(); y=xyz[1].GetInt32(); z=xyz[2].GetInt32(); d=direction.GetInt32();
                    if (d<0 || d>7) throw new InvalidDataException("Invalid direction");
                }
                _rows[i++]=new Pose(t,index,packetTime,kind,known,x,y,z,d,ox,oy,zoff,progress,divisor);
                previousTime=t;previousIndex=index;previousPacketTime=packetTime;
            }
        }
        // Rightmost phase at or before replay time. Independent of prior samples.
        public Pose Sample(long replayMs)
        {
            if (replayMs < 0 || replayMs > DurationMs) throw new ArgumentOutOfRangeException(nameof(replayMs));
            int lo=0,hi=_rows.Length;
            while (lo<hi) { int mid=lo+(hi-lo)/2; if (_rows[mid].TimeMs<=replayMs) lo=mid+1; else hi=mid; }
            return _rows[lo-1];
        }
    }
}
