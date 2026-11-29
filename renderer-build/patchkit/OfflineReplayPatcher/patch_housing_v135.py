"""Cumulative v134 + offline-only legacy multis and validated 0xD8 forwarding.
Source-only pending SDK build. Never dispatch broad packet streams to native handlers.
"""
from patch_ack_fallback_v134 import apply as base_apply
from patch_presentation_v109 import once,sha

GROUND='''            item.Container = 0xFFFF_FFFF;
            item.CheckGraphicChange(); // native CanBeDrawn NO DRAW filtering
            item.SetInWorldTile(
                checked((ushort)data.GetProperty("x").GetInt32()),
                checked((ushort)data.GetProperty("y").GetInt32()),
                checked((sbyte)data.GetProperty("z").GetInt32()));'''
GROUND_NEW='''            item.Container = 0xFFFF_FFFF;
            if (legacyMulti)
            {
                // Native LoadMulti uses stored XYZ during CheckGraphicChange.
                item.X = x; item.Y = y; item.Z = z;
                item.WantUpdateMulti = reloadMulti || item.MultiInfo == null;
            }
            else item.WantUpdateMulti = false;
            item.CheckGraphicChange();
            item.SetInWorldTile(x, y, z);'''
GRAPHIC='            item.Graphic = checked((ushort)data.GetProperty("art").GetInt32());'
GRAPHIC_NEW='''            ushort wireArt = checked((ushort)data.GetProperty("art").GetInt32());
            bool legacyMulti = data.TryGetProperty("legacy_multi", out var multiFlag) && multiFlag.GetBoolean();
            if (legacyMulti && (wireArt < 0x4000 || wireArt >= 0x8000 || data.GetProperty("parent").GetUInt32() != 0))
                throw new InvalidDataException("Invalid replay multi marker");
            bool onGround = data.GetProperty("parent").GetUInt32() == 0;
            ushort x = onGround ? checked((ushort)data.GetProperty("x").GetInt32()) : (ushort)0;
            ushort y = onGround ? checked((ushort)data.GetProperty("y").GetInt32()) : (ushort)0;
            sbyte z = onGround ? checked((sbyte)data.GetProperty("z").GetInt32()) : (sbyte)0;
            ushort graphic = legacyMulti ? (ushort)(wireArt & 0x3FFF) : wireArt;
            bool reloadMulti = !item.IsMulti || item.Graphic != graphic || item.X != x || item.Y != y || item.Z != z || item.Hue != data.GetProperty("hue").GetUInt16();
            if (item.IsMulti && (!legacyMulti || reloadMulti)) _world.HouseManager.Remove(serial);
            item.IsMulti = legacyMulti;
            item.Graphic = graphic;'''
