"""UO Classic fonts.mul ASCII bitmap fonts (224 glyphs per bank, codes 32..255).

Reads user-supplied fonts.mul only; no font artwork is bundled. Source format
specified in https://docs.rs/uo-rust-libs/latest/uorustlibs/font/index.html
"""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path
import struct
from PIL import Image


class ClassicFontBank:
    def __init__(self, filename: Path):
        self.path = Path(filename)
        data = self.path.read_bytes()
        self.fonts: list[dict[int, Image.Image]] = []
        self.heights: list[int] = []
        offset = 0
        for _bank in range(10):
            if offset >= len(data):
                raise ValueError('fonts.mul truncated before all 10 banks')
            offset += 1  # bank flag
            glyphs: dict[int, Image.Image] = {}
            maxheight = 0
            for i in range(224):
                if offset + 3 > len(data):
                    raise ValueError('fonts.mul truncated glyph header')
                width, height, _meta = data[offset:offset+3]
                offset += 3
                if width > 64 or height > 64:
                    raise ValueError('Unreasonable glyph dimensions')
                n = width * height * 2
                if offset+n > len(data):
                    raise ValueError('fonts.mul truncated glyph bitmap')
                if width and height:
                    pixels = data[offset:offset+n]
                    # In the ASCII fonts, nonzero 16-bit color pixels are opaque.
                    alphas = bytearray(width * height)
                    for pos, (pixel,) in enumerate(struct.iter_unpack('<H', pixels)):
                        if pixel: alphas[pos] = 255
                    glyphs[i + 32] = Image.frombytes('L',(width,height),bytes(alphas))
                    maxheight = max(maxheight,height)
                offset += n
            self.fonts.append(glyphs)
            self.heights.append(maxheight)

    @lru_cache(maxsize=1024)
    def text_mask(self, font: int, text: str, spacing: int=0) -> Image.Image:
        if not 0<=font<len(self.fonts):
            raise ValueError('invalid UO font index')
        glyphs=self.fonts[font]
        height = self.heights[font]
        x=0
        layout=[]
        for ch in text:
            img=glyphs.get(ord(ch))
            layout.append((img,x))
            x += (img.width if img else 4) + spacing
        result=Image.new('L',(max(1,x),max(1,height)),0)
        for glyph,gx in layout:
            if glyph is not None: result.paste(glyph,(gx,0))
        return result

    def draw(self, dest: Image.Image, text: str, x: int, y: int,
             font: int=9, color=(160,210,150,255), shadow: bool=False):
        mask=self.text_mask(font,text)
        if shadow:
            bg=Image.new('RGBA',mask.size,(0,0,0,255))
            dest.paste(bg,(x+1,y+1),mask)
        fg=Image.new('RGBA',mask.size,color)
        dest.paste(fg,(x,y),mask)
        return mask.size
