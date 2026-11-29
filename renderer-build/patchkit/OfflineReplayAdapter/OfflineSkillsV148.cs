// Read-only starting skill snapshot. No server requests, no changes to skill locks.
using System;
using System.Text.Json;
using ClassicUO.Game.UI.Gumps;
using ClassicUO.Game.UI.Controls;
using ClassicUO.Game.Managers;
using ClassicUO.Game.Data;
using ClassicUO.Assets;
using ClassicUO.Utility;
namespace ClassicUO.Game.OfflineReplay
{
    internal sealed class OfflineSkillsV148 : Gump
    {
        private static readonly string[] Names = { "Alchemy", "Anatomy", "Animal Lore", "Item Identification", "Arms Lore", "Parrying", "Begging", "Blacksmithy", "Bowcraft", "Peacemaking", "Camping", "Carpentry", "Cartography", "Cooking", "Detect Hidden", "Discordance", "Evaluating Intelligence", "Healing", "Fishing", "Forensic Evaluation", "Herding", "Hiding", "Provocation", "Inscription", "Lockpicking", "Magery", "Resisting Spells", "Tactics", "Snooping", "Musicianship", "Poisoning", "Archery", "Spirit Speak", "Stealing", "Tailoring", "Animal Taming", "Taste Identification", "Tinkering", "Tracking", "Veterinary", "Swordsmanship", "Mace Fighting", "Fencing", "Wrestling", "Lumberjacking", "Mining", "Meditation", "Stealth", "Remove Trap", "Necromancy", "Focus", "Chivalry", "Bushido", "Ninjitsu", "Spellweaving" };
        public static void Open(World world)
        {
            if (!OfflineReplayMode.Enabled) return;
            string raw = Environment.GetEnvironmentVariable("CUO_RPV_INITIAL_SKILLS") ?? "[]";
            if (raw.Length > 12000) return;
            using var doc = JsonDocument.Parse(raw);
            var rows = doc.RootElement;
            if (rows.ValueKind != JsonValueKind.Array || rows.GetArrayLength() == 0 || rows.GetArrayLength() > 100)
            { GameActions.Print(world, "No starting skill data recorded."); return; }
            UIManager.GetGump<OfflineSkillsV148>()?.Dispose();
            var gump = new OfflineSkillsV148(world, rows) { X = 30, Y = 30 };
            UIManager.Add(gump); gump.SetInScreen(); gump.BringOnTop();
        }
        private void Text(string text, int x, int y, ushort hue = 0x0035)
        {
            var label = new Label(text, true, hue, 290, font: 1, style: FontStyle.BlackBorder) { X = x, Y = y };
            label.AcceptMouseInput = false; Add(label);
        }
        private OfflineSkillsV148(World world, JsonElement rows) : base(world, 0, 0)
        {
            CanMove = true; CanCloseWithRightClick = true; AcceptMouseInput = true;
            int count = rows.GetArrayLength(), half = (count + 1) / 2;
            Width = 760; Height = 90 + 17 * half; WantUpdateSize = false;
            Add(new ResizePic(0x0A28) { X = 0, Y = 0, Width = this.Width, Height = this.Height });
            Text("Recorded skills — at start of recording", 15, 10);
            Text("Name                         Base / Value / Cap   Lock", 15, 36);
            Text("Name                         Base / Value / Cap   Lock", 385, 36);
            int index = 0, total = 0;
            foreach (var row in rows.EnumerateArray())
            {
                int id = row.GetProperty("id").GetInt32(); int b = row.GetProperty("base").GetInt32();
                int v = row.GetProperty("value").GetInt32(), c = row.GetProperty("cap").GetInt32(), l = row.GetProperty("lock").GetInt32();
                string name = id >= 0 && id < Names.Length ? Names[id] : $"Skill #{id}";
                string state = l == 0 ? "Up" : l == 1 ? "Down" : l == 2 ? "Lock" : "?";
                int x = index < half ? 15 : 385, y = 54 + index % half * 17;
                Text(name, x, y); Text($"{b/10.0:F1}/{v/10.0:F1}/{c/10.0:F1} {state}", x+178, y);
                total += b; index++;
            }
            Text($"Total base: {total/10.0:F1}  |  Read-only", 15, Height-26);
        }
    }
}
