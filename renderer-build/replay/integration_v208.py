"""Isolated export handoff: no mutable playback state is passed to the worker."""
from dataclasses import dataclass, asdict
from pathlib import Path
import json, re, shutil, threading, time, tempfile

REQUEST='export_request_v208.txt'
SINGLETON={'map','journal','skills','statusold','statusmodern'}
KINDS=SINGLETON|{'health','customhealth','paperdoll','container'}

def read_gumps(raw):
    if raw is None:return None
    if len(raw)>32768:raise ValueError('Gump layout too large')
    lines=raw.split(b'\n')
    if lines[0]!=b'GUMPS210' or len(lines)>129:raise ValueError('Invalid gump layout')
    entries=[];seen=set()
    for line in lines[1:]:
        if not re.fullmatch(rb'[a-z]+,[0-9]+,-?[0-9]+,-?[0-9]+,[0-9]+,[01]',line):raise ValueError('Invalid gump layout row')
        kind,*fields=line.decode('ascii').split(',');serial,x,y,h,mini=map(int,fields)
        if kind not in KINDS or not 0<=serial<=0xffffffff or ((kind in SINGLETON)!=(serial==0)) or (kind,serial) in seen or abs(x)>8192 or abs(y)>8192 or not 0<=h<=8192:raise ValueError('Invalid gump layout attributes')
        seen.add((kind,serial));entries.append((kind,serial,x,y,h,mini))
    return tuple(entries)

@dataclass(frozen=True)
class Layout:
    width:int; height:int; x:int; y:int; world_width:int; world_height:int
    position:int; duration:int
    gumps:tuple|None=None
    def __post_init__(self):
        if any(type(v) is not int for v in (v for k,v in asdict(self).items() if k!='gumps')):raise ValueError('Integer layout required')
        if not 640<=self.width<=4096 or not 480<=self.height<=4096:raise ValueError('Canvas must be 640×480 to 4096×4096.')
        if not 0<=self.position<=self.duration<=86400000 or not self.duration:raise ValueError('Invalid playback position or duration')
        if min(self.x,self.y)<0 or min(self.world_width,self.world_height)<1 or self.x+self.world_width+10>self.width or self.y+self.world_height+10>self.height:raise ValueError('Viewport must fit inside the canvas')
    @property
    def canvas(self):return self.width+(self.width%2),self.height+(self.height%2)
    @classmethod
    def read(cls,path,duration):
        raw=Path(path).read_bytes()
        if len(raw)>33000:raise ValueError('Export layout too large')
        head,sep,tail=raw.partition(b'\n')
        if len(head)>200 or not re.fullmatch(rb'[0-9]+(?:,[0-9]+){7}',head):raise ValueError('Invalid export layout request')
        obj=cls(*map(int,head.split(b',')),gumps=read_gumps(tail if sep else None))
        if obj.duration!=duration:raise ValueError('Recording duration mismatch')
        return obj
    def write_worker(self,path):
        Path(path).write_text(','.join(map(str,(self.x,self.y,self.world_width,self.world_height))),encoding='ascii')

def prepare_export(parent,make_settings,env,layout,request):
    """Keep snapshot and clip references immutable; create a fresh profile and controls."""
    from export_launch_v203 import configure
    spec=request[0]
    if (spec.width,spec.height)!=layout.canvas or spec.end_ms>layout.duration:raise ValueError('Export range or dimensions disagree with captured layout')
    parent=Path(parent); job=Path(tempfile.mkdtemp(prefix='export-v208-',dir=parent))
    try:
        dst=job/'settings.json'; profiles=job/'profiles'; profiles.mkdir()
        profile=make_settings(profiles)
        dst.write_text(json.dumps(profile,indent=2),encoding='utf-8')
        path=job/'viewport-v208.txt';layout.write_worker(path)
        revised,stage=configure(env,job,dst,request)
        revised['CUO_RPV_EXPORT_LAYOUT_V208']=str(path)
        if layout.gumps is not None:
            gp=job/'gumps-v210.txt'
            gp.write_text('GUMPS210'+''.join('\n'+','.join(map(str,e)) for e in layout.gumps),encoding='ascii')
            revised['CUO_RPV_EXPORT_GUMPS_V210']=str(gp)
            revised['CUO_RPV_EXPORT_START_MS']=str(spec.start_ms)
        return job,dst,revised,stage
    except BaseException:
        shutil.rmtree(job,ignore_errors=True);raise
