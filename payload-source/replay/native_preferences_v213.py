"""Interactive-only snapshot/restore. Native export stays isolated."""
from pathlib import Path
from native_export_patch_v202 import once

def patch_gumps(s):
    s=once(s,'public static void Initialize(World world)\n        {\n            string path = Environment.GetEnvironmentVariable("CUO_RPV_EXPORT_GUMPS_V210");','public static void Initialize(World world, string interactivePath = null)\n        {\n            string path = interactivePath ?? Environment.GetEnvironmentVariable("CUO_RPV_EXPORT_GUMPS_V210");')
    s=once(s,'            Apply(world, -1);','            if (interactivePath == null) Apply(world, -1);\n            else ApplyInteractiveV213(world);')
    s=once(s,'&& Persistent(k) && !seen.Contains((k,Key(g,k)))) g.Dispose();','&& (interactivePath == null ? Persistent(k) : Singleton(k)) && !seen.Contains((k,Key(g,k)))) g.Dispose();')
    anchor='        public static void Apply(World world,long time)' 
    return once(s,anchor,'''        // One-time application per entry. Do not fight dragging, closing or resizing.
        public static void ApplyInteractiveV213(World world)
        {
            if (_entries == null) return;
            for (int i = _entries.Count-1; i >= 0; i--)
            {
                Entry e = _entries[i];
                if (e.Attempted) continue;
                Gump g = Find(e);
                if (g == null && Persistent(e.Kind)) g = Create(world,e,-1);
                // Inventory/paperdoll positions apply when the user or recording opens them.
                if (g == null || g.IsDisposed) continue;
                if (!UIManager.Gumps.Contains(g)) UIManager.Add(g);
                Presentation(g,e);
                e.Attempted = true;
                UIManager.MakeTopMostGump(g);
            }
        }

'''+anchor)

def patch_viewport(s):
    anchor='        public void WriteOfflineExportRequestV208(long position, long duration)'
    return once(s,anchor,'''        private bool _layoutRestoreAttemptedV213;
        private bool _layoutRestoreReadyV213;
        private long _layoutSavedAtV213 = -10000;
        private string _layoutLastV213;
        public void OfflinePreferencesV213(ClassicUO.Game.World world, long duration, bool force = false)
        {
            string folder = System.Environment.GetEnvironmentVariable("CUO_RPV_CONTROL");
            if (string.IsNullOrEmpty(folder) || duration <= 0) return;
            try
            {
                if (!_layoutRestoreAttemptedV213)
                {
                    _layoutRestoreAttemptedV213 = true;
                    string restore = System.Environment.GetEnvironmentVariable("CUO_RPV_LAYOUT_RESTORE_V213");
                    if (!string.IsNullOrEmpty(restore))
                    {
                        string text = System.IO.File.ReadAllText(restore);
                        int split = text.IndexOf('\\n');
                        string[] head = text.Substring(0,split).Split(',');
                        if (head.Length != 8) throw new System.IO.InvalidDataException("Invalid saved layout");
                        Point canvas = Client.Game.OfflineViewportAvailableSize;
                        // Different monitor/canvas: retain the normal fitted viewport.
                        if (int.Parse(head[0]) == canvas.X && int.Parse(head[1]) == canvas.Y)
                        {
                            string geometry = System.IO.Path.Combine(folder,"restore-viewport-v213.txt");
                            System.IO.File.WriteAllText(geometry,string.Join(",",head,2,4));
                            try { RestoreOfflineExportLayoutV208(geometry); }
                            catch (System.Exception ex) { System.Console.WriteLine("RPV LAYOUT213 viewport: " + ex.Message); FitOfflineGameWindow(canvas); }
                        }
                        string gumps = System.IO.Path.Combine(folder,"restore-gumps-v213.txt");
                        System.IO.File.WriteAllText(gumps,text.Substring(split+1));
                        ClassicUO.Game.OfflineReplay.OfflineExportGumpsV210.Initialize(world,gumps);
                        _layoutRestoreReadyV213 = true;
                    }
                }
                if (_layoutRestoreReadyV213)
                    ClassicUO.Game.OfflineReplay.OfflineExportGumpsV210.ApplyInteractiveV213(world);
                long now = System.Environment.TickCount64;
                if (!force && now - _layoutSavedAtV213 < 1000) return;
                _layoutSavedAtV213 = now;
                Point size = Client.Game.OfflineViewportAvailableSize;
                string snapshot = System.FormattableString.Invariant($"{size.X},{size.Y},{ScreenCoordinateX},{ScreenCoordinateY},{_savedSize.X},{_savedSize.Y},0,{duration}") + ClassicUO.Game.OfflineReplay.OfflineExportGumpsV210.Capture();
                if (snapshot == _layoutLastV213) return;
                string path = System.IO.Path.Combine(folder,"viewer-layout-v213.txt");
                System.IO.File.WriteAllText(path+".tmp",snapshot);
                System.IO.File.Move(path+".tmp",path,true);
                _layoutLastV213 = snapshot;
            }
            catch (System.Exception ex) { System.Console.WriteLine("RPV LAYOUT213: " + ex.Message); }
        }

'''+anchor)

def patch_controller(s):
    # Update after the ordinary fit, before UI composition. Exports never touch preferences.
    s=once(s,'            UIManager.Update();','''            if (_offlineExportV202 == null && _offlineClip != null)
                UIManager.GetGump<WorldViewportGump>()?.OfflinePreferencesV213(UO.World,_offlineClip.EndMs);
            UIManager.Update();''')
    return once(s,'        protected override void OnExiting(object sender, EventArgs args)\n        {','''        protected override void OnExiting(object sender, EventArgs args)
        {
            if (_offlineExportV202 == null && _offlineClip != null)
                UIManager.GetGump<WorldViewportGump>()?.OfflinePreferencesV213(UO.World,_offlineClip.EndMs,true);''')

def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client'
    pairs=[(root/'Game/OfflineReplay/OfflineExportGumpsV210.cs',patch_gumps),(root/'Game/UI/Gumps/WorldViewportGump.cs',patch_viewport),(root/'GameController.cs',patch_controller)]
    updated=[(p,fn(p.read_text(encoding='utf-8-sig'))) for p,fn in pairs]
    for p,s in updated:p.write_text(s,encoding='utf-8',newline='\n')
    return {'interactive_preferences':True,'export_unchanged':True,'native_compiled':False}
