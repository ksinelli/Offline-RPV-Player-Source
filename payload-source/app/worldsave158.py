"""Conservative, read-only reconstruction of recorded legacy world-save gumps."""
import re, html, hashlib, json
from pathlib import Path
REVISION=158
SAVE=re.compile(r'\b(?:the\s+)?world\s+(?:is\s+)?saving\b|\bsaving\s+(?:the\s+)?world\b',re.I)

def read_gump(b):
    if len(b)<23 or b[0]!=0xb0 or int.from_bytes(b[1:3],'big')!=len(b):return None
    serial=int.from_bytes(b[3:7],'big');gid=int.from_bytes(b[7:11],'big')
    x=int.from_bytes(b[11:15],'big');y=int.from_bytes(b[15:19],'big')
    size=int.from_bytes(b[19:21],'big');p=21+size
    if p+2>len(b) or size>8192:return None
    layout=b[21:p].decode('ascii',errors='strict').rstrip('\0')
    n=int.from_bytes(b[p:p+2],'big');p+=2
    if n>128:return None
    texts=[]
    for _ in range(n):
        if p+2>len(b):return None
        k=int.from_bytes(b[p:p+2],'big')*2;p+=2
        if p+k>len(b):return None
        s=b[p:p+k].decode('utf-16-be',errors='strict');p+=k
        s=html.unescape(re.sub(r'<[^>]*>','',s)).strip()
        if len(s)>2048:return None
        texts.append(s)
    if p!=len(b) or not any(SAVE.search(s) for s in texts):return None
    controls=[]
    for cmd in re.findall(r'\{([^{}]+)\}',layout):
        parts=cmd.split();kind=parts[0].lower() if parts else ''
        # Read-only artwork and labels only; never dispatch buttons, URLs or replies.
        if kind not in ('resizepic','gumppic','text','htmlgump'):continue
        a=[int(v) for v in parts[1:]]
        if kind=='resizepic' and len(a)==5:cx,cy,art,w,h=a; c=dict(kind='panel',x=cx,y=cy,art=art,w=w,h=h)
        elif kind=='gumppic' and len(a)==3:cx,cy,art=a;c=dict(kind='art',x=cx,y=cy,art=art,w=64,h=64)
        elif kind=='text' and len(a)==4 and 0<=a[3]<n:cx,cy,hue,i=a;c=dict(kind='text',x=cx,y=cy,w=360,h=20,hue=hue,text=texts[i])
        elif kind=='htmlgump' and len(a)==7 and 0<=a[4]<n:cx,cy,w,h,i,_,_=a;c=dict(kind='text',x=cx,y=cy,w=w,h=h,hue=0,text=texts[i])
        else:continue
        if not (0<=c['x']<=1800 and 0<=c['y']<=1800 and 0<c['w']<=1600 and 0<c['h']<=1600 and 0<=c.get('art',0)<=65535 and 0<=c.get('hue',0)<=65535):return None
        controls.append(c)
    if not controls or not any(c['kind']=='panel' for c in controls) or not any(SAVE.search(c.get('text','')) for c in controls):return None
    # Keep original relative positions. Limit the native presentation to bounded controls.
    if len(controls)>100:return None
    return dict(id=gid,serial=serial,x=x,y=y,controls=controls)

def annotations(info,parsed):
    if not info.get('md5_valid') or not parsed.get('complete') or parsed.get('error'):raise ValueError('Invalid recording')
    result={};active=set();raw=info['raw']
    for i,e in enumerate(parsed['events']):
        pos=e['raw_offset'];b=raw[pos:pos+e['packet_size']]
        if b[0]==0xb0:
            try:g=read_gump(b)
            except (UnicodeError,ValueError,IndexError):continue
            if g:
                active.add(g['id']);result[i]=dict(action='open',**g)
        elif len(b)==13 and b[:5]==b'\xbf\x00\x0d\x00\x04':
            gid=int.from_bytes(b[5:9],'big')
            if gid in active:active.remove(gid);result[i]=dict(action='close',id=gid)
    return result

def refine(path,out,report,progress=print):
    from rpv_inspector import inspect,parse_events
    from rpv_classicuo_feed_v55 import encode_line
    path=Path(path);out=Path(out);r=dict(report)
    if hashlib.sha256(path.read_bytes()).hexdigest()!=r['recording_sha256']:raise ValueError('RPV changed')
    info=inspect(path);parsed=parse_events(info);marks=annotations(info,parsed)
    data=(out/'clip.json').read_bytes()
    if hashlib.sha256(data).hexdigest()!=r['clip_sha256']:raise ValueError('Feed changed')
    clip=json.loads(data);del data
    events=clip['events'];raw_events=parsed['events']
    if len(events)!=len(raw_events) or any(e['index']!=i or e['time_ms']!=p['time_ms'] or e['packet_id']!=int(p['packet_id'],16) for i,(e,p) in enumerate(zip(events,raw_events))):raise ValueError('Packet timeline does not match')
    for i,a in marks.items():events[i]['world_save_v158']=a
    data=encode_line(clip)
    if len(data)>128*1024*1024:raise ValueError('Feed exceeds renderer limit')
    (out/'clip.json').write_bytes(data);r['clip_sha256']=hashlib.sha256(data).hexdigest();r['world_save_revision']=REVISION;r['world_save_events']=len(marks)
    (out/'prepared.json').write_bytes(encode_line(r));progress(f'Recorded world-save notifications: {sum(a["action"]=="open" for a in marks.values())}');return r
