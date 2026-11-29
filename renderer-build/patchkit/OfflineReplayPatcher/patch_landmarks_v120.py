"""Cumulative v119 plus scoped landmark candidates and party message hue."""
from patch_native_inventory_v119 import apply as base_apply
from patch_presentation_v109 import once,sha,ADAPTER

def patch_importer(s):
    s=once(s,'            if (packetId == 0x97) ApplyForcedStep(delta.GetProperty("forced_direction").GetByte(), t);','''            // Only bounded, checksum-scoped candidates. All recorded absolute packets retain authority.
            bool landmarkApplied = false;
            if (delta.TryGetProperty("forced_direction", out var landmarkDirection) &&
                (packetId == 0x97 || (packetId == 0x20 && delta.TryGetProperty("recorded_packet_id", out var recordedId) && recordedId.GetInt32() == 0x97)))
                landmarkApplied = OfflineLandmarksV120.TryApply(_world, delta.GetProperty("index").GetInt32(), t, packetId, landmarkDirection.GetByte() & 7);
            if (packetId == 0x97 && !landmarkApplied) ApplyForcedStep(delta.GetProperty("forced_direction").GetByte(), t);''')
    return once(s,'                ushort hue = m.GetProperty("hue").GetUInt16();','''                ushort hue = m.GetProperty("hue").GetUInt16();
                // Razor stores these explicit Party messages as system text; follow the viewer's ally hue.
                if (OfflineLegacyStatusV116.Active && serial == uint.MaxValue && name == "Party" && m.GetProperty("type").GetByte() == 1)
                    hue = ProfileManager.CurrentProfile.FriendHue;''')

def apply(fork):
    report=base_apply(fork);dest=fork/'src/ClassicUO.Client/Game/OfflineReplay';p=dest/'OfflineBootstrapWorldImporter.cs';p.write_text(patch_importer(p.read_text(encoding='utf-8-sig')),encoding='utf-8',newline='\n');report['importer_sha256']=sha(p)
    p=dest/'OfflineLandmarksV120.cs';p.write_bytes((ADAPTER/p.name).read_bytes());report['landmark_source_sha256']=sha(p);return report
