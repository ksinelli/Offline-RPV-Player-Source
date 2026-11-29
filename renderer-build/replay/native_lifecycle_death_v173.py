"""v173 recorded-time death-animation cleanup and conservative Defiance visibility edge.

The pinned ClassicUO 0xAF handler changes a dying mobile's serial to
0x80000000|original and ordinarily removes it from Mobile.ProcessAnimation().
That uses Time.Ticks; batch seeking advances RPV time without advancing the
real-time animation loop. Bound the ephemeral death-pose lifetime by recorded
time, never delete an ordinary 0x2006 corpse here. Explicit server packets and
existing field expiry take precedence.
"""
from pathlib import Path


def once(s, old, new, label):
    n=s.count(old)
    if n != 1:
        raise ValueError(f'v173 {label}: expected one known anchor, found {n}: {old[:90]!r}')
    return s.replace(old,new,1)


def patch_native(s):
    s=once(s,
      '        private readonly HashSet<uint> _expiredFieldsV171 = new();',
      '''        private readonly HashSet<uint> _expiredFieldsV171 = new();
        // Transient 0xAF high-bit dying mobiles use real-time animation in
        // normal ClassicUO. Replay seeks need an equivalent recorded-time end.
        private readonly Dictionary<uint, long> _dyingActorsV173 = new();
        private readonly Dictionary<uint, long> _lastMobilePoseV173 = new();
        private long _replayNowV173;
        private long _lastMobileSweepV173 = -1;
        private int _retiredDyingActorsV173;''',
      'death and pose state')
    mark='''        private void ObservePacketLifecycleV171(Record record)
        {'''
    method='''        private void RetireDyingActorsV173(long replayMs)
        {
            if (_dyingActorsV173.Count == 0) return;
            // Native temporary dying mobiles last for one short animation, not
            // for an indefinitely frozen pose after a batched seek. 1500ms is
            // also the pinned client's death-screen presentation time; it is
            // NOT an ordinary corpse/item decay time.
            var expired = new List<uint>();
            foreach (var pair in _dyingActorsV173)
                if (replayMs - pair.Value >= 1500) expired.Add(pair.Key);
            foreach (uint dyingSerial in expired)
            {
                _dyingActorsV173.Remove(dyingSerial);
                var temporary = _world.Mobiles.Get(dyingSerial);
                if (temporary == null || temporary.IsDestroyed) continue;
                _world.CorpseManager.Remove(0, dyingSerial);
                _world.RemoveMobile(dyingSerial, true);
                _retiredDyingActorsV173++;
            }
        }

'''+mark
    s=once(s,mark,method,'death method introduction')
    begin='''            byte op = record.Packet[0];
            if (op == 0x1A'''
    s=once(s,begin,'''            byte op = record.Packet[0];
            _replayNowV173 = record.Time;
            if (op == 0x1A''','replay clock')
    branch='''            else if (op == 0x1D && record.Packet.Length == 5)
            {'''
    s=once(s,branch,'''            else if (op == 0xAF && record.Packet.Length == 13)
            {
                uint deceasedOriginalV173 = BinaryPrimitives.ReadUInt32BigEndian(record.Packet.AsSpan(1, 4));
                uint dyingSerialV173 = deceasedOriginalV173 | 0x8000_0000u;
                // Only track a real ephemeral sprite actually created by the
                // native handler. Do not fabricate a new death actor.
                if (_world.Mobiles.Get(dyingSerialV173) != null)
                    _dyingActorsV173[dyingSerialV173] = record.Time;
            }
            else if (op == 0x1D && record.Packet.Length == 5)
            {''','native 0xAF ephemeral actor observation')
    intro='''                _rangedMobilesV171.Remove(mobileSerialV172); // original server reintroduction'''
    s=once(s,intro,intro+'''
                _lastMobilePoseV173[mobileSerialV172] = record.Time;''','sighted mobile timestamp')
    ending='''            SweepFieldLifetimesV171(record.Time);
        }

        private void CullOutOfRangeV171()'''
    s=once(s,ending,'''            SweepFieldLifetimesV171(record.Time);
            RetireDyingActorsV173(record.Time);
            if (_lastMobileSweepV173 < 0 || record.Time - _lastMobileSweepV173 >= 1000)
            {
                _lastMobileSweepV173 = record.Time;
                CullOutOfRangeV171();
            }
        }

        private void CullOutOfRangeV171()''','recorded-time display sweep')
    range_a='''            int range = _world.ClientViewRange;
            // Entity.Distance uses World.RangeSize'''
    s=once(s,range_a,'''            // The pinned modern client defaults to a 24-tile view, whereas
            // the Defiance-era client had a smaller classical viewing area.
            // Preserve the original range on non-Defiance recordings.
            int range = _defianceRulesV172
                ? Math.Min((int)_world.ClientViewRange, 18)
                : (int)_world.ClientViewRange;
            // Entity.Distance uses World.RangeSize''','Defiance viewing area')
    s=once(s,'''                    && Math.Max(Math.Abs((int)mob.X - x), Math.Abs((int)mob.Y - y)) > range
                    && _rangedMobilesV171.Add(mob.Serial))''',
'''                    && (Math.Max(Math.Abs((int)mob.X - x), Math.Abs((int)mob.Y - y)) > range
                        || (_defianceRulesV172
                            && Math.Max(Math.Abs((int)mob.X - x), Math.Abs((int)mob.Y - y)) >= range
                            && _lastMobilePoseV173.TryGetValue(mob.Serial, out long sightTimeV173)
                            && _replayNowV173 - sightTimeV173 >= 5000))
                    && _rangedMobilesV171.Add(mob.Serial))''','near-edge stale mobile rule')
    s=once(s,'''            _expiredFieldsV171.Clear(); _liveFieldsV171.Clear();
            _lastSweepMsV171 = -1;''',
'''            _expiredFieldsV171.Clear(); _liveFieldsV171.Clear();
            _dyingActorsV173.Clear(); _lastMobilePoseV173.Clear();
            _replayNowV173 = 0; _lastMobileSweepV173 = -1;
            _retiredDyingActorsV173 = 0;
            _lastSweepMsV171 = -1;''','seek and replay reset')
    s=once(s,'''                _lastSummaryIndex = index;
                Console.WriteLine($"RPV lifecycle v171:''',
'''                _lastSummaryIndex = index;
                Console.WriteLine($"RPV v173 death cleanup: {_retiredDyingActorsV173} temporary 0xAF death sprites retired on replay clock");
                Console.WriteLine($"RPV lifecycle v171:''','retirement diagnostics')
    return s


def patch_describe(s):
    anchor='''            if (!Active || !world.Items.TryGetValue(serial, out var item) || item.IsDestroyed) return false;
            string text;'''
    return once(s,anchor,'''            if (!Active || !world.Items.TryGetValue(serial, out var item) || item.IsDestroyed) return false;
            // A plain corpse has no meaningful jewelry/armor-like item stats.
            // Consume accidental delayed single-clicks silently, without a
            // [Replay] corpse message or a network property request.
            if (item.IsCorpse || item.Graphic == 0x2006) return true;
            string text;''','corpse labels disabled')


def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client'
    target=root/'Game/OfflineReplay/OfflineNativePacketsV164.cs'
    native=patch_native(target.read_text(encoding='utf-8-sig'))
    target.write_text(native,encoding='utf-8',newline='\n')
    return {'death_pose_timeout_ms':1500,'temporary_0xAF_only':True,
            'corpse_item_timers_modified':False, 'defiance_view_range':18,
            'stale_view_edge_ms':5000,'recorded_packets_modified':False}
