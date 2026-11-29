"""Replay-only correction for local locomotion selected by a v168 synthetic walking flag.

Causal findings:
* Razor 0x97 packets here are direction-only, so the absence of bit 0x80 is
  NOT evidence of walking.
* The pinned Mobile.NoIterateAnimIndex blocks native animation frames whenever
  LastStepTime is recent but the live step queue is empty. The offline adapter
  deliberately clears Steps at packet endpoints. We must not freeze the frames.
* Classify only witnessed local tile displacements, using their original RPV
  timestamps and the current mounted state; leave unobserved periods unresolved.
No packet, coordinate, lifetime, phase clock, or equipment is fabricated.
"""
from pathlib import Path


def once(text, old, new, context):
    n=text.count(old)
    if n!=1:raise ValueError(f'v169 {context}: expected one source anchor, found {n}: {old[:160]!r}')
    return text.replace(old,new,1)

# v168 patch ended with this incorrect statement (0x97 has no running flag).
BAD_MODE='''                // 0x97 on this recording has no run bit; do not guess a run.
                _world.Player.IsRunning = (direction & 0x80) != 0;'''
MODE='''                // Razor's 0x97 only stores the requested heading. It deliberately
                // does not encode whether the player was running. Use the recorded
                // temporal cadence of *actual tile changes*, not missing bit 0x80.
                // This is an evidence-based candidate mode, not an asserted fact.
                bool runningV169 = ClassifyLocalLocomotionV169(t);
                _world.Player.IsRunning = runningV169;'''

FIELDS='''        // Recorded-time run/walk estimate. Snapshots seed the first step's mode;
        // later transitions are inferred only from observed displacement cadence.
        // Position and animation frames remain owned by the existing client.
        private long _lastLocalTileMovementMsV169 = -1;
        private bool _localRunCandidateV169;
        private bool ClassifyLocalLocomotionV169(long recordingMs)
        {
            if (_lastLocalTileMovementMsV169 >= 0)
            {
                long gap = recordingMs - _lastLocalTileMovementMsV169;
                if (gap < 0)
                    throw new InvalidDataException("Backward recorded movement timestamp");
                // ClassicUO's original running vs walking cadence is
                // ~200/400 ms on foot and ~100/200 ms when mounted.
                // A turn-only 0x97 does NOT call this method.
                bool mounted = _world.Player.IsMounted;
                if (mounted)
                {
                    if (gap >= 60 && gap <= 155) _localRunCandidateV169 = true;
                    else if (gap >= 175 && gap <= 300) _localRunCandidateV169 = false;
                }
                else
                {
                    if (gap >= 75 && gap <= 320) _localRunCandidateV169 = true;
                    else if (gap >= 345 && gap <= 550) _localRunCandidateV169 = false;
                }
                // Ambiguous bursts, long gaps and coincident events retain the
                // last available mode rather than inventing a toggle.
            }
            _lastLocalTileMovementMsV169 = recordingMs;
            return _localRunCandidateV169;
        }

'''

# In v61-derived importer this code is the canonical source snapshot loop.
SNAPSHOT='''            foreach (JsonElement mobile in mobiles.EnumerateArray()) UpsertMobile(mobile);'''
SNAPSHOT_NEW='''            _lastLocalTileMovementMsV169 = -1;
            foreach (JsonElement mobile in mobiles.EnumerateArray())
            {
                UpsertMobile(mobile);
                if (mobile.GetProperty("serial").GetUInt32() == playerSerial)
                {
                    // The Razor SaveState retained direction's high running bit.
                    // Unlike later 0x97 events, this bit is recorded evidence.
                    _localRunCandidateV169 = (mobile.GetProperty("direction").GetInt32() & 0x80) != 0;
                    _world.Player.IsRunning = _localRunCandidateV169;
                }
            }'''

ANIM_SKIP='''            return !ExecuteAnimation
                || (LastStepTime > Time.Ticks - Constants.WALKING_DELAY && Steps.Count == 0);'''
ANIM_FIX='''            // The offline player has no live movement-ACK step queue: it
            // commits packet-derived tile endpoints directly. Do not freeze the
            // *native* animation frame index merely because Steps is empty.
            bool replayLocal =
                ClassicUO.Game.OfflineReplay.OfflineNativePacketsV164.Enabled
                && World.Player != null && Serial == World.Player.Serial;
            return !ExecuteAnimation
                || (LastStepTime > Time.Ticks - Constants.WALKING_DELAY
                    && Steps.Count == 0 && !replayLocal);'''


def patch_importer(source):
    if 'ClassifyLocalLocomotionV169' in source:raise ValueError('v169 already applied to importer')
    source=once(source,BAD_MODE,MODE,'forced walking mode')
    source=once(source,'        private bool _loaded;', '        private bool _loaded;\n'+FIELDS,'candidate state')
    source=once(source,SNAPSHOT,SNAPSHOT_NEW,'snapshot running bit')
    return source


def patch_mobile(source):
    if 'replayLocal =' in source:raise ValueError('v169 already applied to mobile')
    return once(source,ANIM_SKIP,ANIM_FIX,'native frame advancement')


def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client'
    targets=[(root/'Game/OfflineReplay/OfflineBootstrapWorldImporter.cs',patch_importer),
             (root/'Game/GameObjects/Mobile.cs',patch_mobile)]
    output=[(p,fn(p.read_text(encoding='utf-8-sig'))) for p,fn in targets]
    for p,source in output:p.write_text(source,encoding='utf-8',newline='\n')
    return {'native_animation_frames_unfrozen':True,
            'local_running_from_snapshot_and_recorded_cadence':True,
            'movement_coordinates_changed':False,
            'source_packet_timestamps_changed':False,
            'expiry_invented':False}
