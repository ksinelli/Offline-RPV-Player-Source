"""Bounded reader for simple UO AnimationSequence.uop group substitutions.

Only the old-group => new-group substitutions are used. The file also contains
pose, equipment, ride, and motion-mode metadata not yet modeled here.
Source format: ClassicUO.Assets.AnimationsLoader.LoadUop()
"""
from pathlib import Path
import struct
from uo_assets import UopArchive


class AnimationSequenceRemaps:
    def __init__(self,root:Path):
        p=next((x for x in Path(root).iterdir() if x.is_file() and x.name.lower()=='animationsequence.uop'),None) if Path(root).exists() else None
        self.archive=UopArchive(p) if p else None
        self.read_count=0

    def get(self,body:int)->dict[int,int]:
        if self.archive is None or not (0<=body<=65535):return {}
        data=self.archive.get(f'build/animationsequence/{body:08d}.bin')
        if not data or len(data)<56:return {}
        embedded=struct.unpack_from('<I',data,0)[0]
        if embedded!=body:return {}
        count=struct.unpack_from('<i',data,52)[0]
        if count<0 or count>200:return {}
        self.read_count+=1
        # ClassicUO skips these special forms and keeps identity groups.
        if count in (48,68):return {}
        replacements={}
        for i in range(count):
            offset=56+i*72
            if offset+72>len(data):return {}
            old_group,frame_count,new_group=struct.unpack_from('<iIi',data,offset)
            if frame_count==0 and 0<=old_group<=79 and 0<=new_group<=99:
                replacements[old_group]=new_group
        return replacements
