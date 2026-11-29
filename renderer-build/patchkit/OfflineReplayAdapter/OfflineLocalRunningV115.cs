// Opt-in conditional sprite experiment. Does not mutate Mobile, Steps, or Offset.
using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text.Json;
namespace ClassicUO.Game.OfflineReplay
{
    internal static class OfflineLocalRunningV115
    {
        private readonly record struct Row(long Start,long End,int Index,int Next,long Origin,int X,int Y,int Z,ushort Body,int Direction,bool Run);
        private static Dictionary<uint, List<Row>> _rows;
        private static long _time = -1;
        private static int _applied = -1;
        // Count unique accepted windows, not render calls or unique video frames.
        private static readonly HashSet<int> _matched = new HashSet<int>();
        private static long _sampleCalls;
        private static bool _reportedFirst;
        private static void ReportSummary()
        {
            if (_rows == null) return;
            Console.WriteLine($"LOCAL RUNNING V115 SUMMARY: matched_windows={_matched.Count}; accepted_sample_calls={_sampleCalls}; not a visual fidelity test.");
        }
        public static void Load(string clipSha,long duration)
        {
            Clear();
            if (Environment.GetEnvironmentVariable("CUO_RPV_INFERRED_RUN_SPRITES") != "1") return;
            try
            {
                var path=Environment.GetEnvironmentVariable("CUO_RPV_INFERRED_RUN_TRACK") ?? throw new InvalidDataException("Missing local running hypothesis track");
                if(new FileInfo(path).Length>4*1024*1024) throw new InvalidDataException("Oversized local running hypothesis track");
                var bytes=File.ReadAllBytes(path);
                if(!string.Equals(Convert.ToHexString(SHA256.HashData(bytes)),Environment.GetEnvironmentVariable("CUO_RPV_INFERRED_RUN_SHA256"),StringComparison.OrdinalIgnoreCase))throw new InvalidDataException("Local running track digest mismatch");
                using var document=JsonDocument.Parse(bytes);var root=document.RootElement;
                if(root.GetProperty("schema").GetString()!="offline-rpv-local-terminal-hypothesis/1" || root.GetProperty("provenance").GetString()!="probable_always_run_user_recollection_terminal_preview_100ms_not_historical" || !string.Equals(root.GetProperty("clip_sha256").GetString(),clipSha,StringComparison.OrdinalIgnoreCase) || root.GetProperty("duration_ms").GetInt64()!=duration || root.GetProperty("candidate_period_ms").GetInt32()!=100 || root.GetProperty("always_run_preference").ValueKind!=JsonValueKind.Null || root.GetProperty("recording_sha256").GetString()!="11925606761f94d5f3ee80117ac0f00c686e167c42a9c85d3f6ecd205fec7e68")throw new InvalidDataException("Local running track identity mismatch");
                var result=new Dictionary<uint,List<Row>>();uint player=root.GetProperty("player_serial").GetUInt32();
                foreach(var e in root.GetProperty("rows").EnumerateArray())
                {
                    uint serial=e.GetProperty("serial").GetUInt32();var xyz=e.GetProperty("xyz");
                    var r=new Row(e.GetProperty("start_ms").GetInt64(),e.GetProperty("end_ms").GetInt64(),e.GetProperty("index").GetInt32(),e.GetProperty("next_index").GetInt32(),e.GetProperty("origin_ms").GetInt64(),xyz[0].GetInt32(),xyz[1].GetInt32(),xyz[2].GetInt32(),e.GetProperty("body").GetUInt16(),e.GetProperty("direction").GetInt32(),true);
                    if(player!=523245||serial==0||serial!=player||r.Origin<0||r.Origin>r.Start||r.Start>=r.End||r.End>duration||r.End-r.Start>500||r.Index<0||r.Index>=r.Next||r.Direction<0||r.Direction>7||r.Body!=400)throw new InvalidDataException("Invalid local running hypothesis row");
                    if(!result.TryGetValue(serial,out var rows))result[serial]=rows=new List<Row>();
                    if(rows.Count!=0 && (rows[rows.Count-1].End>r.Start||rows[rows.Count-1].Next>r.Index))throw new InvalidDataException("Overlapping local running hypothesis row");
                    rows.Add(r);
                }
                _rows=result;Console.WriteLine("LOCAL RUNNING HYPOTHESIS: probable setting; 100ms candidate clock; not historical timing; no coordinate change.");
            }
            catch(Exception ex){Clear();Console.WriteLine("Local running hypothesis experiment disabled: "+ex);}
        }
        public static void SetClock(long t,int applied){_time=t;_applied=applied;}
        public static void Clear(){ReportSummary();_rows=null;_time=-1;_applied=-1;_matched.Clear();_sampleCalls=0;_reportedFirst=false;}
        public static void Sample(uint serial,ushort body,int direction,int x,int y,int z,ref byte group,ref byte frame)
        {
            if(!OfflineReplayMode.Enabled||_rows==null||!_rows.TryGetValue(serial,out var rows))return;
            int lo=0,hi=rows.Count;
            while(lo<hi){int mid=lo+(hi-lo)/2;if(rows[mid].Start<=_time)lo=mid+1;else hi=mid;}
            if(lo==0)return;var r=rows[lo-1];
            if(_time>=r.End||_applied<r.Index||_applied>=r.Next||r.Body!=body||r.Direction!=direction||(x,y,z)!=(r.X,r.Y,r.Z))return;
            group=(byte)(r.Run?2:0);frame=(byte)(((_time-r.Origin)/100)%10);
            _sampleCalls++;bool firstForWindow=_matched.Add(r.Index);
            if (!_reportedFirst)
            {
                _reportedFirst=true;
                Console.WriteLine($"LOCAL RUNNING V115 FIRST SAMPLE: time={_time}; packet={r.Index}; group={group}; frame={frame}; xyz={x},{y},{z}");
            }
            if (firstForWindow && _matched.Count % 100 == 0) ReportSummary();
        }
    }
}
