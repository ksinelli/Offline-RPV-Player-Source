"""Experimental decoder for gumpartLegacyMUL.uop from legally obtained UO assets.

Supports BWT post-processing used by the current Classic Client's UOP entries.
The archive records use zlib followed by a move-to-front and frequency-based
inverse transform, then traditional UO gump RLE scanlines.

Grounded against real user-provided gumpartLegacyMUL.uop rather than demo data.
"""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path
import struct
import zlib
from PIL import Image

from uo_assets import UopArchive, uop_hash

MAX_UNPACKED = 18_000_000
MAX_PIXELS = 4_000_000


def inverse_bwt_transform(encoded: bytes) -> bytes:
    """Undo the two MTF stages used in UOP Gump compression flag 3.

    The first four encoded bytes are a container header and are ignored by the
    UO client. The 5th byte begins the first MTF-coded stream, with one trailing
    byte used only as the lookahead. The first 1024 MTF output bytes encode a
    histogram of 256 uint32 frequencies for the second transform.
    """
    if len(encoded) < 1030 or len(encoded) > MAX_UNPACKED:
        raise ValueError('Invalid BWT input length')
    table = list(range(256))
    first_stage = bytearray(len(encoded) - 5)
    for i, value in enumerate(encoded[4:-1]):
        symbol = table.pop(value)
        table.insert(0, symbol)
        first_stage[i] = symbol
    if len(first_stage) < 1024:
        raise ValueError('BWT histogram truncated')
    counts = list(struct.unpack_from('<256I', first_stage, 0))
    total = sum(counts)
    if not 8 <= total <= MAX_UNPACKED:
        raise ValueError('Invalid BWT result size')
    # Symbols sorted by decreasing occurrence count, with numerical tie-break.
    order = [x for x in range(256) if counts[x]]
    order.sort(key=lambda x: (-counts[x], x))
    if not order: raise ValueError('Empty BWT alphabet')
    code = first_stage[1024:]
    symbols = list(range(256))
    begins = [0] * 256
    ends = [0] * 256
    point = 0
    for symbol in order:
        idx = code[point] if point < len(code) else None
        if idx is None: raise ValueError('Truncated BWT symbol index')
        symbols[idx] = symbol
        begins[symbol] = point + 1
        point += counts[symbol]
        ends[symbol] = point
    # Mirror the client's traversal of the second MTF sequence. The table is
    # shared with the initial symbol distribution and shifts as codes occur.
    current = symbols[0]
    remaining = len(order)
    out = bytearray(total)
    for i in range(total):
        out[i] = current
        if begins[current] >= ends[current]:
            if remaining > 0:
                remaining -= 1
                for j in range(remaining):
                    symbols[j] = symbols[j+1]
                current = symbols[0]
        else:
            p = begins[current]
            if p + 1024 >= len(first_stage):
                raise ValueError('BWT stream offset outside block')
            idx = code[p]
            begins[current] += 1
            if idx:
                if idx >= 256: raise ValueError('Invalid BWT move index')
                for j in range(idx):
                    symbols[j] = symbols[j+1]
                symbols[idx] = current
                current = symbols[0]
    return bytes(out)


def decode_gump_rle(data: bytes) -> Image.Image:
    if len(data) < 12: raise ValueError('Truncated gump header')
    width, height = struct.unpack_from('<II',data,0)
    if not 1 <= width <= 4096 or not 1 <= height <= 4096 or width*height > MAX_PIXELS:
        raise ValueError(f'Invalid gump dimensions {width}x{height}')
    if len(data) < 8 + height*4: raise ValueError('Truncated gump row offsets')
    positions = struct.unpack_from(f'<{height}I',data,8)
    raw = bytearray(width*height*4)
    start = 8
    previous = -1
    for y, index in enumerate(positions):
        if index < height or index*4 >= len(data)-start:
            raise ValueError(f'Invalid gump row offset at line {y}')
        if index < previous: raise ValueError('Gump row offsets not monotonic')
        previous=index
        stop = positions[y+1]*4+start if y+1<height else len(data)
        p = index*4+start
        x=0
        while p+4<=stop:
            color, count = struct.unpack_from('<HH',data,p);p+=4
            if not count:continue
            if x+count>width: raise ValueError('Gump row overflows width')
            if color:
                # True RGB555, 0 is the transparent pixel code.
                r=((color>>10)&31)*255//31
                g=((color>>5)&31)*255//31
                b=(color&31)*255//31
                base=(y*width+x)*4
                raw[base:base+4*count] = bytes((r,g,b,255))*count
            x+=count
        if x!=width: raise ValueError(f'Gump row width mismatch at {y}: {x} != {width}')
    return Image.frombytes('RGBA',(width,height),raw)


class GumpSource:
    def __init__(self, root:Path):
        self.archive=UopArchive(Path(root)/'gumpartLegacyMUL.uop')
        self.loaded=0
    @lru_cache(maxsize=256)
    def get(self, gump_id:int):
        if not 0<=gump_id<65536:return None
        path=f'build/gumpartlegacymul/{gump_id:08d}.tga'
        entry=self.archive.entries.get(uop_hash(path))
        if entry is None:return None
        with open(self.archive.path,'rb') as f:
            f.seek(entry.offset)
            payload=f.read(entry.comp_size if entry.flag&1 else entry.size)
        if entry.flag&1:payload=zlib.decompress(payload)
        if entry.flag&2:payload=inverse_bwt_transform(payload)
        if len(payload)<12:return None  # Empty placeholder entry in some client builds
        self.loaded+=1
        return decode_gump_rle(payload)
