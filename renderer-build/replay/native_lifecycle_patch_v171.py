"""v172: Defiance-first, recorded-time, identity-aware offline replay lifecycle candidate.

Live ClassicUO removes out-of-range mobiles and ground items, but the v65
integration disabled its wall-clock cleanup. When thousands of RPV packets are
applied in a seek batch, wall-clock cleanup does not run between player moves.

This experiment restores the *presentation* consequence at the moment each
recorded or provisional local movement is applied. It retains all world data
until explicit server delete packets arrive. Remote mobiles and ground items
are not shown again merely because the local player returns; a fresh original
packet must reintroduce the serial.

For Defiance clips, the five field spells use the agreed Renaissance/Defiance
GM-Magery visual lifetime defaults (Wall 10s, Poison 44s, Paralyze 36s,
Fire 54s, Energy 30s). For non-Defiance recordings, a calibrated conservative
maximum observed lifetime requires 8 explicit 0x1D removals of that graphic.
No global corpse timer. Recorded bytes,
coordinates, and timestamps are never changed.
"""
from pathlib import Path


def once(s, old, new, what):
    n=s.count(old)
    if n!=1:
        raise ValueError(f'v171 {what}: expected 1 source anchor, found {n}: {old[:115]!r}')
    return s.replace(old,new,1)

