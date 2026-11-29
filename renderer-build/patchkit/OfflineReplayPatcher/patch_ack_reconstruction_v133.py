"""Cumulative v120 + endpoint-bracketed XY preview. Source-only until Windows build.
Runtime checks bind rows to current pose and the original 0x97 event. Native geometry
may supply height only, never veto an acknowledged XY step in an eligible interval.
"""
from patch_landmarks_v120 import apply as base_apply
from patch_presentation_v109 import once,sha
ANCHOR='            if (packetId == 0x97 && !landmarkApplied) ApplyForcedStep(delta.GetProperty("forced_direction").GetByte(), t);'
METHOD='''        private bool TryApplyAcknowledgedPreview(JsonElement delta, long t)
        {
            if (!delta.TryGetProperty("ack_reconstruction", out var row)) return false;
            var p = _world.Player;
            int index = delta.GetProperty("index").GetInt32();
            int d = delta.GetProperty("forced_direction").GetByte() & 7;
            var before = row.GetProperty("before_xy"); var after = row.GetProperty("after_xy");
            int x = after[0].GetInt32(), y = after[1].GetInt32();
            int bx = before[0].GetInt32(), by = before[1].GetInt32();
            int facing = row.GetProperty("before_facing").GetInt32();
            if (row.GetProperty("index").GetInt32() != index || row.GetProperty("time_ms").GetInt64() != t ||
                row.GetProperty("direction").GetInt32() != d || row.GetProperty("anchor_index").GetInt32() <= index ||
                x < 0 || y < 0 || x > ushort.MaxValue || y > ushort.MaxValue ||
                p.X != bx || p.Y != by || ((int)p.Direction & 7) != facing) return false;
            bool step = d == facing;
            if (row.GetProperty("action").GetString() != (step ? "step" : "turn")) return false;
            int[] dx = { 0, 1, 1, 1, 0, -1, -1, -1 };
            int[] dy = { -1, -1, 0, 1, 1, 1, 0, -1 };
            if (x != bx+(step?dx[d]:0) || y != by+(step?dy[d]:0)) return false;
            sbyte z = p.Z;
            string zSource = "turn";
            if (step)
            {
                var candidate = row.GetProperty("z");
                if (candidate.ValueKind == JsonValueKind.Number)
                { z = checked((sbyte)candidate.GetInt32()); zSource = "conditional_witness"; }
                else
                {
                    int nx = bx, ny = by; sbyte nz = p.Z; var dir = (Direction)d;
                    for (int ax=-1; ax<=1; ax++) for (int ay=-1; ay<=1; ay++) _world.Map.GetChunk(bx+ax, by+ay, true);
                    if (p.Pathfinder.CanWalk(ref dir, ref nx, ref ny, ref nz) && nx == x && ny == y)
                    { z = nz; zSource = "local_map"; }
                    else zSource = "UNVERIFIED_previous_z";
                }
            }
            p.ClearSteps(); p.Direction = (Direction)d;
            p.SetInWorldTile((ushort)x, (ushort)y, z); _world.RangeSize = new Point(x,y);
            Console.WriteLine($"RPV v133 conditional ACK index={index} t={t} xy={x},{y} z={z} z_source={zSource}");
            return true;
        }

'''
def patch_importer(s):
    s=once(s,ANCHOR,'            if (packetId == 0x97 && !landmarkApplied && !TryApplyAcknowledgedPreview(delta, t)) ApplyForcedStep(delta.GetProperty("forced_direction").GetByte(), t);')
    anchor='        private void ApplyForcedStep(byte recordedDirection, long time)'
    return once(s,anchor,METHOD+anchor)
def apply(fork):
    report=base_apply(fork);p=fork/'src/ClassicUO.Client/Game/OfflineReplay/OfflineBootstrapWorldImporter.cs';p.write_text(patch_importer(p.read_text(encoding='utf-8-sig')),encoding='utf-8',newline='\n');report['importer_sha256']=sha(p);return report
