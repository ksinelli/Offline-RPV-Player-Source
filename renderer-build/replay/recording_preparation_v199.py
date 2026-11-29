"""Shared strict packet preparation; only session-local clock repairs.
Original network bytes are retained. Legacy clip generation remains installed code.
"""
from pathlib import Path
import hashlib,json,struct,zlib
import calibration_rpv_reader_v185 as reader
from calibration_v185 import parse_profile

MAX_EVENTS=2_000_000
MAX_NEGATIVE_MS=300_000

def strict_profile(info):
    if not info.get('md5_valid'): raise ValueError('Invalid RPV checksum')
    length,p=parse_profile(info)
    if len(p['events'])>MAX_EVENTS: raise ValueError('Too many recorded packets')
    if info['raw'][-1:]!=b'\xff' or p['final_marker_delay_ms'] is None: raise ValueError('Missing RPV stop marker')
    return length,p

def require_clock(info,p):
    duration=info['duration_ms']
    if any(e['delay_ms']>=2**31 for e in p['events']) or p['total_ms']>duration:
        raise ValueError('Invalid RPV clock; use session clock preparation before creating tape')
    return p

def read_recording(path):
    info=reader.inspect(path);length,p=strict_profile(info)
    require_clock(info,p)
    return info,length,p

def packet_bytes(info,p):
    raw=info['raw']
    return (raw[e['raw_offset']:e['raw_offset']+e['packet_size']] for e in p['events'])

def prepare_clock(source,session):
    source=Path(source);session=Path(session)
    original=reader.read_bounded(source); info=reader.inspect(source);length,p=strict_profile(info)
    bad=[(i,e) for i,e in enumerate(p['events']) if e['delay_ms']>=2**31]
    audit={'policy':'original_recorded_delays','source_sha256':hashlib.sha256(original).hexdigest(),
           'original_duration_ms':info['duration_ms'],'effective_duration_ms':info['duration_ms'],
           'container_item_length':length,'packet_count':len(p['events'])}
    if not bad:
        require_clock(info,p)
        audit['effective_sha256']=audit['source_sha256'];return source,audit
    # Narrow recovery: one signed-negative discontinuity, all other delays valid,
    # signed arithmetic consistent with the header, positive remaining timeline.
    if len(bad)!=1:raise ValueError('Multiple negative clock discontinuities; unsupported recovery')
    i,e=bad[0];signed=e['delay_ms']-2**32;final=p['final_marker_delay_ms'];header=info['duration_ms']
    signed_total=p['total_ms']-2**32
    corrected_last=p['total_ms']-e['delay_ms']
    if not (i>0 and -MAX_NEGATIVE_MS<=signed<0 and 0<=signed_total<=header and
            0<=final<2**31 and corrected_last+final<=header+abs(signed)):
        raise ValueError('Clock discontinuity not eligible for conservative recovery')
    duration=max(header,corrected_last+final)
    if duration>0xffffffff:raise ValueError('Recovered duration exceeds RPV header limit')
    raw=bytearray(info['raw']);off=e['raw_offset']-4
    if struct.unpack_from('<I',raw,off)[0]!=e['delay_ms']:raise ValueError('Clock repair offset mismatch')
    struct.pack_into('<I',raw,off,0)
    chunks=[];pos=0;at=29
    while at<len(original):
        clen,ulen=struct.unpack_from('<II',original,at);at+=8+clen
        c=zlib.compress(raw[pos:pos+ulen]);pos+=ulen
        chunks.append(struct.pack('<II',len(c),ulen)+c)
    if pos!=len(raw):raise ValueError('Clock repair block mismatch')
    payload=original[17:25]+struct.pack('<I',duration)+b''.join(chunks)
    dest=session/'clock-recovered-input'/source.name
    dest.parent.mkdir(parents=True,exist_ok=True)
    with dest.open('xb') as f:f.write(original[:1]+hashlib.md5(payload).digest()+payload)
    try:
        ni,nl,np=read_recording(dest)
        if nl!=length or ni['world']!=info['world'] or ni['raw']!=raw or len(np['events'])!=len(p['events']):raise ValueError('Recovered stream identity mismatch')
        for j,(before,after) in enumerate(zip(p['events'],np['events'])):
            expected_delay=0 if j==i else before['delay_ms']
            if (after['delay_ms']!=expected_delay or before['raw_offset']!=after['raw_offset'] or before['packet_size']!=after['packet_size'] or before['packet_id']!=after['packet_id']):raise ValueError('Unexpected packet change in clock recovery')
        if ni['raw'][:off]!=info['raw'][:off] or ni['raw'][off+4:]!=info['raw'][off+4:] or reader.read_bounded(source)!=original:raise ValueError('Unexpected source or payload mutation')
        audit.update(policy='single_negative_delay_zeroed',packet_index=i,raw_delay_offset=off,original_unsigned_delay_ms=e['delay_ms'],original_signed_delay_ms=signed,replacement_delay_ms=0,
                     original_raw_last_ms=p['total_ms'],effective_last_ms=np['total_ms'],effective_duration_ms=duration,effective_sha256=hashlib.sha256(reader.read_bounded(dest)).hexdigest(),packet_bytes_unchanged=True,snapshot_unchanged=True)
        return dest,audit
    except Exception:
        dest.unlink(missing_ok=True);raise

