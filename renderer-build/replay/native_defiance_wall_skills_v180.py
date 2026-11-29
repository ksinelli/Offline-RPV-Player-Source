"""v180: keep Defiance CtF decorative wall items; initialize native skill groups.

The original Bjarne RPV carries permanent 0x0080 wall tiles with nonzero
hues (1106, 38), and re-sends the same item serials at 18:03.617. Before
v180, v171's Wall of Stone TTL treated every 0x0080 graphic as a 10-second
spell, including those persistent CtF base tiles. This identifies the
original packet's optional hue before classifying a wall as a timed spell.

v196: all Defiance recordings use the hue discriminator, without an arena gate. Untinted (hue 0) Wall of Stone
continues to expire after 10 recorded seconds and all explicit 0x1D
removals still win. No packet or world-state changes.

The skill fix uses ClassicUO's own MakeDefault() when its group collection
is empty. Existing grouped/renamed skills are never reset.
"""
from pathlib import Path


def once(s,old,new,what):
    n=s.count(old)
    if n!=1:raise ValueError(f'v180 {what}: expected 1 source anchor, found {n}: {old[:115]!r}')
    return s.replace(old,new,1)

HUE_CODE='''        // v180: these Defiance CtF base walls deliberately reuse Wall of
        // Stone artwork but are dyed to identify the team. The 0x1A packet's
        // optional hue flag is in the high bit of its Y coordinate. Decode
        // that hue rather than mistaking permanent scenery for a spell.
        private static bool TryLegacyGroundHueV180(byte[] packet, out ushort hue)
        {
            hue = 0;
            if (packet.Length < 14 || packet[0] != 0x1A) return false;
            uint serialFlags = BinaryPrimitives.ReadUInt32BigEndian(packet.AsSpan(3, 4));
            ushort artFlags = BinaryPrimitives.ReadUInt16BigEndian(packet.AsSpan(7, 2));
            int offset = 9;
            if ((serialFlags & 0x8000_0000) != 0) offset += 2;
            if ((artFlags & 0x8000) != 0) offset++;
            if (offset + 5 > packet.Length) return false;
            ushort x = BinaryPrimitives.ReadUInt16BigEndian(packet.AsSpan(offset, 2));
            ushort y = BinaryPrimitives.ReadUInt16BigEndian(packet.AsSpan(offset + 2, 2));
            offset += 4;
            if ((x & 0x8000) != 0) offset++; // optional facing byte
            offset++; // Z coordinate
            if (offset > packet.Length) return false;
            if ((y & 0x8000) == 0) return true; // no optional hue: hue 0
            if (offset + 2 > packet.Length) return false;
            hue = BinaryPrimitives.ReadUInt16BigEndian(packet.AsSpan(offset, 2));
            return true;
        }

        private bool IsDefianceHuedWallV196(byte[] packet, ushort graphic)
        {
            // v196: on Defiance, spell-created walls are never hued.
            // Permanent scenery is identified by hue, independent of arena,
            // filename, initial position, or player entry/exit.
            return _defianceRulesV172 && (graphic == 0x0080 || graphic == 0x0082)
                && TryLegacyGroundHueV180(packet, out ushort hue) && hue != 0;
        }

'''


def patch_native(s):
    s=once(s,
        '        private static bool IsFieldGraphicV171(ushort graphic) =>',
        HUE_CODE+'        private static bool IsFieldGraphicV171(ushort graphic) =>',
        'insert legacy 0x1A hue filter')
    s=once(s,'if (IsFieldGraphicV171(g)) live[s] = (g, r.Time);',
        'if (IsFieldGraphicV171(g) && !IsDefianceHuedWallV196(r.Packet, g)) live[s] = (g, r.Time);',
        'exclude permanent walls from timed field calibration')
    s=once(s,'                if (IsFieldGraphicV171(graphic))\n                {',
        '                if (IsFieldGraphicV171(graphic) && !IsDefianceHuedWallV196(record.Packet, graphic))\n                {',
        'exclude permanent walls from field expiry')
    return s


def patch_skills(s):
    if 'v180: offline sessions may have no skillsgroups.xml loaded.' in s:
        raise ValueError('v180 skills groups already initialized')
    anchor='''            var g = UIManager.GetGump<StandardSkillsGump>();
            if (g == null) { g = new StandardSkillsGump(world) { X = 100, Y = 100 }; UIManager.Add(g); }
'''
    revised='''            // v180: offline sessions may have no skillsgroups.xml loaded.
            // The native gump only builds controls from existing groups; its
            // Reset Groups button normally populates these on demand.
            // Initialize them once, without changing any customized groups.
            if (world.SkillsGroupManager.Groups.Count == 0)
                world.SkillsGroupManager.MakeDefault();
            var g = UIManager.GetGump<StandardSkillsGump>();
            if (g == null) { g = new StandardSkillsGump(world) { X = 100, Y = 100 }; UIManager.Add(g); }
'''
    return once(s,anchor,revised,'initialize empty skills group list before gump construction')


def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client/Game/OfflineReplay'
    targets=[(root/'OfflineNativePacketsV164.cs',patch_native),
             (root/'OfflineSkillsV148.cs',patch_skills)]
    # v149 installs the adapter OfflineNativeSkillsV149.cs into the source
    # tree under the compiled name OfflineSkillsV148.cs (see
    # patch_product_v149.py). Never patch the adapter-only filename.
    # Validate every target before touching either file.
    updates=[(path,fn(path.read_text(encoding='utf-8-sig'))) for path,fn in targets]
    for path,content in updates:path.write_text(content,encoding='utf-8',newline='\n')
    return {'defiance_ctf_tinted_wall_items_preserved':True,
            'defiance_spell_wall_10s_unchanged':True,
            'native_default_skill_groups_initialized_if_empty':True,
            'existing_skill_groups_untouched':True,
            'recorded_packets_modified':False}
