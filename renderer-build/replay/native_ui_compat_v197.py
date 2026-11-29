"""Packet-size based legacy container decoding, and read-only health-bar diagnostics."""
from pathlib import Path

def once(s, old, new):
    if s.count(old)!=1: raise ValueError('v197 unexpected source anchor: '+old[:120])
    return s.replace(old,new,1)

def in_method(s, name, transform):
    start='        private static void '+name+'(World world, ref StackDataReader p)'
    if s.count(start)!=1: raise ValueError('v197 missing method '+name)
    a=s.index(start); b=s.find('\n        private static ',a+len(start))
    if b<0: raise ValueError('v197 missing method boundary '+name)
    return s[:a]+transform(s[a:b])+s[b:]

def patch_packets(s):
    guard='if (Client.Game.UO.Version >= Utility.ClientVersion.CV_6017)'
    offline='ClassicUO.Game.OfflineReplay.OfflineNativePacketsV164.Enabled'
    s=in_method(s,'UpdateContainedItem',lambda x:once(x,guard, f'if ({offline} ? p.Length == 21 : Client.Game.UO.Version >= Utility.ClientVersion.CV_6017)'))
    def multiple(x):
        x=once(x,'            ushort count = p.ReadUInt16BE();',f'''            ushort count = p.ReadUInt16BE();
            bool replay = {offline};
            if (replay && p.Length != 5 + count * 19 && p.Length != 5 + count * 20)
                throw new System.IO.InvalidDataException("Unsupported recorded container item layout");
            bool hasGrid = replay ? p.Length == 5 + count * 20 : Client.Game.UO.Version >= Utility.ClientVersion.CV_6017;''')
        return once(x,guard,'if (hasGrid)')
    s=in_method(s,'UpdateContainedItems',multiple)
    # Do not change health state or synthesize missing values; audit only.
    anchor='            AnalyzePacket(world, recorded.AsSpan(), offset);'
    s=once(s,anchor,anchor+'''
            if ((recorded[0] == 0xA1 && recorded.Length == 9) ||
                (recorded[0] == 0x2D && recorded.Length == 17) ||
                (recorded[0] == 0x11 && recorded.Length >= 41))
            {
                uint id = System.Buffers.Binary.BinaryPrimitives.ReadUInt32BigEndian(recorded.AsSpan(offset, 4));
                var entity = world.Get(id);
                int maxOffset = recorded[0] == 0x11 ? 39 : 5;
                int hitOffset = recorded[0] == 0x11 ? 37 : 7;
                ushort max = System.Buffers.Binary.BinaryPrimitives.ReadUInt16BigEndian(recorded.AsSpan(maxOffset, 2));
                ushort hits = System.Buffers.Binary.BinaryPrimitives.ReadUInt16BigEndian(recorded.AsSpan(hitOffset, 2));
                Console.WriteLine($"RPV UI197 VITAL op={recorded[0]:X2} serial={id:X8} recorded={hits}/{max} present={entity != null} native={(entity == null ? -1 : (int)entity.Hits)}/{(entity == null ? -1 : (int)entity.HitsMax)}");
            }''')
    return s

def patch_health(s):
    a='            GameActions.RequestMobileStatus(world, entity.Serial, true);'
    return once(s,a,'''            if (ClassicUO.Game.OfflineReplay.OfflineNativePacketsV164.Enabled)
                Console.WriteLine($"RPV UI197 BAR serial={entity.Serial:X8} name={entity.Name} hits={entity.Hits}/{entity.HitsMax}");
'''+a)

def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client'
    pairs=[(root/'Network/PacketHandlers.cs',patch_packets),(root/'Game/UI/Gumps/HealthBarGump.cs',patch_health)]
    revised=[(p,fn(p.read_text(encoding='utf-8-sig'))) for p,fn in pairs]
    for p,s in revised:p.write_text(s,encoding='utf-8',newline='\n')
    return {'container_layout':'packet_length','health_diagnostics_only':True,'movement_unchanged':True}
