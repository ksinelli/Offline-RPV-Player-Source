"""v174: deterministic presentation lifecycle at actual playback clock.

On v173 the lifecycle observer advances only when a recorded packet is applied.
A seek can finish between packets and resume without the visibility rules being
sampled at the precise requested timestamp. The visual state also relies on
conditional provisional-player range crossings, which may vary with seek path.

This update:
* samples visibility/field/death lifetimes on the official seek endpoint and
  every forward playback tick (recorded clock, not elapsed real-time);
* adds conservative, recording-specific remote absence evidence: remote actor
  has a >=20s 0x77/0x78 silence ending in a new 0x78 full update, and >=16
  recorded local direction requests during the silence. Hide starts no earlier
  than 7s after the actor's last pose and the 16th local direction request.
* recomputes this suppression solely from the target timestamp, independent of
  the sequence of previous seeks, until the next 0x78 full reintroduction;
* never modifies recorded packets, game-world coordinates or corpse state.

This is explicitly a visualization inference, not proof of exact historical
server eviction, and applies only to Defiance UOR recordings.
"""
from pathlib import Path


def once(s, old, new, label):
    count = s.count(old)
    if count != 1:
        raise ValueError(f'v174 {label}: expected 1 source anchor, found {count}: {old[:100]!r}')
    return s.replace(old, new, 1)


MEMBERS = '''        // v174: client presentation is a pure function of the selected replay
        // timestamp plus accumulated original packet state, not prior seeks.
        private readonly Dictionary<uint, List<(long HideAt, long RevealAt)>> _absenceWindowsV174 = new();
        private readonly HashSet<uint> _absentMobilesV174 = new();
        private long _lastPresentationClockV174 = -1;
        private long _lastWitnessSecondV174 = -1;

        // The replay transport calls this after completing a seek and on each
        // playback tick, even if no packets were recorded on that frame.
        internal static void AdvanceReplayClockV174(long replayMs)
        {
            if (!Enabled || _lifecycleActiveV171 == null) return;
            _lifecycleActiveV171.AdvancePresentationV174(replayMs);
        }

        private void BuildAbsenceWindowsV174()
        {
            _absenceWindowsV174.Clear();
            if (!_defianceRulesV172) return;
            var movements = new List<long>();
            var lastPose = new Dictionary<uint, (long Ms, int LocalCount)>();
            foreach (var record in _records)
            {
                byte op = record.Packet[0];
                if (op == 0x97)
                {
                    movements.Add(record.Time);
                    continue;
                }
                if (op == 0x1D && record.Packet.Length == 5)
                {
                    uint removed = BinaryPrimitives.ReadUInt32BigEndian(record.Packet.AsSpan(1, 4));
                    lastPose.Remove(removed);
                    continue;
                }
                if (!((op == 0x77 && record.Packet.Length >= 5)
                     || (op == 0x78 && record.Packet.Length >= 7))) continue;
                uint serial = BinaryPrimitives.ReadUInt32BigEndian(
                    record.Packet.AsSpan(op == 0x78 ? 3 : 1, 4));
                if ((serial & 0x8000_0000u) != 0) continue;
                if (op == 0x78 && lastPose.TryGetValue(serial, out var previous)
                    && record.Time - previous.Ms >= 20_000
                    && movements.Count - previous.LocalCount >= 16)
                {
                    // Only original 0x97 timestamps are consulted; none is
                    // assumed to represent an acknowledged/accepted step.
                    long witnessedMovement = movements[previous.LocalCount + 15];
                    long hideAt = Math.Max(previous.Ms + 7_000, witnessedMovement);
                    if (hideAt < record.Time)
                    {
                        if (!_absenceWindowsV174.TryGetValue(serial, out var windows))
                        {
                            windows = new List<(long HideAt, long RevealAt)>();
                            _absenceWindowsV174[serial] = windows;
                        }
                        windows.Add((hideAt, record.Time));
                    }
                }
                lastPose[serial] = (record.Time, movements.Count);
            }
            int intervals = 0;
            foreach (var windows in _absenceWindowsV174.Values) intervals += windows.Count;
            Console.WriteLine($"RPV visibility v174: {intervals} conservative Defiance absence windows from original 0x78 reintroductions");
        }

        private void AdvancePresentationV174(long replayMs)
        {
            if (replayMs < 0) throw new InvalidDataException("Negative RPV display clock");
            if (replayMs == _lastPresentationClockV174) return;
            if (_lastPresentationClockV174 > replayMs)
                throw new InvalidDataException("RPV lifecycle clock reversed without snapshot reset");
            _lastPresentationClockV174 = replayMs;
            _replayNowV173 = replayMs;
            // Sample at the requested frame, not just when a packet happens to
            // arrive. Original explicit 0x1D removals have already executed.
            SweepFieldLifetimesV171(replayMs);
            RetireDyingActorsV173(replayMs);
            CullOutOfRangeV171();
            _absentMobilesV174.Clear();
            if (_defianceRulesV172)
            {
                foreach (var pair in _absenceWindowsV174)
                {
                    if (_world.Player == null || pair.Key == _world.Player.Serial) continue;
                    var mobile = _world.Mobiles.Get(pair.Key);
                    if (mobile == null || mobile.IsDestroyed) continue;
                    // A long packet gap alone is not grounds to hide a nearby
                    // idle player. Require at least a moderate observed
                    // separation from the local player as well.
                    int separation = Math.Max(Math.Abs((int)mobile.X - _world.Player.X),
                                              Math.Abs((int)mobile.Y - _world.Player.Y));
                    if (separation < 12) continue;
                    foreach (var window in pair.Value)
                    {
                        if (replayMs >= window.HideAt && replayMs < window.RevealAt)
                        {
                            _absentMobilesV174.Add(pair.Key);
                            break;
                        }
                    }
                }
            }
            // Sparse, exact-target witness audit for the known Bjarne clip.
            // The serial is diagnostic only; it NEVER controls the culling rule.
            long second = replayMs / 1000;
            if (_defianceRulesV172 && _world.MapIndex == 0 && second >= 190 && second <= 205
                && second != _lastWitnessSecondV174 && _world.Player != null
                && _world.Player.X >= 5900 && _world.Player.X <= 6005
                && _world.Player.Y >= 400 && _world.Player.Y <= 510)
            {
                _lastWitnessSecondV174 = second;
                var witness = _world.Mobiles.Get(0x0000_8880u);
                if (witness != null && !witness.IsDestroyed)
                {
                    int distance = Math.Max(Math.Abs((int)witness.X - _world.Player.X),
                                            Math.Abs((int)witness.Y - _world.Player.Y));
                    long lastPose = _lastMobilePoseV173.TryGetValue(witness.Serial, out long ms) ? ms : -1;
                    bool ranged = _rangedMobilesV171.Contains(witness.Serial);
                    bool absence = _absentMobilesV174.Contains(witness.Serial);
                    Console.WriteLine($"RPV visibility v174 at {replayMs}ms: player {_world.Player.X},{_world.Player.Y}; remote 0x8880 {witness.X},{witness.Y}; distance {distance}; last-pose {lastPose}; range-hidden={ranged} absence-hidden={absence}");
                }
            }
        }

'''


