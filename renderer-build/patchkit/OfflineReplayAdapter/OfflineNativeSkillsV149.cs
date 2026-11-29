// Populate original native skill/stat models exclusively from recorded data.
using System;
using System.Collections.Generic;
using System.Text.Json;
using ClassicUO.Game.Data;
using ClassicUO.Game.Managers;
using ClassicUO.Game.UI.Gumps;
namespace ClassicUO.Game.OfflineReplay
{
    internal static class OfflineSkillsV148
    {
        private static readonly HashSet<int> Recorded = new();
        internal static bool Known(int id) => Recorded.Contains(id);
        internal static void LoadSnapshot(World world)
        {
            if (!OfflineReplayMode.Enabled || world.Player == null) return;
            Recorded.Clear();
            string stats = Environment.GetEnvironmentVariable("CUO_RPV_INITIAL_STATS") ?? "{}";
            using (var doc = JsonDocument.Parse(stats))
            {
                var row = doc.RootElement;
                if (row.TryGetProperty("strength", out var str)) world.Player.Strength = str.GetUInt16();
                if (row.TryGetProperty("dexterity", out var dex)) world.Player.Dexterity = dex.GetUInt16();
                if (row.TryGetProperty("intelligence", out var intel)) world.Player.Intelligence = intel.GetUInt16();
            }
            string raw = Environment.GetEnvironmentVariable("CUO_RPV_INITIAL_SKILLS") ?? "[]";
            if (raw.Length > 12000) return;
            using var skillsDoc = JsonDocument.Parse(raw);
            var rows = skillsDoc.RootElement;
            if (rows.ValueKind != JsonValueKind.Array || rows.GetArrayLength() > 100) return;
            foreach (var row in rows.EnumerateArray())
            {
                int id = row.GetProperty("id").GetInt32();
                byte l = row.GetProperty("lock").GetByte();
                if (id < 0 || id >= world.Player.Skills.Length || l > 2) continue;
                var skill = world.Player.Skills[id];
                if (skill == null) continue;
                skill.BaseFixed = row.GetProperty("base").GetUInt16();
                skill.ValueFixed = row.GetProperty("value").GetUInt16();
                skill.CapFixed = row.GetProperty("cap").GetUInt16();
                skill.Lock = (Lock)l;
                Recorded.Add(id);
            }
            var g = UIManager.GetGump<StandardSkillsGump>();
            if (g != null) foreach (int id in Recorded) g.Update(id);
        }
        internal static void ApplyStats(World world, JsonElement delta)
        {
            if (!OfflineReplayMode.Enabled || world.Player == null || !delta.TryGetProperty("recorded_status", out var row) || row.GetProperty("serial").GetUInt32() != world.Player.Serial) return;
            if (!row.TryGetProperty("strength", out var str)) return;
            world.Player.Strength = str.GetUInt16();
            world.Player.Dexterity = row.GetProperty("dexterity").GetUInt16();
            world.Player.Intelligence = row.GetProperty("intelligence").GetUInt16();
        }
        public static void Open(World world)
        {
            if (!OfflineReplayMode.Enabled || world.Player == null) return;
            if (Recorded.Count == 0) { GameActions.Print(world, "No recorded starting skills for these assets."); return; }
            var g = UIManager.GetGump<StandardSkillsGump>();
            if (g == null) { g = new StandardSkillsGump(world) { X = 100, Y = 100 }; UIManager.Add(g); }
            g.IsMinimized = false;
            g.SetInScreen(); g.BringOnTop();
        }
    }
}
