"""Only change the base-name display introduced in v217."""
from pathlib import Path
from native_presentation_v216 import once

def apply(fork):
    dest=Path(fork)/'src/ClassicUO.Client/Game/OfflineReplay'
    p=dest/'OfflineInventoryV119.cs'
    s=p.read_text('utf-8-sig')
    s=once(s,'''            string text = item.ItemData.Name;
            if (string.IsNullOrWhiteSpace(text)) text = $"Item 0x{item.Graphic:X4}";''',
        '''            string text = OfflineItemNameV218.Format(item.ItemData.Name, item.Amount, item.Graphic);''')
    p.write_text(s,encoding='utf-8',newline='\n')
    (dest/'OfflineItemNameV218.cs').write_bytes((Path(__file__).resolve().parent/'OfflineItemNameV218.cs').read_bytes())
    return {'legacy_tile_name_inflection':True,'recorded_stack_quantity':True,'animation_or_movement_changed':False}
