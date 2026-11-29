"""Small guarded overlay on the v207 opt-in renderer; no clock/pixel changes."""
from pathlib import Path
from native_export_patch_v202 import once

def patch_bar(s):
    s=once(s,'            _status=new Label(','''            Add(new ActionButton(382,94,"Export MP4",()=>
            {
                if (!_clip.IsSeeking)
                    UIManager.GetGump<WorldViewportGump>()?.WriteOfflineExportRequestV208(_clip.PositionMs, _clip.EndMs);
            }));
            _status=new Label(''')
    return once(s,'{X=386,Y=7,AcceptMouseInput=false}', '{X=483,Y=7,AcceptMouseInput=false}')

def patch_viewport(s):
    anchor='        public void FitOfflineGameWindow(Point available)'
    return once(s,anchor,'''        public void WriteOfflineExportRequestV208(long position, long duration)
        {
            string folder = System.Environment.GetEnvironmentVariable("CUO_RPV_CONTROL");
            if (string.IsNullOrEmpty(folder)) return;
            string path = System.IO.Path.Combine(folder, "export_request_v208.txt");
            if (System.IO.File.Exists(path)) return;
            string temporary = path + ".tmp";
            try
            {
                Point canvas = Client.Game.OfflineViewportAvailableSize;
                string text = System.FormattableString.Invariant($"{canvas.X},{canvas.Y},{ScreenCoordinateX},{ScreenCoordinateY},{_savedSize.X},{_savedSize.Y},{position},{duration}");
                System.IO.File.WriteAllText(temporary, text);
                System.IO.File.Move(temporary, path);
            }
            catch (System.Exception ex) { System.Console.WriteLine("RPV EXPORT208 request failed: " + ex.Message); }
        }

        public void RestoreOfflineExportLayoutV208(string path)
        {
            string[] values = System.IO.File.ReadAllText(path).Split(',');
            if (values.Length != 4) throw new System.IO.InvalidDataException("Invalid export viewport");
            int x = int.Parse(values[0], System.Globalization.CultureInfo.InvariantCulture);
            int y = int.Parse(values[1], System.Globalization.CultureInfo.InvariantCulture);
            int w = int.Parse(values[2], System.Globalization.CultureInfo.InvariantCulture);
            int h = int.Parse(values[3], System.Globalization.CultureInfo.InvariantCulture);
            if (x < 0 || y < 0 || w < 1 || h < 1) throw new System.IO.InvalidDataException("Invalid export viewport geometry");
            ApplyOfflineSize(new Point(1, 1));
            SetGameWindowPosition(new Point(x, y));
            Point actual = ApplyOfflineSize(new Point(w, h));
            if (ScreenCoordinateX != x || ScreenCoordinateY != y || actual.X != w || actual.Y != h)
                throw new System.IO.InvalidDataException("Export viewport could not reproduce live geometry");
            System.Console.WriteLine($"RPV EXPORT208 VIEWPORT {x},{y},{w},{h}");
        }

'''+anchor)

def patch_controller(s):
    return once(s,'                FitOfflineViewport();\n                string clipPath', '''                FitOfflineViewport();
                if (_offlineExportV202 != null)
                {
                    string layout = Environment.GetEnvironmentVariable("CUO_RPV_EXPORT_LAYOUT_V208");
                    if (!string.IsNullOrEmpty(layout))
                    {
                        var viewport = UIManager.GetGump<WorldViewportGump>();
                        if (viewport == null) throw new System.IO.InvalidDataException("Export viewport missing");
                        viewport.RestoreOfflineExportLayoutV208(layout);
                    }
                }
                string clipPath''')

def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client'
    files=[(root/'Game/OfflineReplay/OfflinePlaybackBarV149.cs',patch_bar),(root/'Game/UI/Gumps/WorldViewportGump.cs',patch_viewport),(root/'GameController.cs',patch_controller)]
    revised=[(p,f(p.read_text(encoding='utf-8-sig'))) for p,f in files]
    for p,s in revised:p.write_text(s,encoding='utf-8',newline='\n')
    return {'export_button':True,'live_viewport':True,'arbitrary_gumps':False,'native_compiled':False}
