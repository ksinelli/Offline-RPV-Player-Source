"""Packet-backed status and speech overlay. Preserve input deltas and original text."""
import argparse, collections, hashlib,json
from pathlib import Path
from rpv_inspector import inspect,parse_events
SPELLS={'Teleport':'Rel Por','Wall of Stone':'In Sanct Ylem','Cure':'An Nox','Heal':'In Mani','Poison':'In Nox','Energy Bolt':'Corp Por','Greater Heal':'In Vas Mani','Dispel Field':'An Grav','Harm':'An Mani','Explosion':'Vas Ort Flam','Mind Blast':'Por Corp Wis','Magic Arrow':'In Por Ylem','Weaken':'Des Mani','Poison Field':'In Nox Grav','Magic Trap':'In Jux','Arch Protection':'Vas Uus Sanct','Strength':'Uus Mani','Feeblemind':'Rel Wis','Clumsy':'Uus Jux','Magic Reflection':'In Jux Sanct','Meteor Swarm':'Flam Kal Des Ylem','Bless':'Rel Sanct','Fireball':'Vas Flam','Earthquake':'In Vas Por'}
OPS={0x11,0x1c,0xae,0xc1,0xcc}
def u(b,i,n=2):return int.from_bytes(b[i:i+n],'big')
def ascii0(b):return b.split(b'\0',1)[0].decode('latin1')
def utf(b,enc):
    if len(b)%2:raise ValueError('Odd Unicode payload')
    return b.decode(enc,errors='replace').split('\0',1)[0]
def decode(b):
    if len(b)<3 or b[0] not in OPS or u(b,1)!=len(b):raise ValueError('Invalid packet')
    op=b[0];s=u(b,3,4)
    if op==0x11:
        if len(b)<43:raise ValueError('Short status')
        d=dict(serial=s,name=ascii0(b[7:37]),hits=u(b,37),hits_max=u(b,39),status_type=b[42],raw_hex=b.hex())
        if b[42] in (1,2,3,4,5,6):
            if len(b)<58:raise ValueError('Short extended status')
            d.update(stamina=u(b,50),stamina_max=u(b,52),mana=u(b,54),mana_max=u(b,56))
        return 'recorded_status',d
    if len(b)<44:raise ValueError('Short message')
    d=dict(serial=s,graphic=u(b,7),type=b[9],hue=u(b,10),font=u(b,12),unicode=op!=0x1c,raw_hex=b.hex(),language='',affix='',affix_flags=0)
    if op==0x1c:d.update(name=ascii0(b[14:44]),text=ascii0(b[44:]))
    elif op==0xae:
        if len(b)<48:raise ValueError('Short Unicode message')
        d.update(name=ascii0(b[18:48]),text=utf(b[48:],'utf-16-be'),language=ascii0(b[14:18]))
    elif op==0xc1:
        if len(b)<48:raise ValueError('Short cliloc')
        d.update(name=ascii0(b[18:48]),cliloc=u(b,14,4),arguments=utf(b[48:],'utf-16-le'))
    else:
        if len(b)<50:raise ValueError('Short affix message')
        i=b.index(b'\0',49)
        d.update(name=ascii0(b[19:49]),cliloc=u(b,14,4),affix_flags=b[18],affix=ascii0(b[49:i]),arguments=utf(b[i+1:],'utf-16-be'))
    if d['type']==10 and d.get('text','').startswith('[') and d['text'].endswith(']'):
        words=SPELLS.get(d['text'][1:-1]);
        if words:d['power_words']=words
    return 'recorded_message',d

