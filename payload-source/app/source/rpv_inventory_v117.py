"""Read-only inventory provenance from the legacy Razor v4 stream.
Separate from world/locomotion deltas; never sends UO requests or guesses contents.
"""
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
import hashlib, json
from pathlib import Path
def be16(b,n): return int.from_bytes(b[n:n+2],"big")
def be32(b,n): return int.from_bytes(b[n:n+4],"big")
from rpv_inspector import inspect, parse_events

ROOT=Path(__file__).resolve().parents[1]
RECORDING='11925606761f94d5f3ee80117ac0f00c686e167c42a9c85d3f6ecd205fec7e68'
CLIP_SHA='55233a7048b36b3eb87c3b2a1a4b9084e3c2c3e49b932b83cbb0a20b632c1371'
@dataclass(frozen=True)
class Entry:
    serial:int; art:int; amount:int; hue:int; x:int; y:int; parent:int; layer:int
    name:str; source:str; cursor:int

def container_records(p):
    # 19-byte legacy and 20-byte extended records; the optional grid index
    # follows Y, before the container serial. Single and bulk may differ.
    if p[0]==0x25 and len(p) in (20,21):return [p[1:]]
    if p[0]==0x3c and len(p)>=5 and be16(p,1)==len(p):
        count=be16(p,3)
        if count==0 and len(p)==5:return []
        for width in (19,20):
            if len(p)==5+width*count:return [p[i:i+width] for i in range(5,len(p),width)]
    raise ValueError('Unsupported container packet layout')

def decode_contents(p):
    rows=[]
    for r in container_records(p):
        shift=len(r)-19
        serial,parent=be32(r,0),be32(r,13+shift)
        if not serial or not parent or serial==parent: raise ValueError('Invalid container relation')
        rows.append((serial,(be16(r,4)+r[6])&0xffff,be16(r,7),be16(r,17+shift),be16(r,9),be16(r,11),parent,0))
    if len({r[0] for r in rows})!=len(rows): raise ValueError('Duplicate container item')
    return rows

class InventoryIndex:
    def __init__(self,player,items=()):
        self.player=player; self.items={};self.children=defaultdict(set); self.observed=set(); self.opens=Counter();self.gumps={};self.counts=Counter()
        for it in items:
            self.put(Entry(it.serial,it.art,it.amount,it.hue,it.x,it.y,it.parent,it.layer,it.name,'snapshot',0))
            if it.parent and not it.layer:self.observed.add(it.parent)
    def forget(self,s,recursive=False):
        if recursive:
            stack=[s];seen=set()
            while stack:
                n=stack.pop()
                if n in seen:continue
                seen.add(n);stack.extend(self.children.get(n,()))
            for n in seen:self.forget(n);self.observed.discard(n);self.gumps.pop(n,None);self.opens.pop(n,None)
            return
        old=self.items.pop(s,None)
        if old:self.children[old.parent].discard(s)
    def put(self,row):
        old=self.items.get(row.serial)
        if old and old.art!=row.art: # serial re-use or graphic identity change: do not retain stale nested contents
            for child in list(self.children.get(row.serial,())):self.forget(child,True)
            self.observed.discard(row.serial);self.gumps.pop(row.serial,None);self.opens.pop(row.serial,None)
        self.forget(row.serial);self.items[row.serial]=row;self.children[row.parent].add(row.serial)
    def equip(self,s,a,l,owner,h,c,source):
        for old in list(self.children.get(owner,())):
            if old!=s and self.items[old].layer==l and l:self.forget(old,True)
        prev=self.items.get(s);name=prev.name if prev and prev.art==a else ''
        self.put(Entry(s,a,prev.amount if prev and prev.art==a else 1,h,0,0,owner,l,name,source,c))
    def apply(self,p,c):
        op=p[0];source=f'0x{op:02x}'
        if op in (0x25,0x3c):
            rows=decode_contents(p);self.counts[source]+=1;self.counts['content_records']+=len(rows)
            for s,a,n,h,x,y,parent,l in rows:
                old=self.items.get(s);name=old.name if old and old.art==a else ''
                self.put(Entry(s,a,n,h,x,y,parent,l,name,source,c));self.observed.add(parent)
        elif op==0x1a:
            from offline_rpv import WorldState
            it=WorldState.decode_world_item(p);prev=self.items.get(it.serial)
            self.put(Entry(it.serial,it.art,it.amount,it.hue,it.x,it.y,0,0,prev.name if prev and prev.art==it.art else '',source,c))
        elif op==0x1d:
            self.forget(be32(p,1),True)
        elif op==0x2e:
            self.equip(be32(p,1),be16(p,5),p[8],be32(p,9),be16(p,13),c,source)
        elif op==0x78:
            from offline_rpv import WorldState
            owner=be32(p,3);entries=WorldState.decode_incoming_equipment(p);keep={s for s,_,_,_ in entries}
            for s in list(self.children.get(owner,())):
                if self.items[s].layer and s not in keep:self.forget(s,True)
            for s,a,l,h in entries:self.equip(s,a,l,owner,h,c,source)
        elif op==0x24:
            if len(p)!=7:raise ValueError('Unsupported open-container layout')
            s=be32(p,1);self.opens[s]+=1;self.gumps[s]=be16(p,5);self.counts[source]+=1
    def view(self):
        worn=sorted((self.items[s] for s in self.children.get(self.player,()) if self.items[s].layer),key=lambda r:(r.layer,r.serial))
        root=next((e for e in worn if e.layer==21),None)
        rows=[];seen=set()
        def walk(parent):
            for s in sorted(self.children.get(parent,())):
                if s in seen:continue
                seen.add(s); r=self.items[s];rows.append(asdict(r));walk(s)
        if root:seen.add(root.serial);walk(root.serial)
        return dict(backpack=asdict(root) if root else None,contents_observed=bool(root and root.serial in self.observed),
                    open_packets=self.opens.get(root.serial,0) if root else 0,gump_id=self.gumps.get(root.serial) if root else None,
                    items=rows,observed_containers=sorted(s for s in seen if s in self.observed),worn=[asdict(r) for r in worn])

