"""v182 opt-in ClassicUO native-collision offline walker for local 0x97.

This is an isolated experiment, not a claim of exact client-prediction parity.
It replaces v134's collision-ignoring provisional step only when explicitly
requested by the v182 wrapper (Pink Wizard). The walking-direction and
height test uses the pinned ClassicUO Pathfinder.CanWalk implementation;
recorded 0x20 positions and real packet timestamps remain authoritative.

No original server, socket, fabricated walk ACK, or backward map teleport.
"""
from pathlib import Path


def once(src, old, new, label):
    n = src.count(old)
    if n != 1:
        raise ValueError(f'v182 {label}: expected one source anchor, found {n}: {old[:105]!r}')
    return src.replace(old, new, 1)

ENTER_OLD='''            bool landmark = OfflineLandmarksV120.TryApply(_world, index, t, 0x97, direction & 7);'''
ENTER_NEW='''            if (NativeWalkEnabledV182)
            {
                // Experimental native-map walker. The live Walk() sends 0x02
                // requests and expects 0x22 ACKs missing from Razor RPV;
                // never invoke that network path in offline replay.
                ReplayNativeLocalDirectionV182(direction, t, index);
                return;
            }
            bool landmark = OfflineLandmarksV120.TryApply(_world, index, t, 0x97, direction & 7);'''

METHOD_ANCHOR='''        private void ApplyForcedStep(byte recordedDirection, long time)'''
METHOD='''        // v182 isolated native-walk experiment, opt-in per recording.
        // This follows ClassicUO PlayerMobile.Walk's turn-first semantics and
        // delegates terrain, statics, doors, stairs and Z to Pathfinder.CanWalk.
        // Unlike the live client it commits only *recorded* 0x97 steps; no
        // invented client requests, synthetic confirmations or arbitrary paths.
        internal static bool NativeWalkEnabledV182 =>
            OfflineNativePacketsV164.Enabled &&
            Environment.GetEnvironmentVariable("CUO_RPV_NATIVE_WALK_V182") == "1";

        private int _nativeWalkTurnsV182, _nativeWalkStepsV182, _nativeWalkBlockedV182, _nativeWalkCadenceHeldV182;
        private long _lastNativeAcceptedStepMsV182 = -1;
        private int _nativeWalkCheckpointsV182, _nativeWalkDriftedV182;

        internal void AuditNativeCheckpointV182(byte[] packet, long recordingMs, int packetIndex)
        {
            if (!NativeWalkEnabledV182 || packet == null || packet.Length != 19 || packet[0] != 0x20)
                return;
            // Exact 0x20 packet layout from ClassicUO.PacketHandlers.UpdatePlayer.
            int x = (packet[11] << 8) | packet[12];
            int y = (packet[13] << 8) | packet[14];
            sbyte z = unchecked((sbyte)packet[18]);
            int discrepancy = Math.Max(Math.Abs(_world.Player.X - x), Math.Abs(_world.Player.Y - y));
            _nativeWalkCheckpointsV182++;
            if (discrepancy > 1) _nativeWalkDriftedV182++;
            Console.WriteLine($"RPV WALK v182 CHECKPOINT index={packetIndex} t={recordingMs} target={x},{y},{z} native={_world.Player.X},{_world.Player.Y},{_world.Player.Z} xy_error={discrepancy} checkpoints={_nativeWalkCheckpointsV182} drifted_gt_1={_nativeWalkDriftedV182} steps={_nativeWalkStepsV182} turns={_nativeWalkTurnsV182} blocked={_nativeWalkBlockedV182} cadence_held={_nativeWalkCadenceHeldV182}");
            // A server correction/teleport starts a new movement cadence.
            _lastNativeAcceptedStepMsV182 = -1;
            // Do NOT move the player here: the original 0x20 native packet
            // handler immediately below applies its authoritative server pose.
        }

        private void ReplayNativeLocalDirectionV182(byte recorded, long recordingMs, int packetIndex)
        {
            var player = _world.Player;
            if (player == null || player.IsDestroyed) return;
            int d = recorded & 7;
            Direction requested = (Direction)d;
            if (((int)player.Direction & 7) != d)
            {
                // Matches the ordinary first part of PlayerMobile.Walk:
                // a changed heading is normally a turn request, not a tile.
                player.Direction = requested;
                _nativeWalkTurnsV182++;
                return;
            }
            // Respect the original client cadence: the RPV can contain more
            // server direction packets than actually traversed tiles. Do not
            // manufacture a new tile for each 100ms direction packet on foot.
            bool mountedSpeed = player.IsMounted ||
                player.SpeedMode == CharacterSpeedType.FastUnmount ||
                player.SpeedMode == CharacterSpeedType.FastUnmountAndCantRun || player.IsFlying;
            // Use native movement-speed constants directly: historical
            // cumulative forks differ in TimeToCompleteMovement overloads.
            int originalStepMs = mountedSpeed
                ? (_localRunCandidateV169 ? MovementSpeed.STEP_DELAY_MOUNT_RUN : MovementSpeed.STEP_DELAY_MOUNT_WALK)
                : (_localRunCandidateV169 ? MovementSpeed.STEP_DELAY_RUN : MovementSpeed.STEP_DELAY_WALK);
            int minimumGapMs = Math.Max(1, originalStepMs * 4 / 5); // timing jitter, not interpolation
            if (_lastNativeAcceptedStepMsV182 >= 0 &&
                recordingMs - _lastNativeAcceptedStepMsV182 < minimumGapMs)
            {
                _nativeWalkCadenceHeldV182++;
                return;
            }
            int x = player.X, y = player.Y;
            sbyte z = player.Z;
            // CanWalk consults neighboring map chunks, including the two
            // cardinal neighbors for a diagonal step. Load them deterministically.
            for (int dx = -1; dx <= 1; dx++)
                for (int dy = -1; dy <= 1; dy++)
                    if (x + dx >= 0 && y + dy >= 0 && x + dx <= ushort.MaxValue && y + dy <= ushort.MaxValue)
                        _world.Map.GetChunk(x + dx, y + dy, true);
            Direction nativeDirection = requested;
            bool canStep = player.Pathfinder.CanWalk(ref nativeDirection, ref x, ref y, ref z);
            // CanWalk may redirect an obstructed diagonal to a side tile.
            // Don't silently invent that redirected move for this recording.
            bool validStep = canStep && ((int)nativeDirection & 7) == d
                && x >= 0 && x <= ushort.MaxValue && y >= 0 && y <= ushort.MaxValue
                && Math.Max(Math.Abs(x - player.X), Math.Abs(y - player.Y)) == 1;
            if (!validStep)
            {
                _nativeWalkBlockedV182++;
                if (_nativeWalkBlockedV182 <= 20 || _nativeWalkBlockedV182 % 100 == 0)
                    Console.WriteLine($"RPV WALK v182 BLOCKED index={packetIndex} t={recordingMs} attempted_dir={d} native_dir={(int)nativeDirection & 7} x={player.X} y={player.Y} z={player.Z} can_walk={canStep} blocked_total={_nativeWalkBlockedV182}; no collision-ignoring fallback");
                return;
            }
            // Authoritative direction and traversable tile, no extrapolation.
            player.ClearSteps();
            player.Direction = requested;
            player.SetInWorldTile((ushort)x, (ushort)y, z);
            _world.RangeSize = new Point(x, y);
            _nativeWalkStepsV182++;
            _lastNativeAcceptedStepMsV182 = recordingMs;
            // Retain v169 native animation selection from the *recorded* cadence.
            long now = ClassicUO.Time.Ticks;
            if (player.LastStepTime == 0 || now - player.LastStepTime > Constants.WALKING_DELAY)
            {
                if (!player.AnimationFromServer) player.SetAnimation(0xFF);
            }
            player.LastStepTime = (uint)now;
            player.IsRunning = ClassifyLocalLocomotionV169(recordingMs);
            if (_nativeWalkStepsV182 % 500 == 0)
                Console.WriteLine($"RPV WALK v182 PROGRESS index={packetIndex} t={recordingMs} position={x},{y},{z} steps={_nativeWalkStepsV182} turns={_nativeWalkTurnsV182} blocked={_nativeWalkBlockedV182} cadence_held={_nativeWalkCadenceHeldV182}");
        }

'''


