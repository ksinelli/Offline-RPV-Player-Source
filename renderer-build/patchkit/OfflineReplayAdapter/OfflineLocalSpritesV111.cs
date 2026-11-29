// Opt-in sparse observed local sprite experiment. Does not mutate Mobile, Steps, or Offset.
using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text.Json;
namespace ClassicUO.Game.OfflineReplay
{
    internal static class OfflineLocalSpritesV111
    {
        private readonly record struct Row(long Start,long End,int Index,int Next,int X,int Y,int Z,ushort Body,int Direction,int Group,int Frame);
        private static Dictionary<uint, List<Row>> _rows;
        private static long _time = -1;
        private static int _applied = -1;
        public static void Load(string clipSha,long duration)
        {
            Clear();
            if (Environment.GetEnvironmentVariable("CUO_RPV_LOCAL_SPRITES") != "1") return;
            try
            {
                var path=Environment.GetEnvironmentVariable("CUO_RPV_LOCAL_TRACK") ?? throw new InvalidDataException("Missing local track");
                if(new FileInfo(path).Length>4*1024*1024) throw new InvalidDataException("Oversized local track");
                var bytes=File.ReadAllBytes(path);
                if(!string.Equals(Convert.ToHexString(SHA256.HashData(bytes)),Environment.GetEnvironmentVariable("CUO_RPV_LOCAL_SHA256"),StringComparison.OrdinalIgnoreCase))throw new InvalidDataException("Local track digest mismatch");
                using var document=JsonDocument.Parse(bytes);var root=document.RootElement;
                if(root.GetProperty("schema").GetString()!="offline-rpv-local-observed-sprites/1" || root.GetProperty("provenance").GetString()!="sparse_robe_observations_estimated_clock_not_historical_schedule" || !string.Equals(root.GetProperty("clip_sha256").GetString(),clipSha,StringComparison.OrdinalIgnoreCase) || root.GetProperty("duration_ms").GetInt64()!=duration)throw new InvalidDataException("Local track identity mismatch");
                var result=new Dictionary<uint,List<Row>>();uint player=root.GetProperty("player_serial").GetUInt32();
                foreach(var e in root.GetProperty("rows").EnumerateArray())
                {
                    uint serial=e.GetProperty("serial").GetUInt32();var xyz=e.GetProperty("xyz");
                    var r=new Row(e.GetProperty("start_ms").GetInt64(),e.GetProperty("end_ms").GetInt64(),e.GetProperty("index").GetInt32(),e.GetProperty("next_index").GetInt32(),xyz[0].GetInt32(),xyz[1].GetInt32(),xyz[2].GetInt32(),e.GetProperty("body").GetUInt16(),e.GetProperty("direction").GetInt32(),e.GetProperty("group").GetInt32(),e.GetProperty("frame").GetInt32());
                    if(serial==0||serial!=player||r.Start<0||r.Start>=r.End||r.End>duration||r.End-r.Start>55||r.Index<0||r.Index>=r.Next||r.Direction<0||r.Direction>7||r.Body!=400||r.Group!=2||r.Frame<0||r.Frame>=10)throw new InvalidDataException("Invalid local row");
                    if(!result.TryGetValue(serial,out var rows))result[serial]=rows=new List<Row>();
                    if(rows.Count!=0 && (rows[rows.Count-1].End>r.Start||rows[rows.Count-1].Index>r.Index))throw new InvalidDataException("Overlapping local row");
                    rows.Add(r);
                }
                _rows=result;Console.WriteLine("LOCAL OBSERVED SPRITE EXPERIMENT: sparse robe matches; estimated clock; no coordinate change.");
            }
            catch(Exception ex){Clear();Console.WriteLine("Local sprite experiment disabled: "+ex);}
        }
        public static void SetClock(long t,int applied){_time=t;_applied=applied;}
        public static void Clear(){_rows=null;_time=-1;_applied=-1;}
        public static void Sample(uint serial,ushort body,int direction,int x,int y,int z,ref byte group,ref byte frame)
        {
            if(!OfflineReplayMode.Enabled||_rows==null||!_rows.TryGetValue(serial,out var rows))return;
            int lo=0,hi=rows.Count;
            while(lo<hi){int mid=lo+(hi-lo)/2;if(rows[mid].Start<=_time)lo=mid+1;else hi=mid;}
            if(lo==0)return;var r=rows[lo-1];
            if(_time>=r.End||_applied<r.Index||_applied>=r.Next||r.Body!=body||r.Direction!=direction||(x,y,z)!=(r.X,r.Y,r.Z))return;
            group=(byte)r.Group;frame=(byte)r.Frame;
        }
    }
}
