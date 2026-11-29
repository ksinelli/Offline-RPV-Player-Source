// Opt-in sprite-only preview: actual rendered step must have moved one tile.
// Unknown historical mode/timing; no position, flags, asset, or queue mutations.
using System;
using System.Collections.Generic;
using ClassicUO.Game.Data;
using ClassicUO.Game.GameObjects;
namespace ClassicUO.Game.OfflineReplay
{
    internal static class OfflineGhostRunningV116
    {
        private readonly record struct Window(int Next,long Start,long End,int Dir);
        private static readonly Dictionary<int,Window> Windows = new()
        {
            [11527] = new(11533, 210719, 210790, 2),
            [11533] = new(11560, 210790, 210998, 2),
            [12085] = new(12093, 214163, 214294, 6),
            [12093] = new(12102, 214294, 214481, 6),
            [12102] = new(12114, 214481, 214683, 6),
            [12114] = new(12130, 214683, 214771, 7),
            [12130] = new(12141, 214771, 214953, 7),
            [12141] = new(12148, 214953, 215078, 6),
            [12148] = new(12162, 215078, 215250, 6),
            [12162] = new(12171, 215250, 215377, 0),
            [12503] = new(12508, 218522, 218558, 4),
            [12508] = new(12522, 218558, 218854, 4),
            [12522] = new(12530, 218854, 218983, 2),
            [12568] = new(12583, 219808, 220254, 4),
            [12583] = new(12588, 220254, 220372, 2),
            [12588] = new(12608, 220372, 220696, 2),
            [16563] = new(16567, 313317, 313444, 5),
            [16567] = new(16572, 313444, 313653, 5),
            [16600] = new(16607, 314684, 314848, 0),
            [16607] = new(16617, 314848, 315064, 0),
            [16617] = new(16625, 315064, 315445, 0),
            [16720] = new(16723, 315882, 315975, 1),
            [16723] = new(16732, 315975, 316165, 1),
            [16732] = new(16757, 316165, 316264, 2),
            [16757] = new(16764, 316264, 316466, 2),
            [16764] = new(16772, 316466, 316660, 2),
            [16772] = new(16785, 316660, 316867, 2),
            [16785] = new(16788, 316867, 316986, 0),
            [16788] = new(16793, 316986, 317163, 0),
            [16793] = new(16796, 317163, 317346, 0),
            [16796] = new(16801, 317346, 317473, 6),
            [16957] = new(16970, 322148, 322262, 2),
            [16970] = new(16986, 322262, 322480, 2),
            [29414] = new(29423, 582705, 582921, 0),
            [29423] = new(29430, 582921, 583129, 0),
            [42859] = new(42868, 854316, 854470, 6),
            [42868] = new(42882, 854470, 854689, 6),
            [42882] = new(42901, 854689, 854935, 6),
            [42901] = new(42905, 854935, 855120, 6),
            [42905] = new(42912, 855120, 855477, 6),
            [43124] = new(43126, 858334, 858456, 3),
            [43126] = new(43133, 858456, 858587, 3),
            [43133] = new(43138, 858587, 858811, 3),
            [43138] = new(43154, 858811, 858970, 3),
            [43154] = new(43161, 858970, 859186, 3),
            [43161] = new(43168, 859186, 859398, 3),
            [43168] = new(43170, 859398, 859579, 3),
            [43170] = new(43172, 859579, 859706, 2),
            [43172] = new(43174, 859706, 859867, 2),
            [43174] = new(43176, 859867, 859994, 3),
            [43176] = new(43190, 859994, 860183, 3),
            [43190] = new(43197, 860183, 860387, 3),
            [43197] = new(43203, 860387, 860599, 3),
            [43203] = new(43207, 860599, 860780, 3),
            [43207] = new(43210, 860780, 860995, 3),
            [43210] = new(43211, 860995, 861165, 3),
            [43211] = new(43213, 861165, 861293, 4),
            [43213] = new(43225, 861293, 861548, 4),
            [43225] = new(43226, 861548, 861680, 4),
            [43226] = new(43228, 861680, 861884, 4),
            [43228] = new(43231, 861884, 862098, 4),
            [43231] = new(43234, 862098, 862209, 2),
            [43234] = new(43235, 862209, 862386, 2),
            [43235] = new(43239, 862386, 862572, 2),
            [43239] = new(43243, 862572, 862793, 2),
            [43243] = new(43249, 862793, 862989, 2),
            [43249] = new(43252, 862989, 863203, 2),
            [43252] = new(43253, 863203, 863359, 3),
            [43253] = new(43256, 863359, 863486, 3),
            [43256] = new(43261, 863486, 863680, 3),
        };
        private static bool Enabled => OfflineLegacyStatusV116.Active && Environment.GetEnvironmentVariable("CUO_RPV_INFERRED_RUN_SPRITES") == "1";
        private static (int X,int Y,int Z,ushort Body) _before;
        private static (int X,int Y,int Z) _position;
        private static Window _window;
        private static int _index=-1, _cursor=-1;
        private static long _clock=-1, _origin;
        private static readonly int[] DX={0,1,1,1,0,-1,-1,-1}, DY={-1,-1,0,1,1,1,0,-1};
        private static readonly HashSet<int> Matched=new();
        public static void Reset(){_index=-1;_cursor=-1;_clock=-1;_origin=0;Matched.Clear();}
        public static void Before(Mobile p){if(Enabled) _before=(p.X,p.Y,p.Z,p.Graphic);}
        public static void After(Mobile p,int index)
        {
            if(!Enabled)return;
            int prior=_index;var previous=_window;
            if(_index>=0 && index>=_window.Next)_index=-1;
            if(!Windows.TryGetValue(index,out var w))return;
            _index=-1;
            if(_before.Body!=402||p.Graphic!=402||((int)p.Direction&7)!=w.Dir||p.X-_before.X!=DX[w.Dir]||p.Y-_before.Y!=DY[w.Dir]||p.FindItemByLayer((Layer)22)?.Graphic!=8270) return;
            _origin=prior>=0&&previous.Next==index&&previous.End==w.Start&&previous.Dir==w.Dir?_origin:w.Start;
            _position=(p.X,p.Y,p.Z);_window=w;_index=index;
        }
        public static void SetClock(long t,int cursor){_clock=t;_cursor=cursor;}
        public static void Sample(uint serial,ushort body,int direction,int x,int y,int z,ref byte group,ref byte frame)
        {
            if(!Enabled||serial!=523245||body!=402||_index<0||_cursor<_index||_cursor>=_window.Next||_clock<_window.Start||_clock>=_window.End||direction!=_window.Dir||(x,y,z)!=_position)return;
            group=2;frame=(byte)(((_clock-_origin)/100)%10);
            if(Matched.Add(_index))Console.WriteLine($"GHOST RUNNING V116 SAMPLE: packet={_index}; time={_clock}; group={group}; frame={frame}; xyz={x},{y},{z}");
        }
    }
}
