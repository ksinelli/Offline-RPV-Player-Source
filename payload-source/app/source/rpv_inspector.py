#!/usr/bin/env python3
"""Razor PacketVideo v4 inspector. Does NOT convert/render video.
Based on historical Razor PacketRec.cs and ZLib.cs file structure.
Packet lengths initially limited to the types that occur in a 2010 recording.
"""
import argparse, collections, csv, datetime as dt, hashlib, json, struct, sys, zlib
from pathlib import Path

# Fixed UO network packet lengths are protocol-version-dependent. Extend as needed.
FIXED = {
    0x0b:7,0x1b:37,0x1d:5,0x20:19,0x21:8,0x22:3,0x23:26,0x24:7,0x25:20,
    0x27:2,0x28:5,0x29:1,0x2c:2,0x2d:17,0x2e:15,0x2f:10,0x30:5,0x31:1,
    0x33:2,0x38:7,0x4e:6,0x4f:2,0x53:2,0x54:12,0x55:1,0x5b:4,0x65:4,
    0x6c:19,0x6d:3,0x6e:14,0x70:28,0x72:5,0x73:2,0x76:16,0x77:17,
    0x7b:2,0x82:2,0x85:2,0x88:66,0x8c:11,0x90:19,0x93:99,0x95:9,
    0x97:2,0x99:26,0xa1:9,0xa2:9,0xa3:9,0xaa:5,0xaf:13,0xb9:3,
    0xba:6,0xbc:3,0xc0:36,0xc4:6,0xc7:49,0xc8:2,0xdc:9,
    0xe2:10,0xf3:24,
}
VARIABLE = set((
 0x03,0x11,0x17,0x1a,0x1c,0x3a,0x3b,0x3c,0x6f,0x71,0x74,0x78,0x7a,0x7c,0x7f,
 0x86,0x89,0x8b,0x8d,0x8f,0x92,0x94,0x96,0x98,0x9a,0x9e,0x9f,0xa5,0xa6,
 0xa8,0xa9,0xab,0xac,0xad,0xae,0xb0,0xb1,0xb2,0xb3,0xb7,0xb8,0xbd,0xbe,
 0xbf,0xc1,0xc2,0xcc,0xce,0xd0,0xd3,0xd4,0xd5,0xd6,0xd7,0xd8,0xda,
 0xdb,0xdd,0xde,0xdf,0xe0,0xe4,0xe5,0xe6,0xe7,0xe8,0xe9,0xea,0xec,0xed,
 0xee,0xf0,0xf1,0xf2,0xf4,0xf6,0xf7,0xfc,0xfd
))

class FormatError(ValueError): pass

def uint32(data, offset): return struct.unpack_from('<I',data,offset)[0]
def read_7bit(data, idx):
    result=0
    for shift in range(0,35,7):
        if idx>=len(data):raise FormatError('Truncated 7-bit integer')
        x=data[idx];idx+=1;result |= (x&0x7f)<<shift
        if x<128:return result,idx
    raise FormatError('7-bit integer too long')

def read_dotnet_string(data, idx):
    length,idx=read_7bit(data,idx)
    if length>1024 or idx+length>len(data):raise FormatError('Invalid or truncated string')
    return data[idx:idx+length].decode('utf-8','replace'),idx+length

# Provisional resource limits for untrusted RPV input. The existing per-block
# 20 MB limit is retained; these also bound actual expansion and total input.
MAX_FILE_BYTES = 128 * 1024**2
MAX_RAW_BYTES = 256 * 1024**2
MAX_BLOCKS = 100_000
MAX_EVENTS = 2_000_000

def read_bounded(path):
    with Path(path).open('rb') as stream:
        data = stream.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise FormatError('RPV compressed file size limit exceeded')
    return data

