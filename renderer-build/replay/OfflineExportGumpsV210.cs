using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using System.Xml;
using ClassicUO.Configuration;
using ClassicUO.Game.GameObjects;
using ClassicUO.Game.Managers;
using ClassicUO.Game.UI.Gumps;

namespace ClassicUO.Game.OfflineReplay
{
    // A layout is presentation only. Never transport mobile stats, item contents,
    // journal messages, or a live world object into the isolated renderer.
    internal static class OfflineExportGumpsV210
    {
        private sealed class Entry
        {
            public string Kind;
            public uint Serial;
            public int X, Y, Height;
            public bool Minimized, Attempted;
            public Gump Last;
        }
        private static List<Entry> _entries;
        private static long _start;
        private static string Kind(Gump g)
        {
            if (g is MiniMapGump) return "map";
            if (g is JournalGump) return "journal";
            if (g is StandardSkillsGump) return "skills";
            if (g is HealthBarGumpCustom) return "customhealth";
            if (g is HealthBarGump) return "health";
            if (g is PaperDollGump) return "paperdoll";
            if (g is ContainerGump) return "container";
            if (g is StatusGumpOld) return "statusold";
            if (g is StatusGumpModern) return "statusmodern";
            return null;
        }
        private static bool Singleton(string kind) => kind == "map" || kind == "journal" || kind == "skills" || kind == "statusold" || kind == "statusmodern";
        private static bool Persistent(string kind) => Singleton(kind) || kind == "health" || kind == "customhealth";
        private static uint Key(Gump g, string kind) => Singleton(kind) ? 0u : g.LocalSerial;

        public static string Capture()
        {
            var result = new StringBuilder("\nGUMPS210");
            var seen = new HashSet<(string, uint)>();
            foreach (Gump g in UIManager.Gumps)
            {
                if (g.IsDisposed || !g.IsVisible) continue;
                string kind = Kind(g);
                if (kind == null) continue;
                uint serial = Key(g, kind);
                if ((!Singleton(kind) && serial == 0) || !seen.Add((kind, serial))) continue;
                if (seen.Count > 128) throw new InvalidDataException("Too many export gumps");
                int height = 0;
                bool minimized = false;
                if (kind == "map" || kind == "journal" || kind == "skills")
                {
                    // Read only the native presentation attributes, not arbitrary XML.
                    using var buffer = new StringWriter(CultureInfo.InvariantCulture);
                    using (var writer = new XmlTextWriter(buffer))
                    {
                        writer.WriteStartElement("gump");
                        g.Save(writer);
                        writer.WriteEndElement();
                        writer.Flush();
                        var xml = new XmlDocument();
                        xml.LoadXml(buffer.ToString());
                        var element = xml.DocumentElement;
                        int.TryParse(element.GetAttribute("height"), NumberStyles.Integer, CultureInfo.InvariantCulture, out height);
                        bool.TryParse(element.GetAttribute("isminimized"), out minimized);
                    }
                }
                else if (g is PaperDollGump paper) minimized = paper.IsMinimized;
                else if (g is ContainerGump container) minimized = container.IsMinimized;
                result.Append(FormattableString.Invariant($"\n{kind},{serial},{g.X},{g.Y},{height},{(minimized ? 1 : 0)}"));
            }
            return result.ToString();
        }

        public static void Initialize(World world)
        {
            string path = Environment.GetEnvironmentVariable("CUO_RPV_EXPORT_GUMPS_V210");
            if (string.IsNullOrEmpty(path)) return; // Main menu: retain ordinary default layout.
            string[] lines = File.ReadAllLines(path);
            if (lines.Length == 0 || lines[0] != "GUMPS210" || lines.Length > 129)
                throw new InvalidDataException("Invalid gump layout");
            _start = long.Parse(Environment.GetEnvironmentVariable("CUO_RPV_EXPORT_START_MS") ?? "0", CultureInfo.InvariantCulture);
            _entries = new List<Entry>();
            var seen = new HashSet<(string,uint)>();
            for (int i=1; i<lines.Length; i++)
            {
                string[] p = lines[i].Split(',');
                if (p.Length != 6 || !(Persistent(p[0]) || p[0] == "paperdoll" || p[0] == "container"))
                    throw new InvalidDataException("Invalid export gump row");
                var e = new Entry { Kind=p[0], Serial=uint.Parse(p[1],CultureInfo.InvariantCulture), X=int.Parse(p[2],CultureInfo.InvariantCulture), Y=int.Parse(p[3],CultureInfo.InvariantCulture), Height=int.Parse(p[4],CultureInfo.InvariantCulture), Minimized=p[5]=="1" };
                if ((Singleton(e.Kind) != (e.Serial == 0)) || !seen.Add((e.Kind,e.Serial)) || Math.Abs((long)e.X)>8192 || Math.Abs((long)e.Y)>8192 || e.Height<0 || e.Height>8192 || (p[5]!="0" && p[5]!="1"))
                    throw new InvalidDataException("Invalid export gump attributes");
                _entries.Add(e);
            }
            // Respect closed persistent gumps, but never close packet-driven gumps.
            foreach (Gump g in new List<Gump>(UIManager.Gumps))
            {
                string k = Kind(g);
                if (!g.IsDisposed && k != null && Persistent(k) && !seen.Contains((k,Key(g,k)))) g.Dispose();
            }
            if (world.Player != null && (seen.Contains(("statusold",0u)) || seen.Contains(("statusmodern",0u))) &&
                (seen.Contains(("health",world.Player.Serial)) || seen.Contains(("customhealth",world.Player.Serial))))
                ProfileManager.CurrentProfile.StatusGumpBarMutuallyExclusive=false;
            Apply(world, -1);
            Console.WriteLine($"RPV EXPORT210 LAYOUT entries={_entries.Count}");
        }