METHOD='''        private void RemoveReplayItemWithHouse(uint serial)
        {
            if (_world.Items.Get(serial)?.IsMulti == true) _world.HouseManager.Remove(serial);
            _world.RemoveItem(serial, true);
        }
        private void ApplyRecordedHouse(JsonElement delta)
        {
            if (!delta.TryGetProperty("recorded_house", out var house)) return;
            try
            {
                if (delta.GetProperty("packet_id").GetInt32() != 0xD8) throw new InvalidDataException("House packet type mismatch");
                byte[] raw = Convert.FromHexString(house.GetProperty("raw_hex").GetString() ?? "");
                uint serial = house.GetProperty("serial").GetUInt32();
                uint revision = house.GetProperty("revision").GetUInt32();
                var foundation = _world.Items.Get(serial);
                if (foundation == null || !foundation.IsMulti || foundation.MultiInfo == null)
                { Console.WriteLine($"RPV house {serial:X8} omitted: missing multi assets or foundation"); return; }
                ClassicUO.Network.PacketHandlers.ApplyOfflineHouseV135(_world, raw, serial, revision);
                Console.WriteLine($"RPV house {serial:X8} revision {revision} forwarded to native decoder");
            }
            catch (Exception ex) { Console.WriteLine($"RPV house omitted: {ex.Message}"); }
        }

'''
# Private native handler called only after exact packet type, serial, lengths, mode and bounded decompression validation.
WRAPPER='''        internal static void ApplyOfflineHouseV135(World world, byte[] raw, uint serial, uint revision)
        {
            if (!ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled)
                throw new System.InvalidOperationException("Offline replay required");
            if (raw.Length < 18 || raw.Length > 50000 || raw[0] != 0xD8 || raw[3] != 3 ||
                ((raw[1] << 8) | raw[2]) != raw.Length || ((raw[15] << 8) | raw[16]) != raw.Length - 17 ||
                System.Buffers.Binary.BinaryPrimitives.ReadUInt32BigEndian(raw.AsSpan(5,4)) != serial ||
                System.Buffers.Binary.BinaryPrimitives.ReadUInt32BigEndian(raw.AsSpan(9,4)) != revision)
                throw new System.IO.InvalidDataException("Invalid recorded house header");
            int offset = 18;
            for (int plane = 0; plane < raw[17]; plane++)
            {
                if (offset + 4 > raw.Length) throw new System.IO.InvalidDataException("Truncated plane");
                int mode = raw[offset] >> 4, level = raw[offset] & 15;
                int size = raw[offset+1] | ((raw[offset+3] & 0xF0) << 4);
                int compressed = raw[offset+2] | ((raw[offset+3] & 15) << 8);
                offset += 4;
                int stride = mode == 0 ? 5 : mode == 1 ? 4 : mode == 2 ? 2 : 0;
                if (stride == 0 || size == 0 || size % stride != 0 || compressed == 0 || offset + compressed > raw.Length || (mode == 2 && level > 8))
                    throw new System.IO.InvalidDataException("Invalid house plane");
                using (var input = new System.IO.MemoryStream(raw, offset, compressed, false))
                using (var inflater = new System.IO.Compression.ZLibStream(input, System.IO.Compression.CompressionMode.Decompress))
                {
                    byte[] bounded = new byte[size];
                    inflater.ReadExactly(bounded);
                    if (inflater.ReadByte() != -1) throw new System.IO.InvalidDataException("Oversized house plane");
                }
                offset += compressed;
            }
            if (offset != raw.Length) throw new System.IO.InvalidDataException("Unexpected design data");
            var reader = new StackDataReader(raw);
            reader.Seek(3);
            CustomHouse(world, ref reader);
        }

'''
def patch_importer(s):
    s=once(s,GRAPHIC,GRAPHIC_NEW)
    s=once(s,GROUND,GROUND_NEW)
    s=once(s,'foreach (var serial in _world.Items.Keys.ToArray()) _world.RemoveItem(serial, true);','foreach (var serial in _world.Items.Keys.ToArray()) RemoveReplayItemWithHouse(serial);')
    s=once(s,'_world.RemoveItem(id.GetUInt32(), true);','RemoveReplayItemWithHouse(id.GetUInt32());')
    s=once(s,'            CurrentReplayTimeMs = t;','            ApplyRecordedHouse(delta);\n            CurrentReplayTimeMs = t;')
    return once(s,'        private void UpsertItem(JsonElement data)',METHOD+'        private void UpsertItem(JsonElement data)')
def patch_handlers(s):
    a='        private static void CustomHouse(World world, ref StackDataReader p)'
    return once(s,a,WRAPPER+a)
def apply(fork):
    report=base_apply(fork)
    root=fork/'src/ClassicUO.Client'
    for rel,fn,key in [('Game/OfflineReplay/OfflineBootstrapWorldImporter.cs',patch_importer,'importer_sha256'),('Network/PacketHandlers.cs',patch_handlers,'house_handler_sha256')]:
        p=root/rel;p.write_text(fn(p.read_text(encoding='utf-8-sig')),encoding='utf-8',newline='\n');report[key]=sha(p)
    return report