def patch_importer(src):
    if 'ReplayNativeLocalDirectionV182(' in src:
        raise ValueError('v182 experimental native walking already installed')
    if 'ClassifyLocalLocomotionV169(long recordingMs)' not in src or 'TryApplyAcknowledgedPreview(delta, t)' not in src:
        raise ValueError('v182 requires the verified v169 locomotion and v134 fallback baseline')
    src = once(src, ENTER_OLD, ENTER_NEW, 'native-walk dispatch gate')
    src = once(src, METHOD_ANCHOR, METHOD + METHOD_ANCHOR, 'native-walk method')
    src = once(src, '            ForcedAccepted = ForcedRejected = 0;',
               '            ForcedAccepted = ForcedRejected = 0;\n'
               '            _nativeWalkTurnsV182 = _nativeWalkStepsV182 = _nativeWalkBlockedV182 = _nativeWalkCadenceHeldV182 = 0;\n'
               '            _lastNativeAcceptedStepMsV182 = -1;\n'
               '            _nativeWalkCheckpointsV182 = _nativeWalkDriftedV182 = 0;',
               'rewind audit counters')
    return src


CHECKPOINT_OLD='''            int beforeEquipment = record.Packet[0] == 0x78 ? PlayerEquipmentCount() : -1;'''
CHECKPOINT_NEW='''            // Compare the experimental native route with the next original
            // server-authoritative 0x20 pose, BEFORE the native handler applies it.
            // Diagnostic-only; never rewrite or drop a recorded checkpoint.
            if (record.Packet[0] == 0x20 && OfflineBootstrapWorldImporter.NativeWalkEnabledV182)
                _importer.AuditNativeCheckpointV182(record.Packet, time, index);
            int beforeEquipment = record.Packet[0] == 0x78 ? PlayerEquipmentCount() : -1;'''


def patch_packets(src):
    return once(src, CHECKPOINT_OLD, CHECKPOINT_NEW, 'authoritative recorded checkpoint audit')


def apply(fork):
    root = Path(fork) / 'src/ClassicUO.Client/Game/OfflineReplay'
    targets = [(root / 'OfflineBootstrapWorldImporter.cs', patch_importer),
               (root / 'OfflineNativePacketsV164.cs', patch_packets)]
    result = [(path, fn(path.read_text(encoding='utf-8-sig'))) for path, fn in targets]
    for path, src in result:
        path.write_text(src, encoding='utf-8', newline='\n')
    return {'opt_in_native_collision_walker': True,
            'classicuo_pathfinder_canwalk': True,
            'client_direction_turn_semantics': True,
            'recorded_0x20_checkpoint_audits': True,
            'recorded_packets_and_timestamps_unchanged': True,
            'no_live_socket_or_synthetic_ack': True,
            'old_v181_fallback_retained_for_other_recordings': True}
