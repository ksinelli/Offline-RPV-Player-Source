"""v178: drop seek-only sound and floating-damage presentation; preserve replay state.

ClassicUO's native 0x54 handler plays positional sounds immediately, and
0x0B plus 0xBF/0x0022 create overhead damage labels. These packets are
strictly presentation-only in pinned PacketHandlers.cs. The seek transport
already sets ReplayTextCutoffMs >= 0 for the entire packet reconstruction;
reuse that marker to avoid dispatching these events while seeking. The raw
RPN1 tape and packet cursor remain intact; forward playback is unchanged.

Also stop any sound caused incidentally by other replayed packets at the seek
endpoint, before v149 clears the seek flag and v176 allows drawing again.
"""
from pathlib import Path


def once(source, old, new, label):
    n=source.count(old)
    if n != 1:
        raise ValueError(f'v178 {label}: expected exactly one cumulative source anchor, found {n}: {old[:110]!r}')
    return source.replace(old,new,1)

NATIVE_BEFORE = '''        public void Apply(JsonElement delta)
        {'''
NATIVE_AFTER = '''        // These packet types only create transient audiovisual presentation
        // in the pinned classic client's native PacketHandlers. During an
        // RPV seek, damage/health state is reconstructed by status/vital packets
        // instead. Never skip the rest of 0xBF (it contains state updates).
        private static bool IsSeekPresentationOnlyV178(byte[] packet)
        {
            if (packet == null || packet.Length == 0) return false;
            switch (packet[0])
            {
                case 0x54: // PlaySoundEffect: no persistent world state
                case 0x0B: // Damage: WorldTextManager.AddDamage only
                    return true;
                case 0xBF: // GeneralInfo subtype 0x0022: damage number
                    return packet.Length >= 6 && packet[3] == 0 && packet[4] == 0x22;
                default:
                    return false;
            }
        }

        public void Apply(JsonElement delta)
        {'''

SKIP_BEFORE = '''            // A seek reconstructs the world from packet zero; do not paint all
            // historical overhead messages into a single real-time frame.'''
SKIP_AFTER = '''            // v178: do not trigger historical audio or overhead damage during
            // bounded seek reconstruction. The same original packets still
            // advance the cursor; all gameplay state packets are dispatched.
            if (ReplayTextCutoffMs >= 0 && IsSeekPresentationOnlyV178(record.Packet))
            {
                _seekPresentationSkippedV178++;
                _next++;
                return;
            }
            // A seek reconstructs the world from packet zero; do not paint all
            // historical overhead messages into a single real-time frame.'''

CLIP_BEFORE = '''                _importer.ClearRecordedEffects();
                _importer.RestoreReplayInventoryGumps();'''
CLIP_AFTER = '''                _importer.ClearRecordedEffects();
                // v178: stop any native sound started indirectly by non-0x54
                // state packets during the seek. No audio from skipped time
                // should continue after the first completed scene is shown.
                _importer.StopRecordedSounds();
                _importer.RestoreReplayInventoryGumps();'''


def patch_native(s):
    if 'IsSeekPresentationOnlyV178' in s:
        raise ValueError('v178 seek presentation guard has already been applied')
    s=once(s,'        private int _seekSpeechSkipped;',
           '        private int _seekSpeechSkipped;\n        private int _seekPresentationSkippedV178;',
           'seek presentation counter declaration')
    s=once(s,'            _seekSpeechSkipped = 0;',
           '            _seekSpeechSkipped = 0;\n            _seekPresentationSkippedV178 = 0;',
           'seek presentation counter reset')
    s=once(s,NATIVE_BEFORE,NATIVE_AFTER,'native seek-only packet classifier')
    s=once(s,SKIP_BEFORE,SKIP_AFTER,'skip ephemeral native audio/damage packets')
    return s


def patch_clip(s):
    return once(s,CLIP_BEFORE,CLIP_AFTER,'stop seek-generated sounds after effects cleanup')


def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client/Game/OfflineReplay'
    targets=[(root/'OfflineNativePacketsV164.cs',patch_native),
             (root/'OfflineClipPlayerV62.cs',patch_clip)]
    changed=[(p,fn(p.read_text(encoding='utf-8-sig'))) for p,fn in targets]
    for p,text in changed:p.write_text(text,encoding='utf-8',newline='\n')
    return {'skip_0x54_audio_0x0B_damage_0xBF_damage22_during_seek':True,
            'stop_native_audio_at_seek_end':True,
            'normal_playback_audio_and_damage_unchanged':True,
            'recorded_health_world_items_positions_unchanged':True,
            'preserve_v177_graphical_effect_cleanup':True}
