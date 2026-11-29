"""Correct seek playback-state semantics in the integrated v149 controls.

Only applied to an isolated, patched ClassicUO source tree. All original
recorded packets, seek boundaries and packet timestamps remain unchanged.
"""
from pathlib import Path


def once(text, old, new):
    count=text.count(old)
    if count!=1:
        raise ValueError(f'Unsafe seek patch: expected one anchor, got {count}: {old[:100]!r}')
    return text.replace(old,new,1)


def patch_clip(text):
    text=once(text,
              '        public void RequestSeek(long target) => Seek(target);',
              '''        // Preserve playing/paused state across absolute seeks and +/-10s.
        // When a seek is already in progress, retain its intended resume state.
        public void RequestSeek(long target) => Seek(target, _seeking ? _resumeAfterSeek : _playing);
        // The slider pauses while dragged; it supplies the pre-drag state.
        public void RequestSeek(long target, bool resume) => Seek(target, resume);''')
    text=once(text,'else if (cmd == "restart") Seek(_start);','else if (cmd == "restart") RequestSeek(_start);')
    text=once(text,'else if (cmd.StartsWith("seek ") && long.TryParse(cmd.AsSpan(5), out long t)) Seek(t);',
              'else if (cmd.StartsWith("seek ") && long.TryParse(cmd.AsSpan(5), out long t)) RequestSeek(t);')
    return text


def patch_bar(text):
    text=once(text,
              '            public bool Dragging {get; private set;}',
              '            public bool Dragging {get; private set;}\n            private bool _resumeAfterDrag;')
    text=once(text,
              'if (button==MouseButtonType.Left) { Dragging=true; _clip.Pause(); }',
              'if (button==MouseButtonType.Left) { _resumeAfterDrag = _clip.Playing; Dragging=true; _clip.Pause(); }')
    text=once(text,
              'if (button==MouseButtonType.Left && Dragging) { Dragging=false; _clip.RequestSeek(SelectedMs); }',
              'if (button==MouseButtonType.Left && Dragging) { Dragging=false; _clip.RequestSeek(SelectedMs, _resumeAfterDrag); }')
    return text


def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client/Game/OfflineReplay'
    clips=root/'OfflineClipPlayerV62.cs'
    bar=root/'OfflinePlaybackBarV149.cs'
    # Validate both before writing either; fail closed.
    changes=((clips,patch_clip(clips.read_text(encoding='utf-8-sig'))),
             (bar,patch_bar(bar.read_text(encoding='utf-8-sig'))))
    for path,code in changes:
        path.write_text(code,encoding='utf-8',newline='\n')
    return {'seek_preserve_play_state':True,'slider_preserve_pre_drag_state':True,'paused_seeks_remain_paused':True}
