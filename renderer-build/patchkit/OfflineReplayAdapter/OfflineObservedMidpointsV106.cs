// Sparse OBS observations only. No extrapolation, motion queue, or world mutation.
using System;
using System.IO;
using System.Security.Cryptography;
using System.Text.Json;
using Microsoft.Xna.Framework;
namespace ClassicUO.Game.OfflineReplay
{
    internal sealed class OfflineObservedMidpointsV106
    {
        private readonly record struct Row(long Start,long End,int Previous,int Index,int Next,int Facing,int X,int Y,int Z,int TX,int TY,int TZ,int DZ);
        private readonly Row[] _rows;
        public OfflineObservedMidpointsV106(string path,string sha,string clipSha,long duration)
        {
            if (new FileInfo(path).Length > 1024*1024) throw new InvalidDataException("Midpoint track too large");
            var bytes=File.ReadAllBytes(path);
            if (!string.Equals(Convert.ToHexString(SHA256.HashData(bytes)),sha,StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException("Midpoint checksum mismatch");
            using var doc=JsonDocument.Parse(bytes); var root=doc.RootElement;
            if(root.GetProperty("schema").GetString()!="offline-rpv-observed-midpoints/1" || root.GetProperty("provenance").GetString()!="sparse_video_observations_estimated_clock_not_historical_schedule" || !string.Equals(root.GetProperty("clip_sha256").GetString(),clipSha,StringComparison.OrdinalIgnoreCase) || root.GetProperty("duration_ms").GetInt64()!=duration) throw new InvalidDataException("Midpoint track identity mismatch");
            var rows=root.GetProperty("rows");_rows=new Row[rows.GetArrayLength()];int i=0;long last=-1;
            (int X,int Y)[] dirs={(0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1)};
            foreach(var e in rows.EnumerateArray())
            {
                var a=e.GetProperty("from_xyz");var b=e.GetProperty("to_xyz");
                var r=new Row(e.GetProperty("start_ms").GetInt64(),e.GetProperty("end_ms").GetInt64(),e.GetProperty("previous_index").GetInt32(),e.GetProperty("index").GetInt32(),e.GetProperty("next_index").GetInt32(),e.GetProperty("direction").GetInt32(),a[0].GetInt32(),a[1].GetInt32(),a[2].GetInt32(),b[0].GetInt32(),b[1].GetInt32(),b[2].GetInt32(),e.GetProperty("z_offset").GetInt32());
                if(r.Start<=last || r.Start>=r.End || r.End>duration || r.Previous>=r.Index || r.Index>=r.Next || r.Facing<0 || r.Facing>7 || (r.TX-r.X,r.TY-r.Y)!=dirs[r.Facing] || r.DZ<Math.Min(0,r.TZ-r.Z) || r.DZ>Math.Max(0,r.TZ-r.Z) || r.Start<e.GetProperty("observed_first_ms").GetDouble() || r.End>e.GetProperty("observed_last_ms").GetDouble() || e.GetProperty("samples").GetInt32()<2)throw new InvalidDataException("Invalid observed midpoint");
                _rows[i++]=r;last=r.End;
            }
        }
        public Vector3 Sample(long t,int applied,int x,int y,int z,int face)
        {
            foreach(var r in _rows)
            {
                if(t<r.Start)break;
                if(t>r.End || applied<r.Previous || applied>=r.Next || face!=r.Facing)continue;
                bool before=applied<r.Index;
                if((x,y,z)!=(before?(r.X,r.Y,r.Z):(r.TX,r.TY,r.TZ)))return Vector3.Zero;
                return new Vector3(11*(r.TX-r.X-r.TY+r.Y)-22*(x-r.X-y+r.Y),11*(r.TX-r.X+r.TY-r.Y)-22*(x-r.X+y-r.Y),4*(r.DZ-z+r.Z));
            }
            return Vector3.Zero;
        }
    }
}
