"""Reset only server-created generic gumps on a native replay rewind."""
from pathlib import Path
from native_seek_ui_v222 import once

RESET = '            _next = -1; _handled = _ignored = _offlineLocalDirections = 0;'
CLEAR = '''            // Generic server gumps belong to the recorded timeline, not the
            // user's local HUD. Dispose them before replaying from packet zero.
            // Recorded 0xB0/0xDD opens and 0xBF closes reconstruct the target.
            foreach (var gump in ClassicUO.Game.Managers.UIManager.Gumps.ToArray())
            {
                if (gump.IsFromServer && !gump.IsDisposed)
                    gump.Dispose();
            }
'''

def patch_native(s):
    if 'using System.Linq;' not in s or 'public void Reset()' not in s or CLEAR in s:
        raise ValueError('Unexpected native reset layout')
    return once(s, RESET, CLEAR + RESET)

def apply(fork):
    p = Path(fork) / 'src/ClassicUO.Client/Game/OfflineReplay/OfflineNativePacketsV164.cs'
    s = patch_native(p.read_text(encoding='utf-8-sig'))
    p.write_text(s, encoding='utf-8', newline='\n')
    return {'reset_recorded_server_gumps': True, 'preserve_local_gumps': True,
            'recorded_open_close_dispatch_unchanged': True, 'native_compiled': False}
