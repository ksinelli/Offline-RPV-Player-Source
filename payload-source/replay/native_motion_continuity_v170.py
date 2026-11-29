"""v170: bounded, recorded-evidence-only local running-pose continuity.

Bjarne's local v169 movement commits immediately at each observed event and clears
ClassicUO's live movement queue. PlayerMobile.IsWalking uses a short live walk
window, so at the boundary between two recorded running commands the native
animation may briefly select an idle group. This extension preserves running
animation *selection* only when the NEXT original 0x97 packet has the same
heading, is timestamped within 320ms, and the current command actually moved
Bjarne. No pixel offsets, positions, ACKs, packets or animation frames added.

This is a bounded hypothesis, not recovered client-side input. Snap-to-tile
motion remains and ultimately requires a separate verified native queue bridge.
"""
from pathlib import Path

LIMIT_MS = 320


def once(text, old, new, label):
    c=text.count(old)
    if c!=1:
        raise ValueError(f'v170 {label}: expected 1 anchor, found {c}: {old[:95]!r}')
    return text.replace(old,new,1)

STATIC_OLD = '        internal static long ReplayTextCutoffMs = -1; // -1 outside seek reconstruction'
STATIC_NEW = '''        internal static long ReplayTextCutoffMs = -1; // -1 outside seek reconstruction
        // Running pose bridge only: never modifies mobile positions or native frames.
        // The end timestamp is grounded in the *next* original same-heading 0x97.
        internal static long LocalRunContinuityUntilTickV170 = 0;'''

RESET_OLD = '''            _seekSpeechSkipped = 0;
            Console.WriteLine("RPV NATIVE v164: rewind; replay state rebuilt from original snapshot");'''
RESET_NEW = '''            _seekSpeechSkipped = 0;
            LocalRunContinuityUntilTickV170 = 0;
            _runContinuityWindowsV170 = 0;
            Console.WriteLine("RPV NATIVE v164: rewind; replay state rebuilt from original snapshot");'''

LOCAL_OLD = '''                    _importer.ReplayRecordedLocalDirectionV166(delta);
                    _offlineLocalDirections++;'''
LOCAL_NEW = '''                    int beforeX = _world.Player.X, beforeY = _world.Player.Y;
                    _importer.ReplayRecordedLocalDirectionV166(delta);
                    _offlineLocalDirections++;
                    // 0x97 is direction-only, so do NOT assume that a second
                    // heading is an accepted movement command. This candidate
                    // is limited to a witnessed XY change and an upcoming
                    // original packet with the SAME heading and short gap.
                    long continuation = 0;
                    if (ReplayTextCutoffMs < 0 && !(_world.Player.AnimationFromServer)
                        && _world.Player.IsRunning
                        && (beforeX != _world.Player.X || beforeY != _world.Player.Y))
                    {
                        continuation = NextSameHeadingGapV170(index, record);
                    }
                    LocalRunContinuityUntilTickV170 = continuation > 0
                        ? ClassicUO.Time.Ticks + continuation : 0;
                    if (continuation > 0) _runContinuityWindowsV170++;'''

METHOD = '''        // Read-only lookahead; never schedules a future movement or changes
        // the RPN1 tape. A direction change or long gap ends continuity.
        private int _runContinuityWindowsV170;
        private long NextSameHeadingGapV170(int index, Record present)
        {
            if (present.Packet.Length < 2) return 0;
            int heading = present.Packet[1] & 7;
            for (int i = index + 1; i < _records.Length; i++)
            {
                long gap = _records[i].Time - present.Time;
                if (gap > 320) break;
                if (_records[i].Packet[0] != 0x97) continue;
                if (gap > 0 && _records[i].Packet.Length >= 2
                    && (_records[i].Packet[1] & 7) == heading)
                    return gap;
                break;
            }
            return 0;
        }

'''

SUMMARY_OLD = '''Console.WriteLine($"RPV NATIVE v167 at {time} ms: {_handled} native handlers, {_offlineLocalDirections} offline local direction commands, {_ignored} unhandled; index {index}; player XYZ {_world.Player.X},{_world.Player.Y},{_world.Player.Z}");'''
SUMMARY_NEW = '''Console.WriteLine($"RPV NATIVE v170 at {time} ms: {_handled} native handlers, {_offlineLocalDirections} offline local direction commands, {_ignored} unhandled; { _runContinuityWindowsV170 } evidenced local pose-continuity windows; index {index}; player XYZ {_world.Player.X},{_world.Player.Y},{_world.Player.Z}");'''

PLAYER_OLD = '''        protected override bool IsWalking => LastStepTime > Time.Ticks - Constants.PLAYER_WALKING_DELAY;'''
PLAYER_NEW = '''        // Offline RPV v170: if the recorded timeline contains an immediately
        // following same-heading command, keep selecting native running frames
        // through that witnessed interval; do not extend it through stops,
        // turns, seek reconstruction or unrelated player modes.
        protected override bool IsWalking =>
            LastStepTime > Time.Ticks - Constants.PLAYER_WALKING_DELAY
            || (ClassicUO.Game.OfflineReplay.OfflineNativePacketsV164.Enabled
                && IsRunning && !AnimationFromServer
                && Time.Ticks < ClassicUO.Game.OfflineReplay.OfflineNativePacketsV164.LocalRunContinuityUntilTickV170);'''

# The cumulative v149 patch inserted the incremental seek pump between
# PollControls() and if (_playing). Match that actual post-v149 clip layout,
# rather than the original v62 base layout used by v170's broken mock test.
CLIP_OLD = '''            PollControls();
            if (_seeking)
            {
                PumpSeek();'''
CLIP_NEW = '''            PollControls();
            // Pause cannot leave the player visually running indefinitely.
            // This runs before the v149 seek pump; ResetSnapshot also clears
            // the bridge, so no pre-seek pose is carried to the new cursor.
            if (!_playing)
                OfflineNativePacketsV164.LocalRunContinuityUntilTickV170 = 0;
            if (_seeking)
            {
                PumpSeek();'''


def patch_native(s):
    s=once(s, STATIC_OLD, STATIC_NEW, 'shared pose state')
    s=once(s, RESET_OLD, RESET_NEW, 'seek/rewind reset')
    s=once(s, LOCAL_OLD, LOCAL_NEW, 'local movement observation')
    s=once(s, '        public void Reset()\n', METHOD+'        public void Reset()\n', 'bounded lookahead helper')
    s=once(s, SUMMARY_OLD, SUMMARY_NEW, 'diagnostic summary')
    return s


def patch_player(s):
    return once(s, PLAYER_OLD, PLAYER_NEW, 'player walking frame selection')


def patch_clip(s):
    return once(s, CLIP_OLD, CLIP_NEW, 'pause continuity cleanup')


def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client'
    paths=[
      (root/'Game/OfflineReplay/OfflineNativePacketsV164.cs',patch_native),
      (root/'Game/GameObjects/PlayerMobile.cs',patch_player),
      (root/'Game/OfflineReplay/OfflineClipPlayerV62.cs',patch_clip),
    ]
    outputs=[(p,fn(p.read_text(encoding='utf-8-sig'))) for p,fn in paths]
    for p,new in outputs:p.write_text(new,encoding='utf-8',newline='\n')
    return {'native_local_run_pose_bridge':True, 'recorded_next_same_heading_max_gap_ms':LIMIT_MS,
            'positions_or_packets_modified':False, 'pixel_interpolation_enabled':False,
            'seek_and_pause_guard':True, 'lifecycle_or_expiry_modified':False}