FIELDS='''        // v171: presentation-only cache lifecycle in recorded time. Native
        // 0x1D handlers still own all actual world removals and equipment.
        private static OfflineNativePacketsV164 _lifecycleActiveV171;
        private readonly HashSet<uint> _rangedMobilesV171 = new();
        private readonly HashSet<uint> _rangedGroundV171 = new();
        private readonly HashSet<uint> _expiredFieldsV171 = new();
        private readonly Dictionary<uint, (ushort Graphic, long SeenMs)> _liveFieldsV171 = new();
        private readonly Dictionary<ushort, (long MaxMs, int Samples)> _fieldEvidenceV171 = new();
        private long _lastSweepMsV171 = -1;
        private int _rangeMobileRetirementsV171, _rangeGroundRetirementsV171, _fieldRetirementsV171;

        internal static bool SuppressMobileV171(uint serial) =>
            Enabled && _lifecycleActiveV171 != null
            && _lifecycleActiveV171._rangedMobilesV171.Contains(serial);

        internal static bool SuppressGroundItemV171(uint serial) =>
            Enabled && _lifecycleActiveV171 != null
            && (_lifecycleActiveV171._rangedGroundV171.Contains(serial)
                || _lifecycleActiveV171._expiredFieldsV171.Contains(serial));

        // v172: Defiance UOR takes priority over cross-server heuristics.
        // These flags originate from the selected RPV, not the installed client.
        private readonly bool _defianceRulesV172 =
            (Environment.GetEnvironmentVariable("CUO_RPV_REPLAY_SHARD") ?? "")
                .Contains("Defiance", StringComparison.OrdinalIgnoreCase);

        private static bool IsFieldGraphicV171(ushort graphic) =>
            graphic == 0x0080 || graphic == 0x0082
            || (graphic >= 0x3914 && graphic <= 0x3929)
            || (graphic >= 0x3946 && graphic <= 0x3964)
            || (graphic >= 0x3967 && graphic <= 0x397A)
            || (graphic >= 0x398C && graphic <= 0x399F);

        private bool IsDefianceCtfCorpseV172(byte[] packet, ushort graphic)
        {
            if (!_defianceRulesV172 || _world.MapIndex != 0 || graphic != 0x2006 ||
                packet.Length < 14 || packet[0] != 0x1A) return false;
            uint encodedSerial = BinaryPrimitives.ReadUInt32BigEndian(packet.AsSpan(3, 4));
            ushort encodedGraphic = BinaryPrimitives.ReadUInt16BigEndian(packet.AsSpan(7, 2));
            int offset = 9;
            if ((encodedSerial & 0x8000_0000) != 0) offset += 2;
            if ((encodedGraphic & 0x8000) != 0) offset++;
            if (offset + 4 > packet.Length) return false;
            int x = BinaryPrimitives.ReadUInt16BigEndian(packet.AsSpan(offset, 2)) & 0x7FFF;
            int y = BinaryPrimitives.ReadUInt16BigEndian(packet.AsSpan(offset + 2, 2)) & 0x3FFF;
            // Source-backed historical GameRegion rectangle facts.
            // Same coordinate table as preparation's CtF classification.
            return __DEFIANCE_ARENA_PREDICATE_V219__;
        }

        // Exact pre-SA 0x1A packet header: serial and graphic are big-endian,
        // with the serial high bit indicating an optional amount and the graphic
        // high bit indicating an increment byte. This does not invent items.
        private static bool TryLegacyGroundV171(byte[] packet, out uint serial, out ushort graphic)
        {
            serial = 0; graphic = 0;
            if (packet.Length < 10 || packet[0] != 0x1A) return false;
            uint encoded = BinaryPrimitives.ReadUInt32BigEndian(packet.AsSpan(3, 4));
            serial = encoded & 0x7FFF_FFFF;
            ushort art = BinaryPrimitives.ReadUInt16BigEndian(packet.AsSpan(7, 2));
            int amountSize = (encoded & 0x8000_0000) != 0 ? 2 : 0;
            int incOffset = 9 + amountSize;
            if ((art & 0x8000) != 0)
            {
                if (incOffset >= packet.Length) return false;
                graphic = (ushort)((art & 0x7FFF) + packet[incOffset]);
            }
            else graphic = art;
            return true;
        }

        // For other shards, calibration is accepted after 8 explicit deletion
        // witnesses for the SAME graphic in this exact recording. The maximum
        // witnessed lifespan is an upper bound, not a fixed spell duration.
        private void CalibrateFieldEvidenceV171()
        {
            var live = new Dictionary<uint, (ushort Graphic, long Ms)>();
            foreach (var r in _records)
            {
                if (r.Packet[0] == 0x1A && TryLegacyGroundV171(r.Packet, out uint s, out ushort g))
                {
                    if (IsFieldGraphicV171(g)) live[s] = (g, r.Time);
                    else live.Remove(s);
                }
                else if (r.Packet[0] == 0x1D && r.Packet.Length == 5)
                {
                    uint serial = BinaryPrimitives.ReadUInt32BigEndian(r.Packet.AsSpan(1, 4));
                    if (live.TryGetValue(serial, out var entry))
                    {
                        long observed = r.Time - entry.Ms;
                        if (observed >= 0 && observed <= 600000)
                        {
                            _fieldEvidenceV171.TryGetValue(entry.Graphic, out var prior);
                            _fieldEvidenceV171[entry.Graphic] =
                                (Math.Max(prior.MaxMs, observed), prior.Samples + 1);
                        }
                        live.Remove(serial);
                    }
                }
            }
            foreach (var e in _fieldEvidenceV171)
                if (e.Value.Samples >= 8)
                    Console.WriteLine($"RPV lifecycle v171: field art 0x{e.Key:X4} has {e.Value.Samples} explicit removals, max observed lifespan {e.Value.MaxMs} ms; display-only safety margin follows");
        }

        private long CalibratedFieldLimitV171(ushort graphic)
        {
            if (_defianceRulesV172)
            {
                // Defiance replay defaults; explicit 0x1D deletion always wins.
                // Configured in recorded milliseconds, never wall-clock time.
                if (graphic == 0x0080 || graphic == 0x0082) return 10_000; // Wall of Stone
                if (graphic >= 0x3914 && graphic <= 0x3929) return 44_000; // Poison Field
                if (graphic >= 0x3967 && graphic <= 0x397A) return 36_000; // Paralyze Field
                if (graphic >= 0x398C && graphic <= 0x399F) return 54_000; // Fire Field
                if (graphic >= 0x3946 && graphic <= 0x3964) return 30_000; // Energy Field
            }
            if (!_fieldEvidenceV171.TryGetValue(graphic, out var sample) || sample.Samples < 8)
                return -1;
            // More conservative than every matching lifetime explicitly
            // witnessed in this recording. No interpolation of packet events.
            return sample.MaxMs + Math.Max(1500, sample.MaxMs / 10);
        }

        private void SweepFieldLifetimesV171(long timeMs)
        {
            if (_lastSweepMsV171 >= 0 && timeMs - _lastSweepMsV171 < 250) return;
            _lastSweepMsV171 = timeMs;
            if (_liveFieldsV171.Count == 0) return;
            var hide = new List<uint>();
            foreach (var pair in _liveFieldsV171)
            {
                long limit = CalibratedFieldLimitV171(pair.Value.Graphic);
                if (limit >= 0 && timeMs - pair.Value.SeenMs > limit
                    && !_expiredFieldsV171.Contains(pair.Key))
                    hide.Add(pair.Key);
            }
            foreach (uint expiredSerial in hide)
            {
                // Do NOT discard the first-seen record: repeated 0x1A packets
                // with the same serial/graphic must not resurrect the expired
                // field. A recorded 0x1D or changed graphic ends its identity.
                if (_expiredFieldsV171.Add(expiredSerial)) _fieldRetirementsV171++;
            }
        }

        private void ObservePacketLifecycleV171(Record record)
        {
            byte op = record.Packet[0];
            if (op == 0x1A && TryLegacyGroundV171(record.Packet, out uint groundSerialV172, out ushort graphic))
            {
                _rangedGroundV171.Remove(groundSerialV172);
                if (IsDefianceCtfCorpseV172(record.Packet, graphic))
                    _rangedGroundV171.Add(groundSerialV172); // instant visual CTF corpse removal
                if (IsFieldGraphicV171(graphic))
                {
                    // Only a genuinely new serial or a changed graphic starts a
                    // new field lifetime. Repeated 0x1A updates cannot reset the
                    // timer or restore already-expired artwork.
                    if (!_liveFieldsV171.TryGetValue(groundSerialV172, out var previous)
                        || previous.Graphic != graphic)
                    {
                        _expiredFieldsV171.Remove(groundSerialV172);
                        _liveFieldsV171[groundSerialV172] = (graphic, record.Time);
                    }
                }
                else
                {
                    _liveFieldsV171.Remove(groundSerialV172);
                    _expiredFieldsV171.Remove(groundSerialV172);
                }
            }
            else if (op == 0x1D && record.Packet.Length == 5)
            {
                uint removedSerialV172 = BinaryPrimitives.ReadUInt32BigEndian(record.Packet.AsSpan(1, 4));
                _rangedMobilesV171.Remove(removedSerialV172);
                _rangedGroundV171.Remove(removedSerialV172);
                _liveFieldsV171.Remove(removedSerialV172);
                _expiredFieldsV171.Remove(removedSerialV172);
            }
            else if ((op == 0x77 && record.Packet.Length >= 5)
                || (op == 0x78 && record.Packet.Length >= 7))
            {
                int offset = op == 0x78 ? 3 : 1;
                uint mobileSerialV172 = BinaryPrimitives.ReadUInt32BigEndian(record.Packet.AsSpan(offset, 4));
                _rangedMobilesV171.Remove(mobileSerialV172); // original server reintroduction
            }
            SweepFieldLifetimesV171(record.Time);
        }

        private void CullOutOfRangeV171()
        {
            if (_world.Player == null || _world.Player.IsDestroyed) return;
            int range = _world.ClientViewRange;
            // Entity.Distance uses World.RangeSize, which can lag during fast
            // seeks. Compare directly with the replay-updated player XY.
            int x = _world.Player.X, y = _world.Player.Y;
            // Preserve snapshots, mobile equipment, corpse contents and serial
            // identity. Only the rendering and hit-testing of stale *ground*
            // entities is suppressed; live server packets can show them again.
            foreach (var mob in _world.Mobiles.Values)
                if (!mob.IsDestroyed && mob.Serial != _world.Player.Serial
                    && Math.Max(Math.Abs((int)mob.X - x), Math.Abs((int)mob.Y - y)) > range
                    && _rangedMobilesV171.Add(mob.Serial))
                    _rangeMobileRetirementsV171++;
            foreach (var item in _world.Items.Values)
                if (!item.IsDestroyed && item.OnGround && !item.IsMulti
                    && Math.Max(Math.Abs((int)item.X - x), Math.Abs((int)item.Y - y)) > range
                    && _rangedGroundV171.Add(item.Serial))
                    _rangeGroundRetirementsV171++;
        }

        private void ResetLifecyclesV171()
        {
            _rangedMobilesV171.Clear(); _rangedGroundV171.Clear();
            _expiredFieldsV171.Clear(); _liveFieldsV171.Clear();
            _lastSweepMsV171 = -1;
            _rangeMobileRetirementsV171 = _rangeGroundRetirementsV171 = _fieldRetirementsV171 = 0;
            _lifecycleActiveV171 = this;
        }

'''