def patch_native(s):
    s = once(s,
        '''        internal static bool SuppressMobileV171(uint serial) =>
            Enabled && _lifecycleActiveV171 != null
            && _lifecycleActiveV171._rangedMobilesV171.Contains(serial);''',
        '''        internal static bool SuppressMobileV171(uint serial) =>
            Enabled && _lifecycleActiveV171 != null
            && (_lifecycleActiveV171._rangedMobilesV171.Contains(serial)
                || _lifecycleActiveV171._absentMobilesV174.Contains(serial));''',
        'mobile visibility guard')
    s = once(s, '        private readonly struct Record\n', MEMBERS + '        private readonly struct Record\n',
        'record-time visibility members')
    s = once(s,
        '''            CalibrateFieldEvidenceV171();
            ResetLifecyclesV171();''',
        '''            CalibrateFieldEvidenceV171();
            BuildAbsenceWindowsV174();
            ResetLifecyclesV171();''', 'absence evidence initialization')
    s = once(s,
        '''            _dyingActorsV173.Clear(); _lastMobilePoseV173.Clear();
            _replayNowV173 = 0; _lastMobileSweepV173 = -1;''',
        '''            _dyingActorsV173.Clear(); _lastMobilePoseV173.Clear();
            _absentMobilesV174.Clear(); _lastPresentationClockV174 = -1;
            _lastWitnessSecondV174 = -1;
            _replayNowV173 = 0; _lastMobileSweepV173 = -1;''',
        'clear seek-specific presentation state')
    return s


def patch_clip(s):
    # The v149 transport advances _position independently of packet time.
    # Dispatch only after ALL seek packets have been reconstructed, avoiding
    # intermediate overlays during batched seeks.
    s=once(s,
       '''                _position = _seekTarget;
                _importer.RestoreReplayInventoryGumps();''',
       '''                _position = _seekTarget;
                OfflineNativePacketsV164.AdvanceReplayClockV174(_seekTarget);
                _importer.RestoreReplayInventoryGumps();''',
       'completed seek exact-frame lifecycle')
    s=once(s,
       '''                    _position = target;
                    if (_position >= _end)''',
       '''                    _position = target;
                    OfflineNativePacketsV164.AdvanceReplayClockV174((long)_position);
                    if (_position >= _end)''',
       'ordinary playback exact-frame lifecycle')
    return s


def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client/Game/OfflineReplay'
    paths=[(root/'OfflineNativePacketsV164.cs',patch_native),
           (root/'OfflineClipPlayerV62.cs',patch_clip)]
    results=[(p,fn(p.read_text(encoding='utf-8-sig'))) for p,fn in paths]
    for p,s in results: p.write_text(s,encoding='utf-8',newline='\n')
    return {'seek_exact_frame_lifecycle': True, 'forward_tick_lifecycle':True,
            'absence_evidence': 'defiance_20s_gap_16_directions_next_0x78_distance_ge12',
            'timeline_and_packets_unchanged':True, 'visual_only':True}
