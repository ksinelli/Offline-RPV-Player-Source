"""v179: suppress skipped-interval speech, system text and journal injection.

v167 intentionally replayed the final 6.5 seconds of message packets when
reconstructing a seek. Those events are not world-state mutations, and the
messages pile up because World/GameScene updates are paused in v176.

During an RPV seek, skip all four native speech/text packet types and guard the
underlying ClassicUO MessageManager.HandleMessage as a second line of defense
against packets that synthesize system messages indirectly. The manager guard
also prevents journal event subscribers from receiving skipped text. The
existing journal entries already seen in normal playback are not erased.

The v167 ReplayTextCutoffMs sentinel also controls seek-only presentation in
v170/v178. Keep it nonnegative throughout seek and restore it to -1 using the
existing success/error/finalization paths; normal playback is unaffected.
"""
from pathlib import Path


def once(s, old, new, what):
    n=s.count(old)
    if n!=1:
        raise ValueError(f'v179 {what}: expected exactly one cumulative source anchor, found {n}: {old[:125]!r}')
    return s.replace(old,new,1)


ORIGINAL_SPEECH = '''            // A seek reconstructs the world from packet zero; do not paint all
            // historical overhead messages into a single real-time frame.
            // Only presentation-only speech is suppressed, never world mutations.
            if (ReplayTextCutoffMs >= 0 && time < ReplayTextCutoffMs &&
                (record.Packet[0] == 0x1C || record.Packet[0] == 0xAE ||
                 record.Packet[0] == 0xC1 || record.Packet[0] == 0xCC))'''
UPDATED_SPEECH = '''            // v179: seek rebuilds from packet zero across multiple host frames;
            // none of the historical speech/system messages belongs to the
            // destination scene. All four text packets are presentation only.
            // Preserve every packet and its cursor, but do not dispatch text.
            if (IsSeekTextSuppressedV179 &&
                (record.Packet[0] == 0x1C || record.Packet[0] == 0xAE ||
                 record.Packet[0] == 0xC1 || record.Packet[0] == 0xCC))'''


def patch_native(s):
    s=once(s,'''        private int _seekSpeechSkipped;''', '''        private int _seekSpeechSkipped;
        // Every message is suppressed for the duration of a seek; the v167
        // cutoff is retained as the existing shared seek-active sentinel.
        internal static bool IsSeekTextSuppressedV179 =>
            Enabled && ReplayTextCutoffMs >= 0;''', 'seek speech state sentinel')
    s=once(s,ORIGINAL_SPEECH,UPDATED_SPEECH,'full-window native text guard')
    return s


def patch_message_manager(s):
    return once(s,
        '''            if (string.IsNullOrEmpty(text))
            {
                return;
            }''',
        '''            // v179: seek reconstruction must rebuild state, not enqueue
            // historical journal/system/overhead messages. MessageReceived is
            // deliberately not raised for discarded seek-only presentation.
            if (ClassicUO.Game.OfflineReplay.OfflineNativePacketsV164.IsSeekTextSuppressedV179)
                return;
            if (string.IsNullOrEmpty(text))
            {
                return;
            }''',
        'native MessageManager.HandleMessage entry')


def patch_clip(s):
    return once(s,
        '''                // Suppress old overhead speech while rebuilding a seek from
                // packet zero. Replay only the last 6.5 seconds of speech.
                // Text packets remain unmodified in the original recording.
                OfflineNativePacketsV164.ReplayTextCutoffMs = Math.Max(_start, target - 6500);''',
        '''                // v179: the seek marker remains active until the exact
                // target is reconstructed and all transient effects are cleared.
                // There is no trailing 6.5-second message burst after a seek.
                OfflineNativePacketsV164.ReplayTextCutoffMs = target;''',
        'seek text marker - no historical trailing window')


def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client'
    targets=[(root/'Game/OfflineReplay/OfflineNativePacketsV164.cs',patch_native),
             (root/'Game/Managers/MessageManager.cs',patch_message_manager),
             (root/'Game/OfflineReplay/OfflineClipPlayerV62.cs',patch_clip)]
    revised=[(p,fn(p.read_text(encoding='utf-8-sig'))) for p,fn in targets]
    for p,s in revised:p.write_text(s,encoding='utf-8',newline='\n')
    return {'seek_suppresses_all_native_speech_and_system_text':True,
            'seek_suppresses_indirect_MessageManager_text_and_journal_events':True,
            'existing_journal_entries_not_cleared':True,
            'normal_playback_text_unchanged':True,
            'other_seek_presentation_and_world_state_unchanged':True}