def patch_native(s):
    from ctf_detection_v195 import csharp_arena_expression
    fields=once(FIELDS,'__DEFIANCE_ARENA_PREDICATE_V219__',
                csharp_arena_expression(),'historical arena boundaries')
    s=once(s,'        private readonly struct Record\n',fields+'        private readonly struct Record\n','lifecycle members')
    s=once(s,'            if (at != bytes.Length) throw new InvalidDataException("Trailing RPN1 bytes");',
      '            if (at != bytes.Length) throw new InvalidDataException("Trailing RPN1 bytes");\n            CalibrateFieldEvidenceV171();\n            ResetLifecyclesV171();',
      'native calibration init')
    s=once(s,'            _seekSpeechSkipped = 0;\n            LocalRunContinuityUntilTickV170 = 0;',
      '            _seekSpeechSkipped = 0;\n            ResetLifecyclesV171();\n            LocalRunContinuityUntilTickV170 = 0;',
      'seek and restart lifecycle reset')
    s=once(s,'            int beforeEquipment = record.Packet[0] == 0x78 ? PlayerEquipmentCount() : -1;',
      '            int beforeEquipment = record.Packet[0] == 0x78 ? PlayerEquipmentCount() : -1;\n            int localXBeforeV171 = _world.Player.X, localYBeforeV171 = _world.Player.Y;',
      'local position before update')
    s=once(s,'            _next++;\n            if (index % 10000 == 0',
      '''            ObservePacketLifecycleV171(record);
            if (localXBeforeV171 != _world.Player.X || localYBeforeV171 != _world.Player.Y)
                CullOutOfRangeV171();
            _next++;
            if (index % 10000 == 0''',
      'packet-time object cache transitions')
    # Keep v170's own native movement summary; write a separate sparse audit.
    s=once(s,'                _lastSummaryIndex = index;\n',
      '''                _lastSummaryIndex = index;
                Console.WriteLine($"RPV lifecycle v171: at {time}ms, { _rangeMobileRetirementsV171 } offscreen mobiles, { _rangeGroundRetirementsV171 } offscreen ground items, { _fieldRetirementsV171 } time-retired fields; source packet identities unchanged");
''','lifecycle diagnostics')
    return s


