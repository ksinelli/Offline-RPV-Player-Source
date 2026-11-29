"""Classic UO 0x6E animation action group translation.

Reconstructs the relevant behavior from the independently maintained OrionUO
client AnimationManager.InitIndexReplaces/GetReplacedObjectAnimation:
  - Anim1.def: low detail animals, group count 13
  - Anim2.def: people, group count 35
  - other (high detail monsters), group count 22, no .def mapping in that client
  - a matched -1/255 value selects the default walk group
  - the mapped (or raw) action is reduced modulo the group count

This is an *evidence-based client compatibility model*, not proof of the exact
2009-2012 Defiance client version or its local .def contents. No interpolation.
Reference: https://github.com/Hotride/OrionUO/blob/master/OrionUO/Managers/AnimationManager.cpp
"""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import re

# UO files use '<action> {<replacement>} <hue>'. Older test fixtures
# sometimes omit the trailing hue; allow it but require correct field boundaries.
LINE = re.compile(r'^\s*(\d+)\s*(?:\{\s*(-?\d+)\s*\}|(-?\d+))(?:\s+(-?\d+))?\s*$')


def parse_group_replacements(file: Path) -> dict[int,int]:
    """Parse Anim1/Anim2 .def action replacements with optional hue field.

    The supplied modern official files use '<action> {<group>} <hue>',
    with all hue overrides set to zero. For now we only use action remaps;
    a nonzero hue raises an error until explicitly supported.
    Last definition wins; malformed lines are never interpreted as mappings.
    """
    if not file.exists():
        return {}
    result = {}
    for text in file.read_text(encoding='utf-8-sig', errors='replace').splitlines():
        text = re.split(r'(?://|#|;)', text, maxsplit=1)[0]
        m = LINE.fullmatch(text)
        if not m:
            continue
        old = int(m.group(1)); new = int(m.group(2) if m.group(2) is not None else m.group(3))
        hue = int(m.group(4)) if m.group(4) is not None else 0
        if hue != 0:
            raise ValueError(f"Unsupported nonzero Anim*.def hue override ({hue}) in {file.name}")
        if 0 <= old <= 65535 and -1 <= new <= 255:
            result[old] = new
    return result

@dataclass(frozen=True)
class ResolvedAction:
    raw: int
    group: int
    body_class: str
    mapped_by_def: bool
    source: str

class LegacyActionResolver:
    def __init__(self, assets:Path):
        self.assets=Path(assets)
        lookup={p.name.lower():p for p in self.assets.iterdir() if p.is_file()} if self.assets.is_dir() else {}
        self.files={which:lookup.get(f'anim{which}.def') for which in (1,2)}
        self.maps={k:parse_group_replacements(v) if v else {} for k,v in self.files.items()}

    def resolve(self, body: int, raw_action: int, effective_body:int|None=None)->ResolvedAction:
        if not (0 <= raw_action <= 65535):
            raise ValueError('0x6E action must be unsigned 16-bit')
        body = body if effective_body is None else effective_body
        if body >= 400:
            klass='human';count=35;remap=self.maps[2];bank=2
        elif body >= 200:
            klass='animal';count=13;remap=self.maps[1];bank=1
        else:
            klass='monster';count=22;remap={};bank=0
        has_map=raw_action in remap
        action=remap.get(raw_action,raw_action)
        if action in (-1,255):action=0
        group=action%count
        source=(f'Anim{bank}.def' if has_map else f'client-modulo-{count}')
        return ResolvedAction(raw_action,group,klass,has_map,source)
