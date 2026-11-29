// Recorded mounted and on-foot mode selection. No position, queue, offset or frame-clock changes.
// Local gait is conditional fast-cadence evidence, not a recovered run flag.
using System;
using System.Collections.Generic;
using System.Text.Json;
using ClassicUO.Game.Data;
using ClassicUO.Game.GameObjects;
namespace ClassicUO.Game.OfflineReplay
{
    internal static class OfflineMountedLocomotionV136
    {
        private readonly record struct Window(int Index,int Next,long Start,long End,int X,int Y,int Direction,ushort Body,uint MountSerial,ushort MountArt,bool Run);
        private static readonly Dictionary<uint,Window> Windows = new();
        private static long _clock = -1;
        private static int _cursor = -1;
        public static void Reset(){Windows.Clear(); _clock=-1; _cursor=-1;}
        public static void SetClock(long time,int cursor){_clock=time; _cursor=cursor;}
        public static void Apply(JsonElement delta, uint playerSerial)
        {
            if (!OfflineReplayMode.Enabled) return;
            int index=delta.GetProperty("index").GetInt32(); long time=delta.GetProperty("time_ms").GetInt64();
            foreach(var id in delta.GetProperty("mobiles_remove").EnumerateArray()) Windows.Remove(id.GetUInt32());
            bool generic = delta.TryGetProperty("replay_gait", out var rows);
            if (!generic && Environment.GetEnvironmentVariable("CUO_RPV_GENERIC") == "1") return;
            if (!generic && !delta.TryGetProperty("mounted_locomotion",out rows)) return;
            foreach(var row in rows.EnumerateArray())
            {
                uint serial=row.GetProperty("serial").GetUInt32(); var xy=row.GetProperty("xy");
                var w=new Window(row.GetProperty("index").GetInt32(),row.GetProperty("next_index").GetInt32(),row.GetProperty("start_ms").GetInt64(),row.GetProperty("end_ms").GetInt64(),xy[0].GetInt32(),xy[1].GetInt32(),row.GetProperty("direction").GetInt32(),row.GetProperty("body").GetUInt16(),row.GetProperty("mount_serial").GetUInt32(),row.GetProperty("mount_art").GetUInt16(),row.GetProperty("run").GetBoolean());
                string provenance=row.GetProperty("provenance").GetString();
                int op=delta.GetProperty("packet_id").GetInt32();
                if(serial==0 || w.Index!=index || w.Start!=time || w.Next<=index || w.End<=time || w.End-time>500 || w.Direction<0 || w.Direction>7 || (w.Body!=400&&w.Body!=401) || w.X<0 || w.X>65535 || w.Y<0 || w.Y>65535 || (!generic && w.MountSerial==0) || w.MountArt==0x3E96) continue;
                if(serial==playerSerial)
                {
                    if(op!=0x97 || (generic ? provenance!="local_cadence_hypothesis" : (provenance!="local_fast_cadence_hypothesis" || !w.Run))) continue;
                }
                else if(op!=0x77 || provenance!="remote_recorded_mode") continue;
                Windows[serial]=w;
            }
        }
        public static bool TryMode(Mobile mobile, out bool run)
        {
            run=false;
            if(!OfflineReplayMode.Enabled || mobile.IsDestroyed || mobile.IsDead || mobile.AnimationFromServer || !Windows.TryGetValue(mobile.Serial,out var w)) return false;
            var mount=mobile.FindItemByLayer(Layer.Mount);
            if((w.MountSerial==0 ? mobile.IsMounted || mount!=null : !mobile.IsMounted || mount==null || mount.IsDestroyed || mount.Serial!=w.MountSerial || mount.Graphic!=w.MountArt) || _clock<w.Start || _clock>=w.End || _cursor<w.Index || _cursor>=w.Next || mobile.Graphic!=w.Body || ((int)mobile.Direction&7)!=w.Direction || mobile.X!=w.X || mobile.Y!=w.Y) return false;
            run=w.Run;return true;
        }
    }
}