def inspect(path):
    data=read_bounded(path)
    if len(data)<37:raise FormatError('File too short for RPV header')
    version=data[0]
    if version<2 or version>4:raise FormatError(f'Unexpected RPV version {version}; this parser supports 2-4')
    checksum_valid=hashlib.md5(data[17:]).digest()==data[1:17]
    filetime=struct.unpack_from('<Q',data,17)[0]
    created=(dt.datetime(1601,1,1,tzinfo=dt.timezone.utc)+dt.timedelta(microseconds=filetime//10)).isoformat()
    duration=uint32(data,25)
    idx=29; parts=[];block_count=0;total=0
    while idx<len(data):
        if idx+8>len(data):raise FormatError(f'Truncated block header at {idx}')
        clen,ulen=struct.unpack_from('<II',data,idx);idx+=8
        if clen<1 or ulen<1 or idx+clen>len(data) or ulen>20_000_000:
            raise FormatError(f'Invalid compressed block at {idx-8}: {clen}/{ulen}')
        if block_count>=MAX_BLOCKS or total+ulen>MAX_RAW_BYTES:
            raise FormatError('RPV expanded size or block count limit exceeded')
        try:
            decoder=zlib.decompressobj()
            decoded=decoder.decompress(data[idx:idx+clen],ulen+1)
        except zlib.error as exc:
            raise FormatError(f'Invalid compressed block {block_count}') from exc
        idx+=clen
        if len(decoded)!=ulen or not decoder.eof or decoder.unconsumed_tail or decoder.unused_data:
            raise FormatError(f'Block {block_count} uncompressed size or stream boundary mismatch')
        parts.append(decoded);block_count+=1;total+=ulen
    raw=b''.join(parts)
    i=0;player,i=read_dotnet_string(raw,i);shard,i=read_dotnet_string(raw,i)
    if i+8>len(raw):raise FormatError('Truncated recording metadata')
    ip=list(raw[i:i+4]);i+=4
    world_len=uint32(raw,i);i+=4
    if world_len>len(raw)-i:raise FormatError('World-state snapshot extends beyond recording')
    world=raw[i:i+world_len];i+=world_len
    return {'file':str(path),'file_bytes':len(data),'format_version':version,'md5_valid':checksum_valid,
            'date_utc':created,'duration_ms':duration,'declared_duration_ms':duration,'compressed_blocks':block_count,
            'uncompressed_bytes':len(raw),'player':player,'shard':shard,
            'initial_world_snapshot_bytes':world_len,'packet_data_offset':i,
            'raw':raw,'world':world}

def parse_world_snapshot(info):
    """Decode the initial world scene using original Razor's v4 SaveState layout.

    World.Player: Mobile + stats/skills. Other entities: one type byte followed
    by Mobile or Item. This is not a renderer and does not process later events.
    """
    if info['format_version'] != 4:
        return {'supported': False, 'reason': 'Snapshot reader currently handles v4 only'}
    data=info['world']
    pos=0
    def take(fmt):
        nonlocal pos
        size=struct.calcsize('<'+fmt)
        if pos+size>len(data):raise FormatError('Truncated world snapshot')
        vals=struct.unpack_from('<'+fmt,data,pos)
        pos+=size
        return vals[0] if len(vals)==1 else vals
    def entity():
        serial,x,y,z,hue=take('IiiiH')
        return {'serial':f'0x{serial:08X}','x':x,'y':y,'z':z,'hue':hue}
    def mobile():
        nonlocal pos
        e=entity()
        body,direction=take('HB')
        name,pos=read_dotnet_string(data,pos)
        notoriety,flags,hit_max,hits,facet,equipment_count=take('BBHHBi')
        if not 0<=equipment_count<10000: raise FormatError('Bad equipment count')
        take(f'{equipment_count}I') if equipment_count else None
        e.update(name=name,body=body,direction=direction,
                 notoriety=notoriety,flags=flags,hits=hits,hits_max=hit_max,facet=facet)
        return e
    def item():
        nonlocal pos
        e=entity()
        art,amount,direction,flags,layer=take('HHBBB')
        name,pos=read_dotnet_string(data,pos)
        parent,count=take('Ii')
        if not 0<=count<10000:raise FormatError('Bad nested item count')
        take(f'{count}I') if count else None
        revision=take('i')
        if revision:
            packet_len=take('H')
            if pos+packet_len>len(data):raise FormatError('Truncated custom house packet')
            pos+=packet_len
        e.update(name=name,art=art,amount=amount,direction=direction,
                 layer=layer,flags=flags,parent=f'0x{parent:08X}')
        return e
    player=mobile()
    # Stats (seven ushort values, three stat lock bytes, gold, weight).
    strength,dexterity,intelligence,stamina_max,stamina,mana_max,mana=take('7H')
    take('3B');take('I');take('H')
    skill_count=take('B')
    if skill_count>100:raise FormatError('Invalid skill count')
    skills=[]
    for skill_id in range(skill_count):
        base,cap,value,lock=take('HHHB')
        skills.append(dict(id=skill_id,base=base,cap=cap,value=value,lock=lock))
    # Armor, stat cap, followers, tithe, light, features, season, map patches.
    take('HHBBibBHBB')
    # We need the last byte of that structure: map patch count.
    patch_count=data[pos-1]
    if patch_count>100:raise FormatError('Invalid map patch count')
    if patch_count:take(f'{patch_count}I')
    mobile_count=0;item_count=0;other_mobiles=[]
    while pos<len(data):
        kind=take('B')
        if kind==1:
            e=mobile();mobile_count+=1;other_mobiles.append(e)
        elif kind==0:
            item();item_count+=1
        else: raise FormatError(f'Unexpected world object type {kind} at {pos-1}')
    return {'supported':True,'player_start':player,
            'player_start_stats':{'strength':strength,'dexterity':dexterity,
                'intelligence':intelligence,'stamina':stamina,'stamina_max':stamina_max,
                'mana':mana,'mana_max':mana_max},
            'player_start_skills':skills,'other_mobile_count':mobile_count,'item_count':item_count,
            'other_mobiles_at_start':other_mobiles,'snapshot_fully_decoded':pos==len(data)}

def _parse_events(info, *, max_events=None, container_update_size=20):
    """Decode the stream; after a complete verified v4 parse, reconcile an
    understated header duration with the last recorded packet timestamp.

    Keep the raw header duration separately. Partial/invalid streams cannot
    change the effective duration. No packet timestamp or input byte changes.
    The final stop-marker delay is not assumed to be additional playback time.
    A narrowly validated backward-clock anomaly is repaired for playback by
    using a zero delay at the affected boundary. All other intervals and
    original packet bytes remain unchanged. Exact elapsed time at that
    boundary is unknowable and the repair is reported explicitly.
    """
    raw=info['raw'];i=info['packet_data_offset']
    if not 0<=i<=len(raw)-4:raise FormatError('Missing initial packet delay')
    delay=uint32(raw,i);i+=4
    events=[];counts=collections.Counter();timeline=0;error=None;terminated=False;anomalies=[]
    while i<len(raw):
        if raw[i]==0xff:
            terminated=True
            i+=1
            break
        if len(events)>=MAX_EVENTS:raise FormatError('RPV packet count limit exceeded')
        typ=raw[i]
        if typ in FIXED:
            sz=container_update_size if typ==0x25 else FIXED[typ]
        elif typ in VARIABLE:
            if i+3>len(raw):error=f'Truncated length for packet 0x{typ:02X} at {i}';break
            sz=int.from_bytes(raw[i+1:i+3],'big')
            if sz<3 or sz>50000:
                error=f'Bad variable packet length {sz} for 0x{typ:02X} at {i}';break
        else:
            error=f'Unknown packet type 0x{typ:02X} at {i} near {raw[i:i+24].hex(" ")}';break
        if sz==0 or i+sz+4>len(raw):error=f'Packet 0x{typ:02X} extends beyond recording at {i} size {sz}';break
        if delay>=0x80000000:
            anomalies.append({'event_index':len(events),'raw_offset':i-4,'raw_delay_ms':delay,'signed_delay_ms':delay-2**32})
        pkt=raw[i:i+sz];events.append({'time_ms':timeline+delay,'delay_ms':delay,'packet_id':f'0x{typ:02X}','packet_size':sz,'raw_offset':i})
        counts[typ]+=1;i+=sz
        delay=uint32(raw,i)  # delay before the following packet, or final stop marker
        i+=4
        timeline=events[-1]['time_ms']
        if max_events is not None and len(events)>=max_events:break
    if (max_events is None and terminated and i==len(raw) and error is None
            and info.get('format_version')==4 and info.get('md5_valid') is True):
        declared=info.setdefault('declared_duration_ms',info['duration_ms'])
        if anomalies:
            total_backwards=sum(-a['signed_delay_ms'] for a in anomalies)
            positive_total=timeline-sum(a['raw_delay_ms'] for a in anomalies)
            signed_total=positive_total-total_backwards
            # Conservative recovery: only for modest clock regressions within
            # an otherwise fully verified, ordinary-duration recording. Never
            # repair a negative initial delay or arbitrary huge clock values.
            if not (0<declared<0x80000000 and total_backwards<=120000
                    and 0<=signed_total<=positive_total<=0xffffffff
                    and abs(positive_total-declared)<=120000
                    and abs(signed_total-declared)<=120000
                    and all(a['event_index']>0 for a in anomalies)):
                raise FormatError(f'Packet timeline exceeds supported v4 clock range ({timeline} ms); unsafe backward clock anomaly')
            by_index={a['event_index']:a for a in anomalies}
            signed_clock=0
            for e in events:
                d=e['delay_ms']; signed_clock+=d if d<0x80000000 else d-2**32
                if signed_clock<0:
                    raise FormatError('Packet timeline exceeds supported v4 clock range; backward clock precedes recording start')
            timeline=0
            for n,e in enumerate(events):
                if n in by_index:
                    by_index[n].update(playback_delay_ms=0,playback_time_ms=timeline)
                    e['delay_ms']=0
                timeline+=e['delay_ms'];e['time_ms']=timeline
            info['timing_recovery']={'policy':'zero_delay_at_verified_backward_clock_boundary',
                'exact_boundary_timing_unknown':True,'raw_unsigned_total_ms':positive_total+sum(a['raw_delay_ms'] for a in anomalies),
                'signed_total_ms':signed_total,'recovered_last_packet_ms':timeline,'anomalies':anomalies}
        if timeline>0xffffffff:
            raise FormatError(f'Packet timeline exceeds supported v4 clock range ({timeline} ms)')
        info['duration_ms']=max(declared,timeline)
    return {'events':events,'counts':dict(sorted(((f'0x{k:02X}',v) for k,v in counts.items()))),
            'end_offset':i,'raw_bytes':len(raw),'complete':i==len(raw),'error':error,
            'total_ms':events[-1]['time_ms'] if events else 0,
            'final_marker_delay_ms':delay if i == len(raw) else None,
            'remaining_bytes':len(raw)-i}

def parse_events(info, *, max_events=None):
    """Recognize legacy and extended single-container update framing.

    RPV v4 does not identify the network protocol variant in its header.
    Preserve legacy framing when valid. Only retry extended 0x25 framing
    after a failed parse, with verified checksum, exact end marker and
    consistent item/container serials. No byte skipping.
    Bulk 0x3C framing is independent of the single-update layout.
    """
    prior_error=None
    try:
        result=_parse_events(info,max_events=max_events)
    except FormatError as exc:
        prior_error=exc;result=None
    if result is not None and not result['error'] and (result['complete'] or max_events is not None):
        return result
    if info.get('format_version')==4 and info.get('md5_valid') is True:
        trial=dict(info)
        trial['duration_ms']=trial.get('declared_duration_ms',trial['duration_ms'])
        trial.pop('timing_recovery',None)
        try:
            alt=_parse_events(trial,container_update_size=21)
            raw=trial['raw'];updates=[e for e in alt['events'] if e['packet_id']=='0x25']
            def valid_update(e):
                o=e['raw_offset'];a=int.from_bytes(raw[o+1:o+5],'big');b=int.from_bytes(raw[o+15:o+19],'big')
                return 0<a<0x80000000 and 0<b<0x80000000 and a!=b
            if (alt['complete'] and not alt['error'] and raw[-1:]==b'\xff' and updates
                    and alt['events'][-1]['raw_offset']+alt['events'][-1]['packet_size']+5==len(raw)
                    and all(valid_update(e) for e in updates)):
                if max_events is not None:
                    return _parse_events(dict(info),max_events=max_events,container_update_size=21)
                info.update(trial);info['container_update_size']=21
                return alt
        except (FormatError,struct.error):
            pass
    if prior_error is not None:raise prior_error
    return result

def cli():
    parser=argparse.ArgumentParser(description='Inspect Razor PacketVideo (.RPV) files (no client required).')
    parser.add_argument('input',type=Path)
    parser.add_argument('--json',type=Path,help='Save metadata and packet breakdown as JSON')
    parser.add_argument('--export-packets',type=Path,help='Extract the decompressed replay/timing stream into a binary file')
    parser.add_argument('--export-world',type=Path,help='Extract the initial-world snapshot into a binary file')
    parser.add_argument('--csv',type=Path,help='Export the packet timeline as CSV')
    args=parser.parse_args()
    inf=inspect(args.input)
    res=parse_events(inf)
    world=parse_world_snapshot(inf)
    if args.export_packets:args.export_packets.write_bytes(inf['raw'][inf['packet_data_offset']:])
    if args.export_world:args.export_world.write_bytes(inf['world'])
    if args.csv:
        with args.csv.open('w',newline='',encoding='utf-8') as out:
            wr=csv.DictWriter(out,fieldnames=['time_ms','delay_ms','packet_id','packet_size','raw_offset'])
            wr.writeheader();wr.writerows(res['events'])
    meta={k:v for k,v in inf.items() if k not in ('raw','world','file')}
    summary={**meta,'world_snapshot':world,'packets_parsed':len(res['events']),'packet_types':res['counts'],
             'packets_complete':res['complete'],'packet_error':res['error'],
             'packet_time_ms':res['total_ms'],
             'final_marker_delay_ms':res['final_marker_delay_ms'],
             'unparsed_bytes':res['remaining_bytes']}
    print(json.dumps(summary,indent=2))
    if args.json:
        args.json.write_text(json.dumps({**summary,'events':res['events']},indent=2),encoding='utf-8')
if __name__=='__main__':cli()
