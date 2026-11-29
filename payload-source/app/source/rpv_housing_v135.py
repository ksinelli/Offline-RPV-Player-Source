"""Lossless legacy housing evidence for raw RPV v4 native playback feeds.
Does not manufacture house components, infer grid dimensions, or change recorded deltas.
Protocol reference: https://modernuo.com/packets.html (0xD8); pinned ClassicUO
PacketHandlers.CustomHouse and Item.CheckGraphicChange. Only zlib-wrapped compressed
planes are supported here; unknown/unvalidated designs are logged and withheld.
"""
import argparse, collections, copy, hashlib, json, zlib
from pathlib import Path
from offline_rpv import WorldState
from rpv_inspector import inspect, parse_events

def decode_design(raw):
    if len(raw)<18 or raw[0]!=0xd8 or int.from_bytes(raw[1:3],'big')!=len(raw) or raw[3]!=3:
        raise ValueError('unsupported custom house header')
    serial=int.from_bytes(raw[5:9],'big')
    if not 0x40000000<=serial<0x80000000 or int.from_bytes(raw[15:17],'big')!=len(raw)-17:
        raise ValueError('invalid serial or buffer length')
    off=18; planes=[]
    for _ in range(raw[17]):
        if off+4>len(raw):raise ValueError('truncated plane header')
        tag,a,b,c=raw[off:off+4];off+=4
        mode=tag>>4;level=tag&15; size=a+((c&0xf0)<<4); compressed=b+((c&15)<<8)
        stride={0:5,1:4,2:2}.get(mode)
        if stride is None or not size or size%stride or not compressed or off+compressed>len(raw) or (mode==2 and level>8):raise ValueError('invalid plane dimensions')
        d=zlib.decompressobj()
        try: data=d.decompress(raw[off:off+compressed],size+1)
        except zlib.error as exc:raise ValueError('invalid zlib plane') from exc
        if len(data)!=size or not d.eof or d.unused_data or d.unconsumed_tail:raise ValueError('plane decompression length mismatch')
        ids=[int.from_bytes(data[j:j+2],'big') for j in range(0,size,stride)]
        planes.append(dict(mode=mode,level=level,decoded_bytes=size,compressed_bytes=compressed,slots=len(ids),nonempty=sum(i!=0 for i in ids),art_counts=dict(collections.Counter(i for i in ids if i))))
        off+=compressed
    if off!=len(raw):raise ValueError('trailing design data')
    return dict(serial=serial,revision=int.from_bytes(raw[9:13],'big'),declared_tiles=int.from_bytes(raw[13:15],'big'),planes=planes,raw_hex=raw.hex())

def bind(clip,boot,info,parsed):
    if info['format_version']!=4 or not info['md5_valid'] or not parsed['complete'] or parsed['error']:raise ValueError('validated v4 recording required')
    if clip['initial_packet_index']!=0 or clip['start_ms']!=0 or clip['end_ms']!=info['duration_ms'] or len(clip['events'])!=len(parsed['events']):raise ValueError('full recording feed required')
    active={i['serial']:i for i in boot['world']['items']};active_multis=set();multis=[];designs=[];withheld=[]
    initial_candidates=[i['serial'] for i in active.values() if not i['parent'] and 0x4000<=i['art']<0x8000]
    for n,(e,p) in enumerate(zip(clip['events'],parsed['events'])):
        raw=info['raw'][p['raw_offset']:p['raw_offset']+p['packet_size']]
        if (e['index'],e['time_ms'],e['packet_id'])!=(n,p['time_ms'],raw[0]) or 'recorded_house' in e:raise ValueError('raw event mismatch')
        for serial in e['items_remove']:active.pop(serial,None);active_multis.discard(serial)
        flagged=None
        if raw[0]==0x1a:
            try: item=WorldState.decode_world_item(raw)
            except (ValueError,IndexError):item=None
            if item and 0x4000<=item.art<0x8000:
                flagged=item
        for i in e['items_upsert']:
            if 'legacy_multi' in i:raise ValueError('already enriched')
            if flagged and i['serial']==flagged.serial:
                if i['parent'] or (i['art'],i['x'],i['y'],i['z'])!=(flagged.art,flagged.x,flagged.y,flagged.z):raise ValueError('multi mismatch')
                i['legacy_multi']=True;active_multis.add(i['serial']);multis.append(dict(index=n,time_ms=e['time_ms'],serial=i['serial'],art=i['art'],x=i['x'],y=i['y'],z=i['z']))
            elif i['serial'] in active_multis:
                # Preserve an existing classification only for an unchanged ground art.
                old=active.get(i['serial']);
                if old and not i['parent'] and old['art']==i['art']:i['legacy_multi']=True
                else:active_multis.discard(i['serial'])
            active[i['serial']]=i
        if flagged and not any(i['serial']==flagged.serial and i.get('legacy_multi') for i in e['items_upsert']):raise ValueError('recorded multi missing from feed')
        if raw[0]==0xd8:
            try: design=decode_design(raw)
            except ValueError as exc:withheld.append(dict(index=n,reason=str(exc)));continue
            s=design['serial'];row=dict(index=n,time_ms=e['time_ms'],**design,foundation=active.get(s))
            if s not in active_multis:withheld.append(dict(index=n,reason='no classified active foundation'));continue
            e['recorded_house']=dict(serial=s,revision=design['revision'],raw_hex=raw.hex());designs.append(row)
    return dict(multi_updates=multis,unique_multis=len({r['serial'] for r in multis}),designs=designs,withheld=withheld,unclassified_initial_multis=initial_candidates,packet_count=len(clip['events']))

def strip(clip):
    x=copy.deepcopy(clip)
    for e in x['events']:
        e.pop('recorded_house',None)
        for i in e['items_upsert']:i.pop('legacy_multi',None)
    return x

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('rpv',type=Path);p.add_argument('clip',type=Path);p.add_argument('bootstrap',type=Path);p.add_argument('out',type=Path);p.add_argument('--write-clip',action='store_true');a=p.parse_args()
    base=json.loads(a.clip.read_bytes());clip=copy.deepcopy(base);boot=json.loads(a.bootstrap.read_bytes());info=inspect(a.rpv)
    if boot['recording_sha256']!=hashlib.sha256(a.rpv.read_bytes()).hexdigest() or clip['bootstrap_sha256']!=hashlib.sha256(a.bootstrap.read_bytes()).hexdigest():raise ValueError('recording or bootstrap digest mismatch')
    report=bind(clip,boot,info,parse_events(info));assert strip(clip)==base
    a.out.mkdir(parents=True,exist_ok=True);(a.out/'housing_report.json').write_text(json.dumps(report,indent=2)+'\n')
    if a.write_clip:
        raw=(json.dumps(clip,separators=(',',':'),sort_keys=True)+'\n').encode()
        if len(raw)>64*1024*1024:raise ValueError('native clip exceeds size limit')
        (a.out/'clip_housing.json').write_bytes(raw)
    print({k:v for k,v in report.items() if k not in ('multi_updates','designs')},'multi updates',len(report['multi_updates']),'designs',len(report['designs']))
if __name__=='__main__':main()
