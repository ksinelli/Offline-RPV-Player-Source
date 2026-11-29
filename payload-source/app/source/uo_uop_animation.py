"""Reader for official UO AnimationFrame*.uop *format*, without bundling game art.

An AnimationFrame UOP record is a compressed AMOU action (one body and action,
with directions concatenated), not an anim.mul group. Frame records use an
independent 256-entry RGB555 palette and legacy-style RLE. Reads are bounded,
and the body ID embedded in the payload must match the requested body.

Protocol references (independent implementation; no third-party source copied):
  https://github.com/ClassicUO/ClassicUO/blob/main/src/ClassicUO.Assets/AnimationsLoader.cs
  https://gitea.whitlocktech.com/RunicGateway/docs/src/branch/main/link/v8.md
"""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path
import struct

from PIL import Image

from uo_assets import UopArchive
from uo_animation import AnimationFrame, _signed10

MAX_ANIMATION_PAYLOAD = 64 * 1024 * 1024
MAX_FRAMES = 8192
MAX_DIMENSION = 1024


def decode_uop_animation_action(data: bytes, expected_body: int, direction: int):
    """Decode requested facing (0..4) from an AMOU action; return frames.

    No group substitution, AnimationSequence overrides or bodyconv is applied.
    Missing/error in those historical mappings is reported, never guessed.
    """
    if not (0 <= direction <= 4):
        raise ValueError('UOP facing must be 0..4')
    if len(data) < 40 or len(data) > MAX_ANIMATION_PAYLOAD:
        raise ValueError('Invalid UOP animation payload length')
    if data[:4] != b'AMOU':
        raise ValueError('Bad UOP animation magic: expected AMOU')
    body = struct.unpack_from('<I', data, 12)[0]
    if body != expected_body:
        raise ValueError(f'UOP animation wrong body: {body} vs {expected_body}')
    frame_count, table_start = struct.unpack_from('<II', data, 32)
    if not (1 <= frame_count <= MAX_FRAMES):
        raise ValueError('UOP animation invalid frame count')
    if table_start < 40 or table_start + frame_count * 16 > len(data):
        raise ValueError('UOP animation frame table out of bounds')

    # Five direction slices, as used by the official classic client. A small
    # number of historical records do not divide evenly into five slices.
    per_direction = frame_count // 5
    if per_direction == 0:
        if direction:
            return None
        indices = range(1)
    else:
        start = direction * per_direction
        indices = range(start, min(frame_count, start + per_direction))
    frames = []
    for idx in indices:
        row = table_start + idx * 16
        # Last field is an unsigned *relative* pixel-data offset from this row.
        frame_offset = struct.unpack_from('<I', data, row + 12)[0]
        offset = row + frame_offset
        if offset + 520 > len(data):
            raise ValueError(f'UOP animation frame {idx} offset out of bounds')
        palette = struct.unpack_from('<256H', data, offset)
        cx, cy, width, height = struct.unpack_from('<hhHH', data, offset + 512)
        if width == 0 or height == 0:
            # Blank frame (known in some original game data), not a valid sprite.
            continue
        if width > MAX_DIMENSION or height > MAX_DIMENSION or width*height > 1_048_576:
            raise ValueError(f'UOP animation frame {idx} dimensions invalid')
        rgba = bytearray(width * height * 4)
        p = offset + 520
        terminated = False
        for _ in range(width * height + 4096):
            if p + 4 > len(data):
                raise ValueError(f'UOP frame {idx} RLE missing terminator')
            head = struct.unpack_from('<I', data, p)[0]
            p += 4
            if head == 0x7FFF7FFF:
                terminated = True
                break
            count = head & 0xFFF
            if count == 0:
                continue
            x = _signed10(head >> 22) + cx
            y = _signed10(head >> 12) + cy + height
            if not (0 <= x and x + count <= width and 0 <= y < height):
                raise ValueError(f'UOP frame {idx} RLE pixels outside bitmap')
            if p + count > len(data):
                raise ValueError(f'UOP frame {idx} truncated palette indices')
            dest = (y * width + x)*4
            for pixel_index in data[p:p+count]:
                color = palette[pixel_index]
                # A drawn palette index is opaque even when the RGB value is
                # black; transparency is defined by *absence of a run*.
                rgba[dest:dest+4] = bytes(((color>>10 & 31)*255//31,
                                           (color>>5 & 31)*255//31,
                                           (color & 31)*255//31,255))
                dest += 4
            p += count
        if not terminated:
            raise ValueError(f'UOP frame {idx} RLE missing terminator')
        frames.append(AnimationFrame(Image.frombytes('RGBA',(width,height),rgba),cx,cy))
    return tuple(frames) or None


class UopAnimationSource:
    """Sparse on-demand lookup across AnimationFrame{1,2,3,4,6}.uop."""
    def __init__(self, root: Path):
        root = Path(root)
        lookup = {p.name.lower(): p for p in root.iterdir() if p.is_file()} if root.exists() else {}
        self.banks = []
        for n in (1,2,3,4,6):
            path = lookup.get(f'animationframe{n}.uop')
            if path:
                self.banks.append(UopArchive(path))

    @lru_cache(maxsize=256)
    def get(self, body: int, action: int, direction: int):
        if not (0 <= body <= 65535 and 0 <= action <= 99 and 0 <= direction < 5):
            return None
        path = f'build/animationlegacyframe/{body:06d}/{action:02d}.bin'
        for bank in self.banks:
            data = bank.get(path)
            if data is not None:
                return decode_uop_animation_action(data, body, direction)
        return None

    def close(self):
        self.get.cache_clear()
