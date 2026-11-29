# v229: defer the native preview until a selected-range frame is composed.
from pathlib import Path

def once(s,a,b):
    if s.count(a)!=1:raise ValueError(f'v229 expected one anchor, got {s.count(a)}: {a[:100]}')
    return s.replace(a,b,1)

GUARD = 'Environment.GetEnvironmentVariable("CUO_RPV_EXPORT_DEFER_SHOW") == "1" && !string.IsNullOrEmpty(Environment.GetEnvironmentVariable("CUO_RPV_EXPORT_MANIFEST"))'

def patch_fna(s):
    return once(s,'\t\t\tSDL.SDL_ShowWindow(game.Window.Handle);',
        '\t\t\t// Offline export keeps the initially hidden SDL window hidden until capture.\n\t\t\tif (!('+GUARD+'))\n\t\t\t\tSDL.SDL_ShowWindow(game.Window.Handle);')

def patch_controller(s):
    s=once(s,'        private long _offlineExportPreparationSecond = -1;', '''        private long _offlineExportPreparationSecond = -1;
        private bool _offlineExportPreviewAttemptedV229;''')
    return once(s,'''                if (_offlineExportV202.IsPreparingRange) GraphicsDevice.Clear(Color.Black);
                ReportOfflinePreparationV228();''','''                if (_offlineExportV202.IsPreparingRange) GraphicsDevice.Clear(Color.Black);
                else if (!_offlineExportPreviewAttemptedV229 && '''+GUARD+''')
                {
                    // AcceptDraw already captured the first selected frame. Show
                    // only now, immediately before FNA's normal presentation.
                    _offlineExportPreviewAttemptedV229 = true;
                    if (!SDL_ShowWindow(Window.Handle))
                        Console.WriteLine("RPV EXPORT229 preview unavailable; export continues");
                    else Console.WriteLine("RPV EXPORT229 selected preview shown");
                }
                ReportOfflinePreparationV228();''')

def apply(root):
    root=Path(root)
    edits={root/'external/FNA/src/FNAPlatform/SDL3_FNAPlatform.cs':patch_fna,
           root/'src/ClassicUO.Client/GameController.cs':patch_controller}
    changed=[(p,fn(p.read_text(encoding='utf-8-sig'))) for p,fn in edits.items()]
    for p,s in changed:p.write_text(s,encoding='utf-8',newline='\n')
    return {'preview_deferred_until_capture':True,'normal_playback_unchanged':True,'native_compile_pending':True}
