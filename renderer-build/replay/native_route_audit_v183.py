"""Read-only v183 native map/collision audit of the unchanged v181 movement path.

The v182 speed gate and hard collision veto were demonstrably inappropriate
for Pink Wizard. This patch does NOT use the v182 movement path: it records
ClassicUO's CanWalk decision from the original v181 pose before each 0x97,
then records the v181 outcome and the original 0x20 checkpoints. Only active
with CUO_RPV_ROUTE_AUDIT_V183=1, and limited to the first 35 seconds.
"""
from pathlib import Path


def once(text, old, new, label):
    n=text.count(old)
    if n!=1:
        raise ValueError(f'v183 {label}: expected one anchor, found {n}: {old[:120]!r}')
    return text.replace(old,new,1)

BEFORE_ANCHOR='''            sbyte formerZ = _world.Player.Z;
            if (NativeWalkEnabledV182)'''
BEFORE_REPLACEMENT='''            sbyte formerZ = _world.Player.Z;
            // v183: audit the *unaltered* v181 provisional route. Never let
            // the v182 collision veto run for this opt-in diagnostic.
            if (NativeRouteAuditEnabledV183 && t <= 35000)
                AuditRouteBeforeV183(direction, t, index);
            if (NativeWalkEnabledV182)'''
AFTER_ANCHOR='''                _world.Player.IsRunning = runningV169;
            }
        }

        // v182 isolated native-walk experiment'''
AFTER_REPLACEMENT='''                _world.Player.IsRunning = runningV169;
            }
            if (NativeRouteAuditEnabledV183 && t <= 35000)
                AuditRouteAfterV183(direction, t, index);
        }

        // v182 isolated native-walk experiment'''
RESET_ANCHOR='''            _nativeWalkCheckpointsV182 = _nativeWalkDriftedV182 = 0;'''
RESET_REPLACEMENT=RESET_ANCHOR+'''
            _routeAuditCheckedV183 = _routeAuditConflictsV183 = _routeAuditRedirectsV183 = 0;
            _routeAuditStepsV183 = 0;'''