def patch_visibility(s):
    old='''internal static bool Suppress(uint serial) => OfflineReplayMode.Enabled && Hidden.Contains(serial);'''
    new='''internal static bool Suppress(uint serial) => OfflineReplayMode.Enabled
            && (Hidden.Contains(serial) || OfflineNativePacketsV164.SuppressMobileV171(serial));'''
    return once(s,old,new,'mobile presentation guard')


def patch_items(s):
    if 'SuppressGroundItemV171(Serial)' in s:
        raise ValueError('v172 item visibility patch already applied')
    # v172 HF: target the known method signatures rather than the variable
    # IsDestroyed/lighting block. This survives source formatting changes and
    # earlier cumulative overlays in the pinned ClassicUO revision.
    guard='''OnGround && ClassicUO.Game.OfflineReplay.OfflineNativePacketsV164.SuppressGroundItemV171(Serial)'''
    draw='''        public override bool Draw(UltimaBatcher2D batcher, int posX, int posY, float depth)
        {'''
    draw_new=draw+"\n            if ("+guard+") return false;"
    s=once(s,draw,draw_new,'ground item draw entry')
    click='''        public override bool CheckMouseSelection()
        {'''
    click_new=click+"\n            if ("+guard+") return false;"
    s=once(s,click,click_new,'ground item mouse selection entry')
    return s


def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client'
    targets=[(root/'Game/OfflineReplay/OfflineNativePacketsV164.cs',patch_native),
             (root/'Game/OfflineReplay/OfflineVisibilityV146.cs',patch_visibility),
             (root/'Game/GameObjects/Views/ItemView.cs',patch_items)]
    # All three anchors are verified before any file is changed.
    revised=[(p,fn(p.read_text(encoding='utf-8-sig'))) for p,fn in targets]
    for p,s in revised:p.write_text(s,encoding='utf-8',newline='\n')
    return {'recorded_packet_bytes_changed':False,
            'physical_player_movement_changed':False,
            'original_client_view_range':True,
            'player_mobile_range_eviction':True,
            'ground_item_range_eviction':True,
            'spell_field_expiry':'Defiance Wall 10s, Poison 44s, Paralyze 36s, Fire 54s, Energy 30s; other shards recorded-calibrated',
            'field_calibration_min_explicit_removals':8,
            'corpse_timeout':False,
            'defiance_ctf_corpse_suppression':True,
            'presentation_only':True}
