"""Experimental cumulative v133 patch: acknowledged steps never depend on a collision veto.
The turn-first fallback is a provisional historical model, not a known XY trajectory.
Only the native replay importer is changed; the live client pathfinder is untouched.
"""
from patch_ack_reconstruction_v133 import apply as base_apply
from patch_presentation_v109 import once, sha, ADAPTER

# The historical adapter body must match exactly; refuse unexpected source.
REFERENCE = (ADAPTER / 'OfflineBootstrapWorldImporter_v61.cs').read_text(encoding='utf-8-sig')
COMMENT = '        // Directional commands do not contain an absolute destination.'
START = '        private void ApplyForcedStep(byte recordedDirection, long time)'
END = '            Console.WriteLine($"RPV step {time} ms dir={recordedDirection & 7}: {PositionStatus}, accepted={ForcedAccepted}, rejected={ForcedRejected}");\n        }\n\n'
OLD = REFERENCE[REFERENCE.index(START):REFERENCE.index(END) + len(END)]
NEW = '''        // Offline-only provisional fallback for acknowledged commands whose paths
        // are not yet fully corroborated. Never let present-day obstacles veto XY.
        private void ApplyForcedStep(byte recordedDirection, long time)
        {
            var player = _world.Player;
            int bx = player.X, by = player.Y;
            int d = recordedDirection & 7;
            bool step = ((int)player.Direction & 7) == d;
            int[] dx = { 0, 1, 1, 1, 0, -1, -1, -1 };
            int[] dy = { -1, -1, 0, 1, 1, 1, 0, -1 };
            int x = bx + (step ? dx[d] : 0), y = by + (step ? dy[d] : 0);
            if (x < 0 || y < 0 || x > ushort.MaxValue || y > ushort.MaxValue)
            {
                ForcedRejected++;
                Console.WriteLine($"RPV v134 invalid coordinate t={time} xy={x},{y}; no map collision veto");
                return;
            }
            sbyte z = player.Z;
            string zSource = "turn";
            if (step)
            {
                // Native walking logic may suggest height, but cannot change destination,
                // facing or whether the acknowledged movement is applied.
                int nx = bx, ny = by; sbyte nz = z; var dir = (Direction)d;
                for (int ax = -1; ax <= 1; ax++) for (int ay = -1; ay <= 1; ay++)
                    if (bx+ax >= 0 && by+ay >= 0 && bx+ax <= ushort.MaxValue && by+ay <= ushort.MaxValue)
                        _world.Map.GetChunk(bx+ax, by+ay, true);
                if (player.Pathfinder.CanWalk(ref dir, ref nx, ref ny, ref nz) && nx == x && ny == y)
                { z = nz; zSource = "local_map"; }
                else zSource = "UNVERIFIED_previous_z";
            }
            player.ClearSteps();
            player.Direction = (Direction)d;
            player.SetInWorldTile((ushort)x, (ushort)y, z);
            _world.RangeSize = new Point(x, y);
            ForcedAccepted++;
            Console.WriteLine($"RPV v134 PROVISIONAL ACK t={time} action={(step ? "step" : "turn")} xy={x},{y} z={z} z_source={zSource}");
        }

'''

def patch_importer(s):
    comment = REFERENCE[REFERENCE.index(COMMENT):REFERENCE.index(START)]
    return once(once(s, comment, ""), OLD, NEW)

def apply(fork):
    report = base_apply(fork)
    p = fork / 'src/ClassicUO.Client/Game/OfflineReplay/OfflineBootstrapWorldImporter.cs'
    p.write_text(patch_importer(p.read_text(encoding='utf-8-sig')), encoding='utf-8', newline='\n')
    report.update(importer_sha256=sha(p), acknowledged_fallback='v134_provisional_turn_first_no_collision_veto')
    return report