METHOD_ANCHOR='''        // v182 isolated native-walk experiment'''
METHOD='''        // v183 diagnostic: ClassicUO map/collision and original v181 route.
        // A CanWalk result is evidence from the currently loaded assets, NOT
        // historical proof of a 2009-12 Defiance step. Never reject or redirect
        // the recorded reconstruction on account of this diagnostic.
        internal static bool NativeRouteAuditEnabledV183 =>
            OfflineNativePacketsV164.Enabled &&
            Environment.GetEnvironmentVariable("CUO_RPV_ROUTE_AUDIT_V183") == "1";

        private int _routeAuditCheckedV183, _routeAuditConflictsV183;
        private int _routeAuditRedirectsV183, _routeAuditStepsV183;
        private int _routeAuditFromX, _routeAuditFromY, _routeAuditFromZ, _routeAuditHeading;
        private int _routeAuditMapX, _routeAuditMapY, _routeAuditMapZ, _routeAuditMapDirection;
        private bool _routeAuditCanWalk, _routeAuditMapError;

        private void AuditRouteBeforeV183(byte recordedDirection, long recordingMs, int packetIndex)
        {
            var player = _world.Player;
            if (player == null || player.IsDestroyed) return;
            _routeAuditFromX = player.X;
            _routeAuditFromY = player.Y;
            _routeAuditFromZ = player.Z;
            _routeAuditHeading = (int)player.Direction & 7;
            int d = recordedDirection & 7;
            int x = player.X, y = player.Y;
            sbyte z = player.Z;
            Direction direction = (Direction)d;
            _routeAuditCanWalk = false;
            _routeAuditMapError = false;
            try
            {
                // Same neighbor priming used by the historical v134 fallback.
                for (int dx = -1; dx <= 1; dx++)
                    for (int dy = -1; dy <= 1; dy++)
                        if (x+dx >= 0 && y+dy >= 0 && x+dx <= ushort.MaxValue && y+dy <= ushort.MaxValue)
                            _world.Map.GetChunk(x+dx, y+dy, true);
                _routeAuditCanWalk = player.Pathfinder.CanWalk(ref direction, ref x, ref y, ref z);
            }
            catch (Exception exc)
            {
                // Never let a diagnostic break otherwise working playback.
                _routeAuditMapError = true;
                if (_routeAuditCheckedV183 < 8)
                    Console.WriteLine($"RPV WALK v183 MAP_AUDIT_ERROR index={packetIndex} t={recordingMs} error={exc.GetType().Name}");
            }
            _routeAuditMapX = x;
            _routeAuditMapY = y;
            _routeAuditMapZ = z;
            _routeAuditMapDirection = (int)direction & 7;
        }

        private void AuditRouteAfterV183(byte recordedDirection, long recordingMs, int packetIndex)
        {
            var player = _world.Player;
            if (player == null || player.IsDestroyed) return;
            int d = recordedDirection & 7;
            int dx = player.X - _routeAuditFromX;
            int dy = player.Y - _routeAuditFromY;
            bool tookStep = dx != 0 || dy != 0;
            bool mapAgrees = _routeAuditCanWalk &&
                             _routeAuditMapX == player.X && _routeAuditMapY == player.Y;
            bool redirect = _routeAuditCanWalk && _routeAuditMapDirection != d;
            _routeAuditCheckedV183++;
            if (tookStep) _routeAuditStepsV183++;
            if (tookStep && !mapAgrees) _routeAuditConflictsV183++;
            if (redirect) _routeAuditRedirectsV183++;
            // Read-only, fixed-column log for an evidence-based route analysis.
            Console.WriteLine($"RPV WALK v183 TRACE index={packetIndex} t={recordingMs} packet_dir={d} before={_routeAuditFromX},{_routeAuditFromY},{_routeAuditFromZ} facing={_routeAuditHeading} after={player.X},{player.Y},{player.Z} moved={(tookStep?1:0)} native_ok={(_routeAuditCanWalk?1:0)} native_dir={_routeAuditMapDirection} native_xyz={_routeAuditMapX},{_routeAuditMapY},{_routeAuditMapZ} agrees={(mapAgrees?1:0)} redirected={(redirect?1:0)} map_error={(_routeAuditMapError?1:0)} forced_conflicts={_routeAuditConflictsV183}");
        }

        internal void AuditRouteCheckpointV183(byte[] packet, long recordingMs, int packetIndex)
        {
            if (!NativeRouteAuditEnabledV183 || packet == null || packet.Length != 19 ||
                packet[0] != 0x20 || recordingMs > 35000 || _world.Player == null) return;
            int x = (packet[11] << 8) | packet[12];
            int y = (packet[13] << 8) | packet[14];
            int z = unchecked((sbyte)packet[18]);
            int xyError = Math.Max(Math.Abs(_world.Player.X - x), Math.Abs(_world.Player.Y - y));
            Console.WriteLine($"RPV WALK v183 CHECKPOINT index={packetIndex} t={recordingMs} predicted={_world.Player.X},{_world.Player.Y},{_world.Player.Z} recorded={x},{y},{z} xy_error={xyError} checked={_routeAuditCheckedV183} steps={_routeAuditStepsV183} map_conflicts={_routeAuditConflictsV183} redirects={_routeAuditRedirectsV183}");
            // The original 0x20 handler applies the authoritative correction.
        }

'''


def patch_importer(src):
    if 'NativeRouteAuditEnabledV183' in src: raise ValueError('v183 audit already applied')
    if 'ReplayNativeLocalDirectionV182' not in src:
        raise ValueError('v183 requires native v182 fork, with old v181 path retained')
    src=once(src,BEFORE_ANCHOR,BEFORE_REPLACEMENT,'before original v181 movement')
    src=once(src,AFTER_ANCHOR,AFTER_REPLACEMENT,'after original v181 movement')
    src=once(src,RESET_ANCHOR,RESET_REPLACEMENT,'reset diagnostics')
    src=once(src,METHOD_ANCHOR,METHOD+METHOD_ANCHOR,'audit methods')
    return src


def patch_packets(src):
    anchor='''            int beforeEquipment = record.Packet[0] == 0x78 ? PlayerEquipmentCount() : -1;'''
    addition='''            // v183 read-only checkpoint audit BEFORE native 0x20 handler updates the player.
            if (record.Packet[0] == 0x20 && OfflineBootstrapWorldImporter.NativeRouteAuditEnabledV183)
                _importer.AuditRouteCheckpointV183(record.Packet, time, index);
'''
    return once(src,anchor,addition+anchor,'checkpoint audit')


def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client/Game/OfflineReplay'
    files=[(root/'OfflineBootstrapWorldImporter.cs',patch_importer),
           (root/'OfflineNativePacketsV164.cs',patch_packets)]
    # Fail before writing to either file, preserving the original source on error.
    revisions=[(path,func(path.read_text(encoding='utf-8-sig'))) for path,func in files]
    for path,data in revisions:path.write_text(data,encoding='utf-8',newline='\n')
    return {'read_only_native_collision_and_elevation_audit':True,
            'recording_window_ms':35000,
            'v181_movement_unmodified':True,
            'no_v182_cadence_or_collision_veto':True,
            'recorded_0x20_checkpoint_errors_logged':True,
            'modern_map_findings_not_historically_certified':True,
            'opt_in_pink_wizard_only':True}
