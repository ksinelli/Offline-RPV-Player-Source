"""Retain only packet-observed remote HP, never infer health or pre-read future packets.
Applied after v197; seek reset precedes replay and snapshot seeding is lazy.
"""
from pathlib import Path

MEMBERS = r'''        // v198: last observed remote HP, independent of the transient mobile
        // object lifetime. 0x1D can mean out-of-range; it does not prove death.
        // Values are exactly the transmitted scale (often 0..25 on Defiance).
        private readonly Dictionary<uint, (ushort Hits, ushort Max, long Ms, bool? Dead)> _recordedHealthV198 = new();
        private bool _healthSeededV198;

        private void ResetHealthV198()
        {
            _recordedHealthV198.Clear();
            _healthSeededV198 = false;
            Console.WriteLine("RPV HEALTH198 RESET");
        }

        private void SeedHealthV198()
        {
            if (_healthSeededV198) return;
            _healthSeededV198 = true;
            // The importer has already loaded the initial recorded snapshot.
            foreach (uint serial in _world.Mobiles.Keys)
            {
                if (serial == (uint)_world.Player.Serial || serial == 0 || serial >= 0x40000000u) continue;
                var mobile = _world.Mobiles.Get(serial);
                if (mobile == null || mobile.IsDestroyed || mobile.HitsMax == 0 || mobile.Hits > mobile.HitsMax) continue;
                _recordedHealthV198[serial] = ((ushort)mobile.Hits, (ushort)mobile.HitsMax, 0, mobile.IsDead);
            }
            Console.WriteLine($"RPV HEALTH198 SEED count={_recordedHealthV198.Count}");
        }

        private static bool TryVitalV198(byte[] b, out uint serial, out ushort hits, out ushort max)
        {
            serial = 0; hits = max = 0;
            int serialOffset, hitOffset, maxOffset;
            if ((b[0] == 0xA1 && b.Length == 9) || (b[0] == 0x2D && b.Length == 17))
            { serialOffset = 1; maxOffset = 5; hitOffset = 7; }
            else if (b[0] == 0x11 && b.Length >= 41)
            { serialOffset = 3; hitOffset = 37; maxOffset = 39; }
            else return false;
            serial = BinaryPrimitives.ReadUInt32BigEndian(b.AsSpan(serialOffset, 4));
            hits = BinaryPrimitives.ReadUInt16BigEndian(b.AsSpan(hitOffset, 2));
            max = BinaryPrimitives.ReadUInt16BigEndian(b.AsSpan(maxOffset, 2));
            return serial != 0 && serial < 0x40000000u;
        }

        private void RestoreHealthV198(uint serial, long time, int index)
        {
            if (!_recordedHealthV198.TryGetValue(serial, out var value)) return;
            var mobile = _world.Mobiles.Get(serial);
            if (mobile == null || mobile.IsDestroyed) return;
            // A new life must not inherit HP observed in a prior life. A
            // positive HP sample with no known body is not applied to a ghost.
            if ((value.Dead.HasValue && value.Dead.Value != mobile.IsDead)
                || (!value.Dead.HasValue && (mobile.IsDead || value.Hits == 0)))
            {
                _recordedHealthV198.Remove(serial);
                Console.WriteLine($"RPV HEALTH198 INVALIDATE t={time} index={index} serial={serial:X8} reason=life_state");
                return;
            }
            // Never overwrite an already populated native bar. Never create a
            // mobile or restore its visibility merely because it has cached HP.
            if (mobile.HitsMax != 0) return;
            mobile.HitsMax = value.Max;
            mobile.Hits = value.Hits;
            Console.WriteLine($"RPV HEALTH198 RESTORE t={time} index={index} serial={serial:X8} name={mobile.Name} hits={value.Hits}/{value.Max} observed_ms={value.Ms} age_ms={time-value.Ms}");
        }

        private void ObserveHealthV198(Record record, int index, int previousFacet)
        {
            if (_world.MapIndex != previousFacet)
            {
                // A facet transition is a conservative identity boundary;
                // do not reuse values from a different facet.
                _recordedHealthV198.Clear();
                Console.WriteLine($"RPV HEALTH198 INVALIDATE t={record.Time} index={index} reason=facet_change");
            }
            byte[] b = record.Packet;
            if (TryVitalV198(b, out uint serial, out ushort hits, out ushort max))
            {
                if (serial == (uint)_world.Player.Serial) return;
                if (max == 0 || hits > max)
                {
                    _recordedHealthV198.Remove(serial);
                    return;
                }
                var mobile = _world.Mobiles.Get(serial);
                bool? dead = mobile == null || mobile.IsDestroyed ? (bool?)null : mobile.IsDead;
                _recordedHealthV198[serial] = (hits, max, record.Time, dead);
                // Also retain health packets that arrive before a mobile exists.
                if (!dead.HasValue)
                    Console.WriteLine($"RPV HEALTH198 DEFER t={record.Time} index={index} serial={serial:X8} hits={hits}/{max}");
                RestoreHealthV198(serial, record.Time, index);
                return;
            }
            if (b[0] == 0xAF && b.Length == 13)
            {
                uint deceased = BinaryPrimitives.ReadUInt32BigEndian(b.AsSpan(1, 4));
                if (_recordedHealthV198.Remove(deceased))
                    Console.WriteLine($"RPV HEALTH198 INVALIDATE t={record.Time} index={index} serial={deceased:X8} reason=death_packet");
                return;
            }
            int poseOffset = b[0] == 0x77 && b.Length == 17 ? 1 : b[0] == 0x78 && b.Length >= 16 ? 3 : -1;
            if (poseOffset < 0) return;
            uint sighted = BinaryPrimitives.ReadUInt32BigEndian(b.AsSpan(poseOffset, 4));
            if (sighted != (uint)_world.Player.Serial) RestoreHealthV198(sighted, record.Time, index);
        }

'''

def once(s, old, new):
    if s.count(old) != 1: raise ValueError(f'v198 expected one native anchor ({s.count(old)}): {old[:100]}')
    return s.replace(old,new,1)

def patch_native(s):
    if "private void ResetHealthV198()" in s: raise ValueError("v198 health cache already patched")
    s=once(s,'        private readonly struct Record\n', MEMBERS+'        private readonly struct Record\n')
    s=once(s,'        public void Reset()\n        {','        public void Reset()\n        {\n            ResetHealthV198();')
    s=once(s,'            int beforeEquipment = record.Packet[0] == 0x78 ? PlayerEquipmentCount() : -1;',
        '            SeedHealthV198();\n            int healthFacetV198 = _world.MapIndex;\n            int beforeEquipment = record.Packet[0] == 0x78 ? PlayerEquipmentCount() : -1;')
    s=once(s,'            ObservePacketLifecycleV171(record);',
        '            ObserveHealthV198(record, index, healthFacetV198);\n            ObservePacketLifecycleV171(record);')
    return s

def apply(fork):
    p=Path(fork)/'src/ClassicUO.Client/Game/OfflineReplay/OfflineNativePacketsV164.cs'
    s=patch_native(p.read_text(encoding='utf-8-sig'))
    p.write_text(s,encoding='utf-8',newline='\n')
    return {'last_observed_remote_hp':True,'sources':['snapshot','0x11','0x2D','0xA1'], 'restore_on_pose':['0x77','0x78'],'clear_on_rewind':True,'death_and_facet_guard':True,'native_nonzero_hp_unchanged':True,'future_packet_scan':False}
