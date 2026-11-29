"""v227: preserve the native export schedule and hide pre-range presentation only."""
from pathlib import Path

def once(s,a,b):
    if s.count(a)!=1: raise ValueError(f'v227 expected one anchor, got {s.count(a)}: {a[:100]}')
    return s.replace(a,b,1)

def patch_worker(s):
    return once(s,'        public long TargetMs { get; private set; }',
        '        public long TargetMs { get; private set; }\n        public long RangeStartMs => _start;\n        public bool IsPreparingRange => TargetMs < _start;')

def patch_controller(s):
    s=once(s,'        private OfflineNativeExportV202 _offlineExportV202;',
        '        private OfflineNativeExportV202 _offlineExportV202;\n        private long _offlineExportPreparationSecond = -1;')
    return once(s,'            base.Draw(gameTime);\n        }', """            base.Draw(gameTime);

            // Preserve every historical composition and mixer update, but never
            // show a frame outside the selected export range. Capture occurs above.
            if (_offlineExportV202 != null)
            {
                if (_offlineExportV202.IsPreparingRange)
                {
                    GraphicsDevice.Clear(Color.Black);
                    long second = _offlineExportV202.TargetMs / 1000;
                    if (second != _offlineExportPreparationSecond)
                    {
                        _offlineExportPreparationSecond = second;
                        string current = TimeSpan.FromMilliseconds(_offlineExportV202.TargetMs).ToString("c");
                        string target = TimeSpan.FromMilliseconds(_offlineExportV202.RangeStartMs).ToString("c");
                        SetWindowTitle($"Preparing export start {current} / {target}");
                    }
                }
                else if (_offlineExportPreparationSecond >= 0)
                {
                    _offlineExportPreparationSecond = -1;
                    SetWindowTitle("Exporting selected range");
                }
            }
        }""")

def apply(root):
    root=Path(root)/'src/ClassicUO.Client'
    worker=root/'Game/OfflineReplay/OfflineNativeExportV202.cs'
    controller=root/'GameController.cs'
    changes=[(worker,patch_worker(worker.read_text(encoding='utf-8-sig'))),
             (controller,patch_controller(controller.read_text(encoding='utf-8-sig')))]
    for path,data in changes:path.write_text(data,encoding='utf-8',newline='\n')
    return {'preroll_presentation_blanked':True,'capture_order_unchanged':True,'virtual_clock_unchanged':True,'audio_mixer_unchanged':True,'native_compiled':False}