class InventoryTrack:
    def __init__(self,data):
        if data['schema']!='offline-rpv-inventory/1':raise ValueError('Unsupported inventory track')
        self.rows=data['states']; self.cursors=[r['cursor'] for r in self.rows]; self.packet_count=data['packet_count']
        if not self.cursors or self.cursors[0]!=0 or any(a>=b for a,b in zip(self.cursors,self.cursors[1:])) or self.cursors[-1]>self.packet_count:raise ValueError('Invalid inventory cursor order')
    def at(self,cursor):
        if type(cursor)!=int or not 0<=cursor<=self.packet_count:raise ValueError('Invalid native playback cursor')
        return self.rows[bisect_right(self.cursors,cursor)-1]

def generate(path):
    from offline_rpv import read_snapshot
    info=inspect(path);parsed=parse_events(info)
    if info['format_version']!=4 or not info['md5_valid'] or not parsed['complete'] or parsed['error']:raise ValueError('Expected complete legacy v4 recording')
    player,_,items=read_snapshot(info['world']);idx=InventoryIndex(player,items.values());view=idx.view();states=[dict(cursor=0,time_ms=0,**view)];root_opens=[]
    for i,e in enumerate(parsed['events'],1):
        p=info['raw'][e['raw_offset']:e['raw_offset']+e['packet_size']]
        if p[0] not in (0x1a,0x1d,0x25,0x2e,0x3c,0x78,0x24):continue
        idx.apply(p,i);current=idx.view()
        if p[0]==0x24 and current['backpack'] and be32(p,1)==current['backpack']['serial']:root_opens.append(e['time_ms'])
        if current!=view:states.append(dict(cursor=i,time_ms=e['time_ms'],**current));view=current
    return dict(schema='offline-rpv-inventory/1',recording_sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest(),player=player,packet_count=len(parsed['events']),duration_ms=info['duration_ms'],states=states,packet_counts=dict(idx.counts),backpack_open_times_ms=root_opens)

def main():
    import argparse
    ap=argparse.ArgumentParser();ap.add_argument('rpv',type=Path);ap.add_argument('out',type=Path);a=ap.parse_args();data=generate(a.rpv)
    a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(data,separators=(',',':'))+'\n',encoding='utf-8');print({k:v for k,v in data.items() if k!='states'});print('states',len(data['states']),'max recorded contents',max(len(s['items']) for s in data['states']),'distinct backpack descendants',len({r['serial'] for s in data['states'] for r in s['items']}),'first contents',next((s['time_ms'] for s in data['states'] if s['items']),None))
if __name__=='__main__':main()
