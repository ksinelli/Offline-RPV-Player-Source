#!/usr/bin/env python3
"""Offline, packet-timed sample MP4s for verifying an RPV renderer.

This tool does not synthesize movement, invent CTF flags, or align RPV timestamps
with unrelated OBS capture timestamps.  It reuses the v0.51 client-canvas renderer
without changing its image composition or animation algorithms.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys
from typing import Sequence

from rpv_inspector import inspect, parse_events
from rpv_hud_preview import world_at


@dataclass(frozen=True)
class Scene:
    name: str
    start: float
    seconds: float

    def validate(self, duration: float) -> None:
        if not self.name or not all(ch.isalnum() or ch in '-_' for ch in self.name):
            raise ValueError('Scene name must contain only letters, digits, - or _')
        if self.start < 0 or self.seconds <= 0:
            raise ValueError('Scene start must be non-negative and length positive')
        if self.start + self.seconds > duration + 0.000001:
            raise ValueError(f'Scene {self.name} extends past recording duration {duration:.3f}s')


def parse_scene(spec: str) -> Scene:
    parts = spec.split(':')
    if len(parts) != 3:
        raise ValueError('Use NAME:START_SECONDS:DURATION_SECONDS')
    return Scene(parts[0], float(parts[1]), float(parts[2]))


def default_scenes() -> tuple[Scene, ...]:
    return (Scene('early_hallway', 12.0, 3.0),
            Scene('later_hallway', 24.5, 3.0),
            Scene('flagroom_stairs_late', 690.0, 5.0))


def ffprobe_video(path: Path) -> dict:
    command = ['ffprobe', '-v', 'error', '-select_streams', 'v:0',
               '-show_entries', 'stream=codec_name,width,height,r_frame_rate,nb_frames,duration',
               '-of', 'json', str(path)]
    result = json.loads(subprocess.check_output(command, stderr=subprocess.PIPE))
    streams = result.get('streams', [])
    if len(streams) != 1:
        raise ValueError(f'Expected one video stream in {path}')
    stream = streams[0]
    if stream.get('codec_name') != 'h264':
        raise ValueError(f'Unexpected video codec: {stream.get("codec_name")}')
    return stream


def run_samples(rpv: Path, assets: Path, profiles: Path, output: Path,
                scenes: Sequence[Scene], fps: int = 30, with_video: bool = True) -> dict:
    if not 1 <= fps <= 60:
        raise ValueError('FPS must be between 1 and 60')
    if not rpv.is_file() or not assets.is_dir() or not profiles.is_file():
        raise FileNotFoundError('RPV, UO assets folder and saved viewport profiles are required')
    info = inspect(rpv)
    if not info['md5_valid']:
        raise ValueError('RPV failed checksum validation')
    duration = info['duration_ms'] / 1000
    packet_timeline = parse_events(info)
    if not packet_timeline['complete']:
        raise ValueError('RPV replay packets did not decode completely')
    for scene in scenes:
        scene.validate(duration)
    if len(set(s.name for s in scenes)) != len(scenes):
        raise ValueError('Scene names must be unique')
    output.mkdir(parents=True, exist_ok=True)
    script = Path(__file__).with_name('rpv_hud_preview.py')
    rows = []
    for scene in scenes:
        prefix = output / scene.name
        png = prefix.with_suffix('.png')
        movie = prefix.with_suffix('.mp4')
        report = output / f'{scene.name}_renderer_report.json'
        command = [sys.executable, str(script), str(rpv), '--assets', str(assets),
                   '--layout-mode', 'client', '--layout-profiles', str(profiles),
                   '--start', str(scene.start), '--seconds', str(scene.seconds),
                   '--fps', str(fps), '--png', str(png), '--report', str(report)]
        if with_video:
            command += ['--mp4', str(movie)]
        subprocess.run(command, check=True, capture_output=True, text=True)
        if not png.exists() or not report.exists():
            raise RuntimeError(f'Renderer did not create all expected scene files: {scene.name}')
        detail = json.loads(report.read_text(encoding='utf-8'))
        if detail.get('layout_mode') != 'client' or detail.get('motion_interpolation_ms') != 0:
            raise ValueError('Renderer unexpectedly changed client-canvas or motion settings')
        recorded_world = world_at(info, packet_timeline['events'], round(scene.start * 1000))
        observed_banners = [
            {'serial': f'0x{item.serial:08X}', 'x': item.x, 'y': item.y, 'z': item.z}
            for item in recorded_world.items.values()
            if item.art == 0x1627 and item.parent == 0
        ]
        observed_banners.sort(key=lambda row: row['serial'])
        row = {'name': scene.name, 'rpv_start_seconds': scene.start,
               'rpv_duration_seconds': scene.seconds, 'fps': fps,
               'still': png.name, 'renderer_report': report.name,
               'canvas_width': detail['layout']['canvas_width'],
               'canvas_height': detail['layout']['canvas_height'],
               'observed_banner_sprite_0x1627_count': len(observed_banners),
               'observed_banner_sprite_0x1627_positions': observed_banners,
               'viewport_width': detail['layout']['viewport_width'],
               'viewport_height': detail['layout']['viewport_height'],
               'video': None}
        if with_video:
            video = ffprobe_video(movie)
            num, den = [int(s) for s in video['r_frame_rate'].split('/')]
            if den == 0 or abs(num / den - fps) > 0.001:
                raise RuntimeError(f'Output FPS mismatch for {scene.name}')
            if (int(video['width']) != row['canvas_width'] or
                    int(video['height']) != row['canvas_height']):
                raise RuntimeError(f'Output video dimensions mismatch for {scene.name}')
            row['video'] = movie.name
            row['video_stream'] = video
        rows.append(row)
    manifest = {
        'title': 'RPV client-canvas scene samples — v0.52',
        'rpv_filename': rpv.name,
        'rpv_sha256': hashlib.sha256(rpv.read_bytes()).hexdigest(),
        'rpv_duration_seconds': duration,
        'layout_preserves_original_unscaled_sprites': True,
        'movement_interpolation': 'none',
        'observed_banners_only': True,
        'notes': [
            'The 2010 RPV is a two-team match; missing banners for unused team bases are not errors.',
            'RPV timestamp and OBS-video elapsed time are NOT exactly synchronized.',
            'The saved layout and renderer remain approximate; the historical client is not pixel-identically reconstructed.',
            'Walking/running phase, land slope meshing, wall occlusion, and radar are not yet historically validated.',
            'No Windows title, desktop, taskbar, or third-party music appears in generated MP4s.',
        ],
        'scenes': rows,
    }
    (output / 'render_sample_manifest_v52.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description='Export packet-timed UO gameplay scene clips to review renderer quality')
    parser.add_argument('rpv', type=Path)
    parser.add_argument('--assets', required=True, type=Path)
    parser.add_argument('--profiles', type=Path, default=Path(__file__).parent.parent / 'viewport_profiles.json')
    parser.add_argument('--out', type=Path, default=Path('analysis/render_samples_v52'))
    parser.add_argument('--fps', type=int, default=30)
    parser.add_argument('--scene', action='append', default=[], metavar='NAME:START:DURATION',
                        help='Repeatable; e.g. flag_stairs:690:5. Defaults to three archive scenes.')
    parser.add_argument('--stills-only', action='store_true')
    args = parser.parse_args()
    scenes = [parse_scene(x) for x in args.scene] if args.scene else list(default_scenes())
    manifest = run_samples(args.rpv, args.assets, args.profiles, args.out, scenes,
                           fps=args.fps, with_video=not args.stills_only)
    print(json.dumps({'scenes_created': len(manifest['scenes']), 'output': str(args.out)}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