def legacy_parse_events(info, *, max_events=None):
    """In-process bridge retaining the old inspector API. No installed files edited."""
    length,p=strict_profile(info);require_clock(info,p)
    if max_events is None:return p
    return reader.parse_events(info,max_events=max_events,container_item_length=length)

def install_legacy_bridge(module):
    if not callable(getattr(module,'parse_events',None)):raise ValueError('Installed inspector has no compatible parser entry point')
    module.parse_events=legacy_parse_events

def verify_legacy_clip(env,info,p,source_sha):
    """Check the *actual* files about to be consumed by the native renderer.
    Legacy scene generation may run in another process; never assume the bridge reached it.
    """
    clip=Path(env['CUO_RPV_CLIP']).read_bytes(); bootstrap=Path(env['CUO_RPV_BOOTSTRAP']).read_bytes()
    if hashlib.sha256(clip).hexdigest().lower()!=env['CUO_RPV_CLIP_SHA256'].lower():raise ValueError('Legacy clip checksum mismatch')
    boot=json.loads(bootstrap); c=json.loads(clip)
    if boot['recording_sha256'].lower()!=source_sha.lower() or c['bootstrap_sha256'].lower()!=hashlib.sha256(bootstrap).hexdigest():raise ValueError('Legacy bootstrap does not match effective recording')
    if c['schema']!='offline-rpv-native-clip/1' or c['start_ms']!=0 or boot['time_ms']!=0:raise ValueError('Unexpected legacy clip or bootstrap start')
    start=c['initial_packet_index']; events=c['events']; raw=p['events']
    if type(start)!=int or not 0<=start<=len(raw) or len(events)+start!=len(raw):raise ValueError('Legacy clip packet count or initial index mismatch')
    if any(e['time_ms']!=0 for e in raw[:start]):raise ValueError('Legacy clip skipped nonzero-time packets')
    if not max(1,p['total_ms'])<=c['end_ms']<=info['duration_ms']:raise ValueError('Legacy clip duration incompatible with native tape')
    for j,(e,r) in enumerate(zip(events,raw[start:]),start):
        if e['index']!=j or e['kind']!='delta' or e['time_ms']!=r['time_ms'] or e['packet_id']!=int(r['packet_id'],16):raise ValueError(f'Legacy clip/native tape divergence at packet {j}')
    return {'verified':True,'clip_events':len(events),'initial_packet_index':start,'clip_end_ms':c['end_ms'],'native_last_ms':p['total_ms']}
