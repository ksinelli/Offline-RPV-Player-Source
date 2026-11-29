#!/usr/bin/env python3
"""UO client canvas with *separate* rope-bounded playfield and black UI margins.

Layout is a documented OBS-derived approximation (not client-side UI positions
stored in the RPV). The world is drawn at its pixel-native dimensions and
clipped before the gumps are placed in black canvas margins.

No Windows chrome, OBS material, or historical background music is rendered.
"""
from __future__ import annotations
from dataclasses import dataclass, fields, asdict
import json
from pathlib import Path
from PIL import Image, ImageDraw
from rpv_art_preview import ArtRenderer
from rpv_hud_preview import HudRenderer, HudWorldState

@dataclass(frozen=True)
class ClientLayout:
    canvas_width: int = 1360
    canvas_height: int = 720
    viewport_x: int = 306
    viewport_y: int = 12
    viewport_width: int = 932
    viewport_height: int = 704
    radar_x: int = 55
    radar_y: int = 25
    status_x: int = 69
    status_y: int = 257
    journal_x: int = 12
    journal_y: int = 435
    journal_width: int = 280
    journal_height: int = 270

    @classmethod
    def read(cls, canvas_width: int = 1360, canvas_height: int = 720,
             path: Path | None = None) -> 'ClientLayout':
        values = {}
        if path is not None:
            data = json.loads(Path(path).read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                raise ValueError('Layout JSON must contain a single object')
            allowed = {f.name for f in fields(cls)} - {'canvas_width','canvas_height'}
            unknown = set(data) - allowed
            if unknown:
                raise ValueError(f'Unknown client layout keys: {sorted(unknown)}')
            values = data
        result = cls(canvas_width=canvas_width, canvas_height=canvas_height, **values)
        result.validate()
        return result

    @property
    def viewport_rect(self):
        return (self.viewport_x,self.viewport_y,
                self.viewport_x+self.viewport_width,self.viewport_y+self.viewport_height)

    def ui_rects(self):
        return {
            'minimap': (self.radar_x,self.radar_y,self.radar_x+200,self.radar_y+200),
            'status':(self.status_x,self.status_y,self.status_x+154,self.status_y+60),
            'journal':(self.journal_x,self.journal_y,self.journal_x+self.journal_width,
                       self.journal_y+self.journal_height),
        }

    def validate(self):
        if any(v % 2 for v in (self.canvas_width,self.canvas_height,self.viewport_width,self.viewport_height)):
            raise ValueError('Canvas and game viewport dimensions must be even')
        if min(self.canvas_width,self.canvas_height,self.viewport_width,self.viewport_height) < 50:
            raise ValueError('Canvas/viewport too small')
        if self.viewport_x<4 or self.viewport_y<4:
            raise ValueError('Viewport needs room for the rope border')
        vx0,vy0,vx1,vy1=self.viewport_rect
        if vx1+3>self.canvas_width or vy1+3>self.canvas_height:
            raise ValueError('Viewport plus rope border extends outside the canvas')
        rects=self.ui_rects()
        for name,(x0,y0,x1,y1) in rects.items():
            if min(x0,y0)<0 or x1>self.canvas_width or y1>self.canvas_height:
                raise ValueError(f'{name} extends outside the canvas')
            if x0<vx1+3 and x1>vx0-3 and y0<vy1+3 and y1>vy0-3:
                raise ValueError(f'{name} overlaps the playfield or its rope border')
        # The non-overlap guarantee is for the playfield. UI components must
        # also be separated from each other to stay legible.
        names=list(rects)
        for i,name in enumerate(names):
            a=rects[name]
            for other in names[i+1:]:
                b=rects[other]
                if a[0]<b[2] and a[2]>b[0] and a[1]<b[3] and a[3]>b[1]:
                    raise ValueError(f'{name} overlaps {other}')
        return self


class ClientCanvasRenderer(HudRenderer):
    """A world renderer wrapped in a black client canvas with fixed HUD gumps.

    The base ArtRenderer renders ONLY the viewport; UI is composited into a
    separate full-canvas image afterwards. This makes overlap impossible for
    validated layouts and avoids resizing original scene sprites.
    """
    def __init__(self, assets: Path, layout: ClientLayout | None = None, **kwargs):
        self.layout=(layout or ClientLayout()).validate()
        super().__init__(assets, width=self.layout.viewport_width,
                         height=self.layout.viewport_height, **kwargs)

    def draw_world(self, world: HudWorldState, t_ms:int|None=None):
        """Unscaled game-world image only; no UI or rope border."""
        return ArtRenderer.draw(self,world,t_ms)

    def draw(self, world: HudWorldState, t_ms:int|None=None):
        l=self.layout
        if t_ms is None:t_ms=world.time_ms
        canvas=Image.new('RGBA',(l.canvas_width,l.canvas_height),(0,0,0,255))
        raw_world=self.draw_world(world,t_ms)
        assert raw_world.size==(l.viewport_width,l.viewport_height)
        canvas.paste(raw_world.convert('RGB'),(l.viewport_x,l.viewport_y))
        self._rope_border(canvas)
        self._radar(canvas,world)
        self._status(canvas,world)
        self._journal_sidebar(canvas,world,t_ms)
        return canvas.convert('RGB')

    def _rope_border(self, canvas):
        """Tile original UO gump 0x0060 for a three-pixel braided border.

        The texture is authentic client artwork. Its exact historical use as
        this recording's border remains unconfirmed, hence intentionally not
        claimed to be a byte-perfect original-client recreation.
        """
        l=self.layout
        x0,y0,x1,y1=l.viewport_rect
        try:
            strip=self.gumps.get(0x0060).convert('RGBA')
            if strip.size != (179,3):
                raise ValueError(f'Unexpected UO border strip dimensions {strip.size}')
        except (ValueError,KeyError,OSError):
            # A deficient asset set must not silently draw over the playfield.
            d=ImageDraw.Draw(canvas)
            d.rectangle((x0-3,y0-3,x1+2,y1+2),outline=(170,155,108,255),width=1)
            self.ui_draws['border_fallback_outline']+=1
            return
        vertical=strip.transpose(Image.Transpose.ROTATE_90)
        def paste_clipped(src, x, y, w, h):
            if w<=0 or h<=0:return
            # Only alpha-composite pixels outside the viewport.
            canvas.alpha_composite(src.crop((0,0,w,h)),(x,y))
        # No resampling: repeat pixels as a native-scale decorative strip.
        for x in range(x0,x1,strip.width):
            w=min(strip.width,x1-x)
            paste_clipped(strip,x,y0-3,w,3)
            paste_clipped(strip,x,y1,w,3)
        for y in range(y0,y1,vertical.height):
            h=min(vertical.height,y1-y)
            paste_clipped(vertical,x0-3,y,3,h)
            paste_clipped(vertical,x1,y,3,h)
        # Corner pixels are assembled from the actual strip colors; not from
        # a custom drawn rope approximation.
        corner=strip.crop((0,0,3,3))
        for x in (x0-3,x1):
            for y in (y0-3,y1):
                canvas.alpha_composite(corner,(x,y))
        self.ui_draws['authentic_uo_border_gump_0060']+=1

    def _radar(self, canvas, world):
        l=self.layout
        frame=self.gumps.get(5010)
        canvas.alpha_composite(frame,(l.radar_x,l.radar_y))
        mini=self._approximate_radar(world)
        # The minimap interior is a provisional map computed from packets.
        mask=Image.new('L',(200,200),0)
        ImageDraw.Draw(mask).ellipse((35,35,165,165),fill=255)
        mini.putalpha(Image.composite(mini.getchannel('A'),Image.new('L',(200,200),0),mask))
        canvas.alpha_composite(mini,(l.radar_x,l.radar_y))
        self.ui_draws['sidebar_minimap']+=1

    def _status(self, canvas, world):
        l=self.layout
        bar=self.gumps.get(0x803)
        canvas.alpha_composite(bar,(l.status_x,l.status_y))
        red=self.gumps.get(0x805);blue=self.gumps.get(0x806)
        for typ,row in ((0xa1,0),(0xa2,1),(0xa3,2)):
            x=l.status_x+34;y=l.status_y+12+13*row
            canvas.alpha_composite(red,(x,y))
            vital=world.vitals.get((world.player_serial,typ))
            if vital is None and typ==0xa1 and world.player.hits_max>0:
                vital=(world.player.hits,world.player.hits_max,0)
            if vital is not None:
                current,maximum,_=vital
                if maximum:
                    visible=round(blue.width*max(0,min(1,current/maximum)))
                    if visible:
                        canvas.alpha_composite(blue.crop((0,0,visible,blue.height)),(x,y))
                    self.ui_draws['sidebar_vitals_from_packets_or_snapshot']+=1
            else:
                self.ui_draws['sidebar_unknown_vital']+=1
        self.ui_draws['sidebar_status_background']+=1

    def _journal_sidebar(self, canvas, world, t_ms):
        l=self.layout
        # Render into a strictly clipped off-screen journal region, so even
        # an unusually long uninterrupted word cannot touch the playfield.
        panel=Image.new('RGBA',(l.journal_width,l.journal_height),(0,0,0,0))
        d=ImageDraw.Draw(panel)
        # Recorded speech only. Client-only messages are not reconstructible.
        recent=[text for ms,text in world.chat if 0<=t_ms-ms<=11_000]
        if not recent:return
        lines=[];font=9
        max_width=l.journal_width-8
        for value in recent[-12:]:
            line=''
            for word in value.split():
                maybe=(line+' '+word).strip()
                if self.classic_fonts:
                    measured=self.classic_fonts.text_mask(font,maybe).width
                else:
                    measured=len(maybe)*7
                if line and measured>max_width:
                    lines.append(line);line=word
                else:line=maybe
            if line:lines.append(line)
        total=min(len(lines),l.journal_height//18)
        for idx,line in enumerate(lines[-total:]):
            y=idx*18
            color=(99,193,94,255) if line.startswith(('System:','Party:')) else (217,212,199,255)
            if self.classic_fonts:
                self.classic_fonts.draw(panel,line,0,y,font=font,color=color,shadow=True)
                self.ui_draws['sidebar_original_font_lines']+=1
            else:
                d.text((0,y),line,fill=color)
                self.ui_draws['sidebar_fallback_font_lines']+=1
        canvas.alpha_composite(panel,(l.journal_x,l.journal_y))


def layout_as_dict(layout:ClientLayout):
    return asdict(layout)
