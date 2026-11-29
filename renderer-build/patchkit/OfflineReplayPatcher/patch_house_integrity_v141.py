"""Cumulative v140 + non-destructive custom-house guard and revision replay.
Source-only. All cached data must be bound to a recorded revision and live multi.
"""
from patch_animation_lifecycle_v140 import apply as base_apply
from patch_presentation_v109 import once,sha


def patch_handlers(s):
    s=once(s,'internal static void ApplyOfflineHouseV135(World world, byte[] raw, uint serial, uint revision)',
              'internal static bool ApplyOfflineHouseV135(World world, byte[] raw, uint serial, uint revision, bool cached = false)')
    s=once(s,'            int offset = 18;\n            for (int plane = 0; plane < raw[17]; plane++)', '''            int offset = 18, slots = 0, nonzero = 0;
            bool groundOnly = raw[17] != 0;
            int declared = (raw[13] << 8) | raw[14];
            for (int plane = 0; plane < raw[17]; plane++)''')
    s=once(s,'                    if (inflater.ReadByte() != -1) throw new System.IO.InvalidDataException("Oversized house plane");', '''                    if (inflater.ReadByte() != -1) throw new System.IO.InvalidDataException("Oversized house plane");
                    slots += size / stride;
                    groundOnly &= mode == 2 && level == 0;
                    for (int j = 0; j < size; j += stride)
                        if (bounded[j] != 0 || bounded[j+1] != 0) nonzero++;''')
    s=once(s,'            var reader = new StackDataReader(raw);\n            reader.Seek(3);\n            CustomHouse(world, ref reader);', '''            // Native CustomHouse clears existing components. Do not replace the
            // foundation with a suspect ground-only packet or an unverified cache.
            if ((groundOnly && declared > slots) || (cached && declared != nonzero))
            {
                System.Console.WriteLine($"RPV house {serial:X8} revision {revision}: design incomplete/suspect ({nonzero}/{declared}, {slots} slots); existing structure retained, revision not applied");
                return false;
            }
            if (nonzero != declared)
                System.Console.WriteLine($"RPV house {serial:X8}: declared {declared}, decoded {nonzero}; design completeness uncertain");
            var reader = new StackDataReader(raw);
            reader.Seek(3);
            CustomHouse(world, ref reader);
            return true;''')
    return s


def patch_importer(s):
    s=once(s,'            if (!delta.TryGetProperty("recorded_house", out var house)) return;', '''            bool cached = false;
            if (!delta.TryGetProperty("recorded_house", out var house))
            {
                if (!delta.TryGetProperty("cached_house_v141", out house)) return;
                cached = true;
            }''')
    s=once(s,'                if (delta.GetProperty("packet_id").GetInt32() != 0xD8) throw new InvalidDataException("House packet type mismatch");', '''                if (delta.GetProperty("packet_id").GetInt32() != (cached ? 0xBF : 0xD8)) throw new InvalidDataException("House packet type mismatch");''')
    s=once(s,'                ClassicUO.Network.PacketHandlers.ApplyOfflineHouseV135(_world, raw, serial, revision);\n                Console.WriteLine($"RPV house {serial:X8} revision {revision} forwarded to native decoder");', '''                if (cached)
                {
                    byte[] notice = Convert.FromHexString(house.GetProperty("revision_notice_hex").GetString() ?? "");
                    var q = house.GetProperty("foundation");
                    if (notice.Length != 13 || notice[0] != 0xBF || notice[1] != 0 || notice[2] != 13 || notice[3] != 0 || notice[4] != 0x1D ||
                        System.Buffers.Binary.BinaryPrimitives.ReadUInt32BigEndian(notice.AsSpan(5,4)) != serial ||
                        System.Buffers.Binary.BinaryPrimitives.ReadUInt32BigEndian(notice.AsSpan(9,4)) != revision ||
                        house.GetProperty("source_index").GetInt32() < 0 || house.GetProperty("source_index").GetInt32() >= delta.GetProperty("index").GetInt32() ||
                        q.GetArrayLength() != 4 || q[0].GetInt32() != (foundation.Graphic | 0x4000) ||
                        q[1].GetInt32() != foundation.X || q[2].GetInt32() != foundation.Y || q[3].GetInt32() != foundation.Z)
                        throw new InvalidDataException("Cached house revision/foundation mismatch");
                }
                if (ClassicUO.Network.PacketHandlers.ApplyOfflineHouseV135(_world, raw, serial, revision, cached))
                    Console.WriteLine($"RPV house {serial:X8} revision {revision} forwarded to native decoder (cached={cached})");''')
    return s


def apply(fork):
    report=base_apply(fork);root=fork/'src/ClassicUO.Client'
    paths=[root/'Game/OfflineReplay/OfflineBootstrapWorldImporter.cs',root/'Network/PacketHandlers.cs']
    updates=[fn(p.read_text(encoding='utf-8-sig')) for p,fn in zip(paths,(patch_importer,patch_handlers))]
    for p,s in zip(paths,updates):p.write_text(s,encoding='utf-8',newline='\n')
    report.update(importer_sha256=sha(paths[0]),house_handler_sha256=sha(paths[1]),house_integrity='v141_source_only')
    return report
