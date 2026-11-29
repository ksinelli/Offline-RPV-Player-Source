#!/usr/bin/env python3
"""Export a clip using the same layout composer as the interactive v0.53 player."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from rpv_player_core_v53 import ReplaySession, PlayerRenderer, load_layout, recorded_layout


def export_clip(rpv: Path, assets: Path, output: Path, *, layout_path: Path | None = None,
                start: float = 0.0, seconds: float | None = None, fps: int = 30,
                with_sfx: bool = False):
    if shutil.which('ffmpeg') is None:
        raise RuntimeError('FFmpeg is required for MP4 export (add it to PATH)')
    if fps not in (10, 15, 24, 25, 30, 60):
        raise ValueError('Select FPS 10, 15, 24, 25, 30 or 60')
    session = ReplaySession(rpv)
    layout, source_sha = (load_layout(layout_path) if layout_path else
                          (recorded_layout(rpv), None))
    if source_sha is not None and source_sha != session.sha256:
        raise ValueError('Layout was saved for a different recording; export refused')
    start_ms = int(start * 1000)
    if start_ms < 0 or start_ms >= session.duration_ms:
        raise ValueError('Start timestamp is outside the recording')
    end_ms = (session.duration_ms if seconds is None else
              min(session.duration_ms, start_ms + int(seconds * 1000)))
    if end_ms <= start_ms:
        raise ValueError('Export duration must be positive')
    frame_count = math.ceil((end_ms - start_ms) * fps / 1000)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    renderer = PlayerRenderer(assets, layout)
    temp_dir = None
    command = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'rawvideo',
               '-pixel_format', 'rgb24', '-video_size', f'{layout.canvas_width}x{layout.canvas_height}',
               '-framerate', str(fps), '-i', 'pipe:0']
    if with_sfx:
        from uo_sound import SoundBank, extract_sound_events, mix_sounds
        from rpv_inspector import parse_events
        temp_dir = tempfile.TemporaryDirectory(prefix='rpv_player_sfx_')
        wav = Path(temp_dir.name) / 'uo_original_effects.wav'
        events = extract_sound_events(session.info, parse_events(session.info), start_ms, end_ms)
        with SoundBank(assets) as bank:
            mix_sounds(events, bank, wav, start_ms, end_ms)
        command += ['-i', str(wav)]
    command += ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '24',
                '-pix_fmt', 'yuv420p']
    if with_sfx:
        command += ['-c:a', 'aac', '-b:a', '96k', '-map', '0:v:0', '-map', '1:a:0']
    else:
        command += ['-an']
    command += ['-movflags', '+faststart', str(output)]
    process = None
    try:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            for i in range(frame_count):
                t = min(end_ms, start_ms + round(i * 1000 / fps))
                world = session.seek(t)
                image = renderer.render(world, t, layout, cache_snapshot=False)
                process.stdin.write(image.tobytes())
                if i == 0 or (i + 1) % fps == 0:
                    print(f'PROGRESS {i + 1} {frame_count}', flush=True)
            process.stdin.close()
            stderr = process.stderr.read().decode('utf-8', 'replace')
            returncode = process.wait()
            if returncode:
                raise RuntimeError(f'FFmpeg failed: {stderr[-1200:]}')
        except BaseException:
            if process.poll() is None:
                process.kill()
            process.wait()
            if output.exists():
                output.unlink()
            raise
        manifest = {
            'format': 'RPV Player v0.53 MP4 export',
            'rpv_sha256': session.sha256,
            'start_ms': start_ms,
            'end_ms': end_ms,
            'frames': frame_count,
            'fps': fps,
            'layout': __import__('dataclasses').asdict(layout),
            'sound_effects': with_sfx,
            'world_renderer': 'experimental v0.52 (not pixel-accurate ClassicUO)',
            'packet_position_interpolation': False,
        }
        output.with_suffix('.export.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
        print(f'SAVED {output}', flush=True)
        return manifest
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()


def main() -> int:
    ap = argparse.ArgumentParser(description='Export an RPV clip using the desktop player’s saved layout')
    ap.add_argument('rpv', type=Path)
    ap.add_argument('--assets', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--layout', type=Path)
    ap.add_argument('--start', type=float, default=0.0)
    ap.add_argument('--seconds', type=float)
    ap.add_argument('--fps', type=int, default=30)
    ap.add_argument('--with-sfx', action='store_true')
    opts = ap.parse_args()
    try:
        export_clip(opts.rpv, opts.assets, opts.output, layout_path=opts.layout,
                    start=opts.start, seconds=opts.seconds, fps=opts.fps,
                    with_sfx=opts.with_sfx)
    except Exception as exc:
        print(f'EXPORT ERROR: {exc}', file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
