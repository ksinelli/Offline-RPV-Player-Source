"""Follow-up to confirmed v216 minimap and warning corrections."""
from pathlib import Path
from native_presentation_v216 import once

def inventory(s):
    # Manual click: ordinary base artwork name, not a guessed property list.
    a=s.index('            string text;\n',s.index('        public static bool TryDescribe('))
    b=s.index('            Console.WriteLine($"RPV item inspection',a)
    s=s[:a]+'''            string text = item.ItemData.Name;
            if (string.IsNullOrWhiteSpace(text)) text = $"Item 0x{item.Graphic:X4}";
'''+s[b:]
    s=once(s,'            else GameActions.Print(world, text);\n            return true;',
        '''            else if (!item.OnGround)
                PresentNativeContainedLabel(world, item, text);
            else world.MessageManager.HandleMessage(item, text, "", 0x03B2,
                MessageType.Label, 3, TextType.OBJECT, true);
            return true;''')
    s=once(s,'var label = new Label(text, true, 0x0035, 250, font: 1, style: FontStyle.BlackBorder);',
        'var label = new Label(text, true, 0x03B2, 250, font: 3, style: FontStyle.BlackBorder);')
    s=once(s,'if (child.LocalSerial == serial && (child is ItemGump || child is PaperDollInteractable))',
        'if (child.LocalSerial == serial && child.Width > 0 && child.Height > 0)')
    # Keep labels in the standard grey style; no second, stale native label.
    return s

def mobile(s):
    s=once(s,'        internal bool OfflineRecordedAnimationV140;',
        '        internal bool OfflineRecordedAnimationV140;\n        internal long OfflineAnimationGenerationV217;')
    s=once(s,'            OfflineRecordedAnimationV140 = false;\n            _animationGroup = id;',
        '            OfflineRecordedAnimationV140 = false;\n            OfflineAnimationGenerationV217++;\n            _animationGroup = id;')
    # AnimIndex wraps to actual asset frame length. Never demand an unreachable
    # recorded frame count when the installed artwork has fewer frames.
    s=once(s,'                            fc = AnimationFrameCount;',
        '''                            fc = OfflineRecordedAnimationV140
                                ? Math.Min((int)AnimationFrameCount, frames.Length)
                                : AnimationFrameCount;''')
    return s

MEMBERS = r'''        private readonly Dictionary<uint, (Mobile Mobile, long Generation, long End)> _finiteAnimationsV217 = new();

        // Only explicitly finite forward legacy server animations with an
        // available frame count. Packet count and native cadence set the
        // lifetime, not an arbitrary timeout. Do not expire a newer action.
        private void ObserveFiniteAnimationV217(Record record)
        {
            byte[] b = record.Packet;
            if (b.Length != 14 || b[0] != 0x6E) return;
            uint serial = BinaryPrimitives.ReadUInt32BigEndian(b.AsSpan(1, 4));
            _finiteAnimationsV217.Remove(serial);
            var mobile = _world.Mobiles.Get(serial);
            if (mobile == null || mobile.IsDestroyed || !mobile.AnimationFromServer ||
                !mobile.OfflineRecordedAnimationV140) return;
            ushort frames = BinaryPrimitives.ReadUInt16BigEndian(b.AsSpan(7, 2));
            ushort repeats = BinaryPrimitives.ReadUInt16BigEndian(b.AsSpan(9, 2));
            long duration = OfflineAnimationBudgetV217.Duration(frames, repeats, b[11], b[12], b[13],
                Constants.CHARACTER_ANIMATION_DELAY);
            if (duration <= 0) return;
            _finiteAnimationsV217[serial] = (mobile, mobile.OfflineAnimationGenerationV217, record.Time + duration);
            Console.WriteLine($"RPV ANIM217 START serial={serial:X8} t={record.Time} duration={duration} frames={frames} repeats={repeats}");
        }

        private void ExpireFiniteAnimationsV217(long replayMs)
        {
            if (_finiteAnimationsV217.Count == 0) return;
            foreach (var pair in _finiteAnimationsV217.ToArray())
            {
                var v = pair.Value;
                var current = _world.Mobiles.Get(pair.Key);
                if (!ReferenceEquals(current, v.Mobile) || current.IsDestroyed ||
                    current.OfflineAnimationGenerationV217 != v.Generation ||
                    !current.AnimationFromServer || !current.OfflineRecordedAnimationV140)
                { _finiteAnimationsV217.Remove(pair.Key); continue; }
                if (replayMs < v.End) continue;
                current.SetAnimation(0xFF);
                _finiteAnimationsV217.Remove(pair.Key);
                Console.WriteLine($"RPV ANIM217 END serial={pair.Key:X8} t={replayMs} deadline={v.End}");
            }
        }

'''

def native(s):
    s=once(s,'        private readonly struct Record\n', MEMBERS+'        private readonly struct Record\n')
    s=once(s,'        public void Reset()\n        {','        public void Reset()\n        {\n            _finiteAnimationsV217.Clear();')
    # The packet observer runs after native dispatch. Advance on packet-free
    # ticks as well as the exact seek endpoint, using the existing replay clock.
    s=once(s,'            ObservePacketLifecycleV171(record);',
        '            ObserveFiniteAnimationV217(record);\n            ObservePacketLifecycleV171(record);')
    s=once(s,'            _lastPresentationClockV174 = replayMs;',
        '            _lastPresentationClockV174 = replayMs;\n            ExpireFiniteAnimationsV217(replayMs);')
    return s

def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client'
    dest=root/'Game/OfflineReplay'
    pairs=[(dest/'OfflineInventoryV119.cs',inventory),
           (root/'Game/GameObjects/Mobile.cs',mobile),
           (dest/'OfflineNativePacketsV164.cs',native)]
    updates=[(p,fn(p.read_text('utf-8-sig'))) for p,fn in pairs]
    for p,s in updates:p.write_text(s,encoding='utf-8',newline='\n')
    (dest/'OfflineAnimationBudgetV217.cs').write_bytes((Path(__file__).resolve().parent/'OfflineAnimationBudgetV217.cs').read_bytes())
    return {'base_item_name_only':True,'grey_label':True,'finite_forward_legacy_animation_deadline':True,'native_asset_frame_limit':True,'newer_animation_generation_guard':True}