def bind(clip,info,parsed):
    if not info['md5_valid'] or not parsed['complete'] or parsed['error']:raise ValueError('Invalid recording')
    first=clip['initial_packet_index'];events=parsed['events'];out=[]
    if len(events)-first!=len(clip['events']) or info['duration_ms']!=clip['end_ms']:raise ValueError('Length mismatch')
    for i,e in enumerate(clip['events'],first):
        r=events[i];o=r['raw_offset'];b=info['raw'][o:o+r['packet_size']]
        if (i,r['time_ms'],b[0])!=(e['index'],e['time_ms'],e.get('recorded_packet_id',e['packet_id'])):raise ValueError('Packet mismatch')
        if b[0] in OPS:
            k,v=decode(b);e[k]=v;out.append(dict(index=i,time_ms=e['time_ms'],kind=k,**v))
    return out

def verify(base,clip):
    if {k:v for k,v in base.items() if k!='events'}!={k:v for k,v in clip.items() if k!='events'} or len(base['events'])!=len(clip['events']):raise ValueError('Metadata mismatch')
    for a,b in zip(base['events'],clip['events']):
        keys={'recorded_status','recorded_message'}
        if a!={k:v for k,v in b.items() if k not in keys}:raise ValueError('Existing event changed')
        op=a.get('recorded_packet_id',a['packet_id']);payload=keys&b.keys()
        if op not in OPS:
            if payload:raise ValueError('Unexpected payload')
            continue
        if len(payload)!=1:raise ValueError('Missing payload')
        k=next(iter(payload));raw=bytes.fromhex(b[k]['raw_hex'])
        if raw[0]!=op or decode(raw)!=(k,b[k]):raise ValueError('Evidence mismatch')

def audit(manifest,boot,clip):
    p=boot['world']['player_serial'];names={m['serial']:m['name'] for m in boot['world']['mobiles'] if m['name']};status=[e for e in manifest if e['kind']=='recorded_status'];messages=[e for e in manifest if e['kind']=='recorded_message'];bodies={}
    for e in clip['events']:
        for m in e['mobiles_upsert']:
            if m['body']==777:bodies.setdefault(m['serial'],dict(time_ms=e['time_ms'],**{k:m[k] for k in ('serial','body','hue','flags','x','y','z','name','equipment')}))
    for e in status:
        if e['name']:names[e['serial']]=e['name']
    return dict(status_packets=len(status),extended=sum('mana' in e for e in status),status_names=names,message_packets=len(messages),message_types=dict(collections.Counter(hex(bytes.fromhex(e['raw_hex'])[0]) for e in messages)),power_words=sum('power_words' in e for e in messages),local_poison=[{k:e[k] for k in ('time_ms','cliloc','hue')} for e in messages if e['serial']==p and 1042857<=e.get('cliloc',0)<=1042861],local_death_status=[e for e in status if e['serial']==p and e['hits']==0],body777_first_observations=list(bodies.values()))

def main():
    ap=argparse.ArgumentParser();ap.add_argument('rpv',type=Path);ap.add_argument('clip',type=Path);ap.add_argument('bootstrap',type=Path);ap.add_argument('out',type=Path);a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    base=json.loads(a.clip.read_bytes());clip=json.loads(a.clip.read_bytes());info=inspect(a.rpv);m=bind(clip,info,parse_events(info));verify(base,clip);boot=json.loads(a.bootstrap.read_bytes());r=audit(m,boot,clip);r['packets']=len(clip['events']);r['base_sha256']=hashlib.sha256(a.clip.read_bytes()).hexdigest();r['recording_sha256']=hashlib.sha256(a.rpv.read_bytes()).hexdigest();out=(json.dumps(clip,separators=(',',':'),sort_keys=True)+'\n').encode();(a.out/'clip_status_text.json').write_bytes(out);r['clip_sha256']=hashlib.sha256(out).hexdigest();(a.out/'report.json').write_text(json.dumps(r,indent=2)+'\n');print({k:v for k,v in r.items() if not isinstance(v,(list,dict))});print(r['message_types']);print('names',r['status_names']);print('local poison',len(r['local_poison']));print('body777',r['body777_first_observations'])
if __name__=='__main__':main()
