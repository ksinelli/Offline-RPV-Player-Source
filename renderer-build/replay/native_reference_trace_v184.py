"""Read-only dual-state trace: source-derived Razor XY vs existing v181 renderer."""
from pathlib import Path

def once(s,a,b):
    if s.count(a)!=1: raise ValueError('v184 anchor not unique: '+a[:100])
    return s.replace(a,b,1)

METHOD=r'''        // v184 reference comparison. Shadow XY is a source-derived model, not
        // a captured client pose. No generated packets are dispatched.
        private int _referenceEpochV184, _shadowXV184, _shadowYV184, _shadowDirV184;
        private bool _shadowReadyV184;
        private static readonly int[] ShadowDxV184 = {0,1,1,1,0,-1,-1,-1};
        private static readonly int[] ShadowDyV184 = {-1,-1,0,1,1,1,0,-1};
        private static bool ReferenceEnabledV184 => Environment.GetEnvironmentVariable("CUO_RPV_REFERENCE_TRACE_V184") == "1";
        private string ClientPoseV184()
        {
            var p = _world.Player;
            return $"{p.X},{p.Y},{p.Z},{(int)p.Direction},{p.Steps.Count},{(p.IsRunning?1:0)}";
        }
        private bool TraceBeforeV184(byte[] packet, long time, int index)
        {
            if (!ReferenceEnabledV184 || time > 35000 || _world.Player == null || _world.Player.IsDestroyed) return false;
            var p = _world.Player;
            if (!_shadowReadyV184)
            {
                _shadowXV184 = p.X; _shadowYV184 = p.Y; _shadowDirV184 = (int)p.Direction;
                _shadowReadyV184 = true;
                Console.WriteLine($"RPV REF184 INIT epoch={_referenceEpochV184} index={index} t={time} client={ClientPoseV184()}");
            }
            int op = packet[0];
            bool move = op == 0x97 && packet.Length == 2;
            int serialOffset = op == 0x78 ? 3 : 1;
            bool anchor = (op == 0x20 && packet.Length == 19 || op == 0x77 && packet.Length == 17 || op == 0x78 && packet.Length >= 16)
                && BinaryPrimitives.ReadUInt32BigEndian(packet.AsSpan(serialOffset,4)) == (uint)p.Serial;
            bool map = op == 0x76 && packet.Length >= 6;
            if (!move && !anchor && !map) return false;
            string pre = $"{_shadowXV184},{_shadowYV184},{_shadowDirV184}";
            if (move)
            {
                int d = packet[1] & 7;
                if (d == (_shadowDirV184 & 7)) { _shadowXV184 += ShadowDxV184[d]; _shadowYV184 += ShadowDyV184[d]; }
                _shadowDirV184 = packet[1];
            }
            else
            {
                int xo = op == 0x20 ? 11 : op == 0x77 ? 7 : op == 0x78 ? 9 : 1;
                int directionOffset = op == 0x20 ? 17 : op == 0x77 ? 12 : 14;
                _shadowXV184 = BinaryPrimitives.ReadUInt16BigEndian(packet.AsSpan(xo,2));
                _shadowYV184 = BinaryPrimitives.ReadUInt16BigEndian(packet.AsSpan(xo+2,2));
                if (!map) _shadowDirV184 = packet[directionOffset];
            }
            Console.WriteLine($"RPV REF184 BEFORE epoch={_referenceEpochV184} index={index} t={time} op={op:X2} shadow_pre={pre} shadow_post={_shadowXV184},{_shadowYV184},{_shadowDirV184} client={ClientPoseV184()} direction={(move?packet[1]:-1)}");
            return true;
        }
        private void TraceAfterV184(bool trace, long time, int index, byte op)
        {
            if (trace && _world.Player != null && !_world.Player.IsDestroyed)
                Console.WriteLine($"RPV REF184 AFTER epoch={_referenceEpochV184} index={index} t={time} op={op:X2} client={ClientPoseV184()}");
        }

'''

def patch_packets(s):
    if "TraceBeforeV184(" in s: raise ValueError("v184 trace already installed")
    s=once(s,'        public void Reset()\n',METHOD+'        public void Reset()\n')
    s=once(s,'            _next = -1; _handled = _ignored = _offlineLocalDirections = 0;', '            _referenceEpochV184++; _shadowReadyV184 = false;\n            _next = -1; _handled = _ignored = _offlineLocalDirections = 0;')
    s=once(s,'            int beforeEquipment = record.Packet[0] == 0x78 ? PlayerEquipmentCount() : -1;', '            bool referenceTraceV184 = TraceBeforeV184(record.Packet, time, index);\n            int beforeEquipment = record.Packet[0] == 0x78 ? PlayerEquipmentCount() : -1;')
    s=once(s,'            if (beforeEquipment >= 0)', '            TraceAfterV184(referenceTraceV184, time, index, record.Packet[0]);\n            if (beforeEquipment >= 0)')
    return s

def apply(fork):
    p=Path(fork)/'src/ClassicUO.Client/Game/OfflineReplay/OfflineNativePacketsV164.cs'
    p.write_text(patch_packets(p.read_text(encoding='utf-8-sig')),encoding='utf-8')
    return {'read_only_shadow_xy_and_client_queue_trace':True,'window_ms':35000,'native_movement_unchanged':True}
