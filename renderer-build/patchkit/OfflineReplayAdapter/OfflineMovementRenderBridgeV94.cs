// Conditional render-space bridge. No clock inference or world mutation.
// Requires the verified XYZ preview and an explicit conditional phase track.
using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text.Json;

namespace ClassicUO.Game.OfflineReplay
{
    internal sealed class OfflineMovementRenderBridgeV94
    {
        internal readonly record struct XYZ(int X,int Y,int Z);
        internal readonly record struct Result(string Status,int OffsetX,int OffsetY,int OffsetZ,int PhaseIndex,int NativeActionIndex);
        private readonly record struct Intent(int Index,long Time,string Action,int? Direction,XYZ? From,XYZ? End);
        private readonly Intent[] _actions;
        private readonly Dictionary<int,int> _byIndex=new();
        private readonly OfflineMovementPhaseTrackV93 _track;
        public long DurationMs => _track.DurationMs;
        private static readonly (int X,int Y)[] Dirs={(0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1)};
        private static XYZ ReadXYZ(JsonElement e) => new(e[0].GetInt32(),e[1].GetInt32(),e[2].GetInt32());
        private static XYZ? OptionalXYZ(JsonElement e) => e.ValueKind==JsonValueKind.Null?null:ReadXYZ(e);
        private static XYZ Project(XYZ a,XYZ b) => new(22*(b.X-a.X-b.Y+a.Y),22*(b.X-a.X+b.Y-a.Y),4*(b.Z-a.Z));
        private static bool EqualHash(string? a,string? b) => string.Equals(a,b,StringComparison.OrdinalIgnoreCase);
        public OfflineMovementRenderBridgeV94(string manifestPath,string phasePath,string expectedPhaseSha256,string expectedManifestSha256,string verifiedPreviewSha256)
        {
            if(new FileInfo(manifestPath).Length>32*1024*1024)throw new InvalidDataException("Manifest too large");
            byte[] bytes=File.ReadAllBytes(manifestPath);
            if(!EqualHash(Convert.ToHexString(SHA256.HashData(bytes)),expectedManifestSha256))throw new InvalidDataException("Manifest digest mismatch");
            using var doc=JsonDocument.Parse(bytes);var root=doc.RootElement;
            if(!EqualHash(root.GetProperty("preview_sha256").GetString(),verifiedPreviewSha256))throw new InvalidDataException("Preview identity mismatch");
            _track=new OfflineMovementPhaseTrackV93(phasePath,expectedPhaseSha256,expectedManifestSha256);
            // Bind recording identity too; same phase bytes were digest checked by the reader.
            byte[] phase=File.ReadAllBytes(phasePath);
            if(!EqualHash(Convert.ToHexString(SHA256.HashData(phase)),expectedPhaseSha256))throw new InvalidDataException("Phase changed on disk");
            using var phaseDoc=JsonDocument.Parse(phase);
            if(!EqualHash(phaseDoc.RootElement.GetProperty("recording_sha256").GetString(),root.GetProperty("recording_sha256").GetString()))throw new InvalidDataException("Recording mismatch");
            var events=root.GetProperty("events");_actions=new Intent[events.GetArrayLength()];int i=0,previous=-2;
            foreach(var e in events.EnumerateArray())
            {
                int id=e.GetProperty("index").GetInt32();string action=e.GetProperty("action").GetString()??"";
                if(id<=previous || (i==0 && (id!=-1 || action!="bootstrap")))throw new InvalidDataException("Invalid action order");
                var d=e.GetProperty("direction");int? direction=d.ValueKind==JsonValueKind.Null?null:d.GetInt32();
                XYZ? a=OptionalXYZ(e.GetProperty("from_xyz")),b=OptionalXYZ(e.GetProperty("endpoint_xyz"));
                if(action=="step")
                {
                    if(a is not XYZ start || b is not XYZ end || direction is not int dir || dir<0 || dir>7 || (end.X-start.X,end.Y-start.Y)!=Dirs[dir])throw new InvalidDataException("Invalid step geometry");
                }
                _actions[i]=new Intent(id,e.GetProperty("time_ms").GetInt64(),action,direction,a,b);_byIndex.Add(id,i);i++;previous=id;
            }
            if(i==0)throw new InvalidDataException("Empty manifest");
        }
        public Result Sample(long replayMs,int lastAppliedPacketIndex,XYZ actual,int direction)
        {
            var pose=_track.Sample(replayMs);int lo=0,hi=_actions.Length;
            while(lo<hi){int mid=lo+(hi-lo)/2;if(_actions[mid].Index<=lastAppliedPacketIndex)lo=mid+1;else hi=mid;}
            int j=lo-1;
            Result R(string status,int x=0,int y=0,int z=0)=>new(status,x,y,z,pose.PacketIndex,j>=0?_actions[j].Index:-2);
            if(j<0 || !_byIndex.TryGetValue(pose.PacketIndex,out int i))return R("action_mismatch");
            if(!pose.Known || _actions[j].Action=="legacy_unresolved")return R("unknown");
            var e=_actions[i];XYZ point=new(pose.X,pose.Y,pose.Z);
            if(e.Time!=pose.PacketTimeMs || direction!=pose.Direction || e.Direction!=pose.Direction)return R("action_mismatch");
            if(e.Action!="step")return pose.Kind==e.Action && j==i && e.End==point && actual==point?R("aligned"):R("action_mismatch");
            XYZ start=e.From!.Value,end=e.End!.Value;
            if(j!=i-1 && j!=i)return R("action_mismatch");
            if(actual!=(j==i-1?start:end))return R("tile_mismatch");
            XYZ off;
            if(pose.Kind=="step_phase")
            {
                var total=Project(start,end);
                if(point!=start || pose.Progress<=0 || pose.Progress>=pose.Divisor || pose.OffsetX!=(long)total.X*pose.Progress/pose.Divisor || pose.OffsetY!=(long)total.Y*pose.Progress/pose.Divisor || pose.ZOffset<Math.Min(0,end.Z-start.Z) || pose.ZOffset>Math.Max(0,end.Z-start.Z))return R("action_mismatch");
                off=new(pose.OffsetX,pose.OffsetY,4*pose.ZOffset);
            }
            else if(pose.Kind=="step_commit" && point==end && pose.OffsetX==0 && pose.OffsetY==0 && pose.ZOffset==0)off=Project(start,end);
            else return R("action_mismatch");
            var basis=Project(start,actual);int x=off.X-basis.X,y=off.Y-basis.Y,z=off.Z-basis.Z;
            return R(x==0&&y==0&&z==0?"aligned":"conditional_offset",x,y,z);
        }
    }
}
