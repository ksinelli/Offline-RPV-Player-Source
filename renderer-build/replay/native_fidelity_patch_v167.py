"""v167 native-only protocol and presentation compatibility.

Applied after the v65/v146/v148/v149 + v166 patch chain to an ISOLATED
ClassicUO source copy. Never changes original recorded packets or game assets.
Guard anchors and fail closed if upstream differs.
"""
from pathlib import Path


def once(s, old, new, label):
    n = s.count(old)
    if n != 1:
        raise ValueError(f'v167 {label}: expected one exact source anchor, found {n}: {old[:100]!r}')
    return s.replace(old, new, 1)


def patch_packets(s):
    # The actual Bjarne 0x78s contain an OLD format with a hue word only if
    # the equipment graphic high bit is set. Using the 7.0.33.1+ unconditional
    # hue branch destroys the equipment stream alignment and strips layers.
    old = '''                if (Client.Game.UO.Version >= Utility.ClientVersion.CV_70331)
                {
                    item_hue = p.ReadUInt16BE();
                }
                else if ((itemGraphic & 0x8000) != 0)'''
    new = '''                if (!ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled && Client.Game.UO.Version >= Utility.ClientVersion.CV_70331)
                {
                    item_hue = p.ReadUInt16BE();
                }
                else if ((itemGraphic & 0x8000) != 0)'''
    s = once(s, old, new, 'legacy 0x78 equipment condition')
    # Use recorded poison flag semantics in the old packet protocol regardless
    # of the asset client's newer version number.
    for flag in ('true', 'false'):
        old = f'''                        if (Client.Game.UO.Version >= Utility.ClientVersion.CV_7000)
                        {{
                            mobile.SetSAPoison({flag});'''
        new = f'''                        if (!ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled && Client.Game.UO.Version >= Utility.ClientVersion.CV_7000)
                        {{
                            mobile.SetSAPoison({flag});'''
        s = once(s, old, new, 'old poison flag ' + flag)
    return s


def patch_mobile(s):
    # The cumulative v146 patch chain already includes v116, which prepends
    # an OfflineLegacyStatusV116.Active condition to Mobile.IsPoisoned. The
    # original v167 attempted to replace the PRE-v116 property and therefore
    # always failed when applied after v146. Preserve the existing v116
    # conditional and extend its poison flag override to native offline
    # packets, without adding a redundant new nested poison ternary.
    old = ("ClassicUO.Game.OfflineReplay.OfflineLegacyStatusV116.Active "
           "? (Flags & Flags.Poisoned) != 0 :")
    new = ("ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled "
           "? (Flags & Flags.Poisoned) != 0 :")
    s = once(s, old, new, 'v116 poison compatibility (already-patched Mobile.IsPoisoned)')
    old = '''                    if (!mounted && Serial != World.Player && Steps.Count > 1 && delay > 0)'''
    new = '''                    if (!ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled && !mounted && Serial != World.Player && Steps.Count > 1 && delay > 0)'''
    return once(s, old, new, 'modern remote packet-burst smoothing heuristic')


def patch_clip(s):
    old = '''                _seekTarget = target;
                _resumeAfterSeek = resume;'''
    new = '''                _seekTarget = target;
                // Suppress old overhead speech while rebuilding a seek from
                // packet zero. Replay only the last 6.5 seconds of speech.
                // Text packets remain unmodified in the original recording.
                OfflineNativePacketsV164.ReplayTextCutoffMs = Math.Max(_start, target - 6500);
                _resumeAfterSeek = resume;'''
    s = once(s, old, new, 'seek text window')
    old = '''                _importer.RestoreReplayInventoryGumps();
                _seeking = false;
                _playing = _resumeAfterSeek && _position < _end;'''
    new = '''                _importer.RestoreReplayInventoryGumps();
                OfflineNativePacketsV164.ReplayTextCutoffMs = -1;
                _seeking = false;
                _playing = _resumeAfterSeek && _position < _end;'''
    s = once(s, old, new, 'seek text end')
    old = '''                _seeking = false; _playing = false; _failed = true; _lastTitle = -1;
                Console.WriteLine($"RPV seek failed at {_next}: {ex}");'''
    new = '''                OfflineNativePacketsV164.ReplayTextCutoffMs = -1;
                _seeking = false; _playing = false; _failed = true; _lastTitle = -1;
                Console.WriteLine($"RPV seek failed at {_next}: {ex}");'''
    s = once(s, old, new, 'seek failure cleanup')
    old = '''            catch (Exception ex) { _failed = true; _seeking = false; _lastTitle = -1; Console.WriteLine($"RPV seek failed: {ex}"); }'''
    new = '''            catch (Exception ex) { OfflineNativePacketsV164.ReplayTextCutoffMs = -1; _failed = true; _seeking = false; _lastTitle = -1; Console.WriteLine($"RPV seek failed: {ex}"); }'''
    return once(s, old, new, 'seek setup failure cleanup')


def patch_importer(s):
    if '_world.Player.TextContainer?.Clear();' in s:
        raise ValueError('v167 clear prior replay text already applied')
    old='''            _world.Player.ClearSteps();'''
    new='''            _world.Player.ClearSteps();
            // Overhead text uses the live client's wall clock; discard the
            // previous timeline's local-player text before rebuilding a seek.
            _world.Player.TextContainer?.Clear();'''
    return once(s, old, new, 'clear prior replay text')


def apply(fork):
    root = Path(fork) / 'src/ClassicUO.Client'
    pairs = [
        (root / 'Network/PacketHandlers.cs', patch_packets),
        (root / 'Game/GameObjects/Mobile.cs', patch_mobile),
        (root / 'Game/OfflineReplay/OfflineClipPlayerV62.cs', patch_clip),
        (root / 'Game/OfflineReplay/OfflineBootstrapWorldImporter.cs', patch_importer),
    ]
    # Atomic in the sense that no target file changes until ALL anchors verify.
    changes = [(path, transform(path.read_text(encoding='utf-8-sig'))) for path, transform in pairs]
    for path, updated in changes:
        path.write_text(updated, encoding='utf-8', newline='\n')
    return {'legacy_0x78_equipment':True, 'historical_poison_flags':True,
            'suppress_remote_packet_burst_smoothing':True, 'seek_text_window_ms':6500,
            'recorded_packets_modified':False}
