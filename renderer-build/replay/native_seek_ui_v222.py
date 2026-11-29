"""Conservative seek presentation patch; apply after v219 native patches.

Do not change replay timestamps, state packet dispatch or export. A historical
profile-open is a UI event, not a world mutation. Suppress it only in seek.
Freeze presentation during batched reconstruction; input and update continue.
"""
from pathlib import Path


def once(source, old, new):
    if source.count(old) != 1:
        raise ValueError('Expected one cumulative source anchor: ' + old[:100])
    return source.replace(old, new, 1)


PROFILE_ANCHOR = '                case 0x54: // PlaySoundEffect: no persistent world state\n'
DRAW_ANCHOR = '            return (_offlineExportV202 != null ? _offlineExportV202.NeedsDraw : !_suppressedDraw) && base.BeginDraw();'
PREF_ANCHOR = '            if (_offlineExportV202 == null && _offlineClip != null)\n                UIManager.GetGump<WorldViewportGump>()?.OfflinePreferencesV213(UO.World,_offlineClip.EndMs);'


def patch_native(source):
    # v178 already uses the seek sentinel and increments the original packet cursor.
    if 'case 0xB8: // CharacterProfile:' in source:
        raise ValueError('Profile seek guard already applied')
    if 'ReplayTextCutoffMs >= 0 && IsSeekPresentationOnlyV178(record.Packet)' not in source:
        raise ValueError('Missing cumulative seek-only presentation guard')
    return once(source, PROFILE_ANCHOR,
                '                case 0xB8: // CharacterProfile: opens a transient ProfileGump only\n' + PROFILE_ANCHOR)


def patch_controller(source):
    source = once(source, DRAW_ANCHOR, '''            // v222: do not present intermediate health, minimap or gump state.
            // Update/input continue; only the interactive draw is gated.
            // The export worker retains its exact original draw scheduling.
            if (_offlineExportV202 == null && _offlineClip != null && _offlineClip.IsSeeking)
                return false;
''' + DRAW_ANCHOR)
    return once(source, PREF_ANCHOR, PREF_ANCHOR.replace('_offlineClip != null)', '_offlineClip != null && !_offlineClip.IsSeeking)'))


def apply(fork):
    root = Path(fork) / 'src/ClassicUO.Client'
    targets = [(root / 'Game/OfflineReplay/OfflineNativePacketsV164.cs', patch_native),
               (root / 'GameController.cs', patch_controller)]
    revised = [(p, fn(p.read_text(encoding='utf-8-sig'))) for p, fn in targets]
    for p, source in revised:
        p.write_text(source, encoding='utf-8', newline='\n')
    return {'interactive_draw_gated_during_seek': True,
            'historical_profile_open_suppressed_during_seek': True,
            'layout_autosave_deferred_during_seek': True,
            'world_packet_dispatch_or_export_changed': False,
            'native_compiled': False}