        private static Gump Find(Entry e)
        {
            foreach (Gump g in UIManager.Gumps)
                if (!g.IsDisposed && Kind(g)==e.Kind && Key(g,e.Kind)==e.Serial) return g;
            return null;
        }
        private static Gump Create(World world, Entry e, long time)
        {
            if (world.Player == null) return null;
            switch(e.Kind)
            {
                case "map": return new MiniMapGump(world);
                case "journal": return new JournalGump(world);
                case "skills": return new StandardSkillsGump(world);
                case "statusold": return new StatusGumpOld(world);
                case "statusmodern": return new StatusGumpModern(world);
                case "health": case "customhealth":
                    if ((e.Serial == world.Player.Serial ? world.Player : world.Mobiles.Get(e.Serial)) is Mobile m && !m.IsDestroyed)
                        return e.Kind=="health" ? new HealthBarGump(world,m) : new HealthBarGumpCustom(world,m);
                    return null;
                case "paperdoll": case "container":
                    // An explicitly open viewer inventory window may be reopened once
                    // at the selected export start, only using reconstructed data.
                    if (time < _start || e.Attempted) return null;
                    e.Attempted=true;
                    if (e.Kind=="paperdoll") OfflineInventoryV119.TryPaperdoll(world,e.Serial);
                    else if (world.Items.Get(e.Serial)!=null) OfflineInventoryV119.OpenContainerForExportV210(world,e.Serial);
                    return Find(e);
                default: return null;
            }
        }
        private static void Presentation(Gump g, Entry e)
        {
            if (g is MiniMapGump || g is JournalGump || g is StandardSkillsGump)
            {
                var doc = new XmlDocument();
                var xml = doc.CreateElement("gump");
                xml.SetAttribute("isminimized",e.Minimized.ToString());
                xml.SetAttribute("height",e.Height.ToString(CultureInfo.InvariantCulture));
                // The native save/restore methods handle actual child layout.
                if (g is MiniMapGump || e.Height>0) g.Restore(xml);
            }
            if (g is StandardSkillsGump skills) skills.IsMinimized=e.Minimized;
            if (g is PaperDollGump p) p.IsMinimized=e.Minimized;
            if (g is ContainerGump c) c.IsMinimized=e.Minimized;
            g.X=e.X; g.Y=e.Y;
        }
        public static void Apply(World world,long time)
        {
            if (_entries==null) return;
            bool changed=false;
            // Back-to-front iteration retains the captured relative order.
            for(int i=_entries.Count-1;i>=0;i--)
            {
                var e=_entries[i];
                Gump g=Find(e);
                if(g==null)
                {
                    g=Create(world,e,time);
                    if(g==null || g.IsDisposed) continue;
                    if(!UIManager.Gumps.Contains(g)) UIManager.Add(g);
                }
                if (!Persistent(e.Kind) && time >= _start) e.Attempted=true;
                if(!ReferenceEquals(g,e.Last))
                {
                    Presentation(g,e); e.Last=g; changed=true;
                    Console.WriteLine($"RPV EXPORT210 GUMP {e.Kind} {e.Serial:X8} {e.X},{e.Y} t={time}");
                }
                else { g.X=e.X; g.Y=e.Y; }
            }
            if(changed)
                for(int i=_entries.Count-1;i>=0;i--)
                {
                    var g=Find(_entries[i]);
                    if(g!=null) UIManager.MakeTopMostGump(g);
                }
        }
    }
}
