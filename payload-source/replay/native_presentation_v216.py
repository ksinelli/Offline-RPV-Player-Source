"""Narrow Defiance replay presentation fixes; no packet, coordinate, or timing changes."""
from pathlib import Path

def once(s,a,b):
    if s.count(a)!=1:raise ValueError(f'v216 expected one source anchor ({s.count(a)}): {a[:100]}')
    return s.replace(a,b,1)

def minimap(s):
    # Keep terrain and the self dot, omit modern mobile radar in historical replay.
    return once(s,'                        foreach (Mobile mob in World.Mobiles.Values)',
        '                        if (!ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled)\n                        foreach (Mobile mob in World.Mobiles.Values)')

def inventory(s):
    s=once(s,'            if (notify && !observed) GameActions.Print(world, "[Replay] Contents not yet observed in the recording.");',
        '''            // Native packet playback can populate the actual container without
            // advancing the older normalized inventory observation metadata.
            bool hasNativeItems = false;
            for (var child = item.Items; child != null; child = child.Next)
                if (child is Item contained && !contained.IsDestroyed && contained.Container == serial)
                { hasNativeItems = true; break; }
            if (notify && !observed && !hasNativeItems)
                GameActions.Print(world, "[Replay] Contents not yet observed in the recording.");''')
    anchor='        public static bool TryDescribe(World world, uint serial, Gump owner = null)'
    s=once(s,anchor,'''        // A recorded item label is evidence, not a reply to the viewer's
        // mouse click. Never position it with a stale delayed-click coordinate.
        private static Control FindItemControl(Control owner, uint serial)
        {
            foreach (var child in owner.Children)
            {
                if (child.IsDisposed || !child.IsVisible) continue;
                if (child.LocalSerial == serial && (child is ItemGump || child is PaperDollInteractable))
                    return child;
                var nested = FindItemControl(child, serial);
                if (nested != null) return nested;
            }
            return null;
        }

        internal static bool PresentNativeContainedLabel(World world, Item item, string text)
        {
            if (!OfflineReplayMode.Enabled || item == null || item.IsDestroyed ||
                item.OnGround || string.IsNullOrWhiteSpace(text)) return false;
            if (Active) Labels[item.Serial] = (item, item.Graphic, text);
            Gump owner = UIManager.GetGump<ContainerGump>(item.Container);
            if (owner == null) owner = UIManager.GetGump<PaperDollGump>(item.Container);
            if (owner != null && !owner.IsDisposed && owner.IsVisible &&
                !(owner is ContainerGump cg && cg.IsMinimized) &&
                !(owner is PaperDollGump pd && pd.IsMinimized))
            {
                var control = FindItemControl(owner, item.Serial);
                if (control != null)
                {
                    _clickLabel?.Dispose();
                    _clickLabel = new ItemClickLabel(world, owner, item, text,
                        new Point(control.ScreenCoordinateX + control.Width / 2,
                                  control.ScreenCoordinateY + control.Height / 2));
                    UIManager.Add(_clickLabel);
                    _clickLabel.BringOnTop();
                }
            }
            // No visible item control: retain recorded evidence for inspection,
            // but do not draw an unrelated screen-space or ground label.
            return true;
        }

'''+anchor)
    return s

def messages(s):
    return once(s,'                    TextObject msg = CreateMessage\n',
        '''                    if (type == MessageType.Label && parent is Item replayItem &&
                        ClassicUO.Game.OfflineReplay.OfflineInventoryV119.PresentNativeContainedLabel(_world, replayItem, text))
                        break; // retain the existing MessageReceived event below
                    TextObject msg = CreateMessage
''')

def packets(s):
    # Native 0x6E used to bypass the older finite recorded-animation handling.
    a='''                (byte)repeat_count,
                repeat,
                forward,
                true
            );'''
    b='''                (byte)(ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled &&
                    !repeat && repeat_count == 0 ? 1 : repeat_count),
                repeat,
                forward,
                true
            );
            if (ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled)
            {
                mobile.OfflineRecordedAnimationV140 = true;
                if (forward && frame_count > 0 && frame_count <= byte.MaxValue)
                    mobile.AnimationFrameCount = (byte)frame_count;
                Console.WriteLine($"RPV ANIM216 serial={mobile.Serial:X8} action={action} frames={frame_count} repeats={repeat_count} repeat={repeat} forward={forward} delay={delay}");
            }'''
    s=once(s,a,b)
    return once(s,'''                repeat: (type == 1 || type == 2) && mobile.Graphic == 0x0015,
                forward: true,
                fromServer: true
            );''','''                repeat: (type == 1 || type == 2) && mobile.Graphic == 0x0015,
                forward: true,
                fromServer: true
            );
            if (ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled)
                mobile.OfflineRecordedAnimationV140 = true;''')

def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client'
    pairs=[('Game/UI/Gumps/MiniMapGump.cs',minimap),
           ('Game/OfflineReplay/OfflineInventoryV119.cs',inventory),
           ('Game/Managers/MessageManager.cs',messages),
           ('Network/PacketHandlers.cs',packets)]
    updates=[(root/p,fn((root/p).read_text('utf-8-sig'))) for p,fn in pairs]
    for p,s in updates:p.write_text(s,encoding='utf-8',newline='\n')
    return {'historical_mobile_radar_disabled':True,'native_container_warning_corrected':True,'contained_label_anchor':True,'native_animation_lifecycle':True}
