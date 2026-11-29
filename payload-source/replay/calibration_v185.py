"""Defiance-only, evidence-gated starting XY calibration. No route edits.
The calibration reader is independent of the installed player's normal parser.
If evidence is insufficient, keep the original path. All decisions auditable.
"""
from collections import Counter
from pathlib import Path
import hashlib, json, struct, zlib
import calibration_rpv_reader_v185 as reader
from calibration_spatial_v185 import audit

RADIUS=18
MAX_OFFSET=6
MAX_OPENING_MS=25000
EARLIEST_MS=5000
MIN_PER_SIDE=2
MIN_AXIS=6
MIN_TOTAL=16
MIN_CONTROL=30
MIN_AXIS_AGREEMENT=.85
MIN_CONTROL_AGREEMENT=.98


def parse_profile(info):
    # A 21-byte container item variant occurs in the older Lolatu recording.
    # Require a unique complete parse, or identical parses when no 0x25 exists.
    good=[]
    for length in (20,21):
        p=reader.parse_events(info,container_item_length=length)
        if p['complete'] and not p['error'] and p['events']:
            good.append((length,p))
    if not good: raise ValueError('No complete supported packet layout')
    if len(good)>1 and good[0][1]['events']!=good[1][1]['events']:
        raise ValueError('Ambiguous packet layout')
    return good[0]


def decision(a,*,clock_ok=True):
    controls={z['interval'] for z in a['anchors'] if z['residual']==[0,0] and z['interval']!=0}
    control=[z for z in a['rows'] if z['interval'] in controls]
    control_match=sum(z['offset']==0 for z in control)
    opening=[z for z in a['rows'] if z['interval']==0 and z['t_ms']<=MAX_OPENING_MS]
    result={'offset':[0,0],'status':'unchanged','reason':'','radius_hypothesis':RADIUS,
        'opening_strips':len(opening),'control_strips':len(control),'control_matches':control_match,
        'axes':{},'first_anchor':a['anchors'][0] if a['anchors'] else None,
        'all_strips':len(a['rows']),'all_zero_offset_strips':sum(z['offset']==0 for z in a['rows'])}
    # Inspect axes separately. Each direction must independently corroborate the same offset.
    proposed=[];failures=[]
    for axis,sides in [('x','WE'),('y','NS')]:
        axis_rows=[z for z in opening if z['axis']==axis]
        counts=Counter(z['offset'] for z in axis_rows)
        mode,n=counts.most_common(1)[0] if counts else (0,0)
        support=[z for z in axis_rows if z['offset']==mode]
        side_counts={side:sum(z['side']==side for z in support) for side in sides}
        result['axes'][axis]={'candidate':mode,'matching':n,'total':len(axis_rows),'support_by_side':side_counts,
            'first_support_ms':min((z['t_ms'] for z in support),default=None),'histogram':dict(counts)}
        if (len(axis_rows)<MIN_AXIS or not n or n/len(axis_rows)<MIN_AXIS_AGREEMENT or
                min(side_counts.values())<MIN_PER_SIDE or abs(mode)>MAX_OFFSET or
                min((z['t_ms'] for z in support),default=MAX_OPENING_MS)>EARLIEST_MS):
            failures.append(axis)
        proposed.append(mode)
    if not clock_ok:result['reason']='Nonmonotonic/out-of-header recording clock; calibration skipped'
    elif not result['first_anchor']:result['reason']='No recorded absolute checkpoint'
    elif len(control)<MIN_CONTROL or control_match/len(control)<MIN_CONTROL_AGREEMENT:result['reason']='Insufficient independent range controls'
    elif len(opening)<MIN_TOTAL or failures:result['reason']='Insufficient consistent two-axis opening evidence'
    elif proposed==[0,0]:result['reason']='Opening evidence supports original XY'
    else:
        # Do not change an exact first checkpoint or make its horizontal residual worse.
        residual=result['first_anchor']['residual']
        if max(abs(v) for v in residual)<=max(abs(v-d) for v,d in zip(residual,proposed)):
            result['reason']='First recorded checkpoint does not support improvement'
        else:result.update(offset=proposed,status='apply',reason='Corroborated opening strips and independent exact-checkpoint controls')
    return result


def analyze(source):
    info=reader.inspect(source)
    if info['format_version']!=4 or not info['md5_valid']: raise ValueError('Unsupported format or invalid checksum')
    if info['shard'].strip().casefold()!='defiance uor':raise ValueError('Range model is validated only for Defiance UOR')
    length,p=parse_profile(info)
    a=audit(source,info=info,parsed=p)
    clock_ok=p['total_ms']<=info['duration_ms'] and all(e['delay_ms']<=info['duration_ms'] for e in p['events'])
    result=decision(a,clock_ok=clock_ok)
    player=reader.parse_world_snapshot(info)['player_start']
    result.update(recording=Path(source).name,original_xy=[player['x'],player['y']],packet_count=len(p['events']),container_item_length=length,clock_ok=clock_ok,source_sha256=hashlib.sha256(reader.read_bounded(source)).hexdigest(),
                  candidate_intervals=[{'interval':i,'axes':dict(Counter((z['axis']+':'+str(z['offset'])) for z in a['rows'] if z['interval']==i and z['offset']))} for i in sorted({z['interval'] for z in a['rows'] if z['offset'] and z['interval']!=0})])
    result['effective_xy']=[x+d for x,d in zip(result['original_xy'],result['offset'])]
    return result


def write_copy(source,destination,result):
    source=Path(source);destination=Path(destination)
    if result['status']!='apply' or result['offset']==[0,0]:raise ValueError('No approved correction')
    if source.resolve()==destination.resolve() or destination.exists():raise ValueError('Refusing to overwrite any file')
    original=reader.read_bounded(source);info=reader.inspect(source)
    if hashlib.sha256(original).hexdigest()!=result['source_sha256'] or not info['md5_valid']:raise ValueError('Source changed since analysis')
    raw=bytearray(info['raw']);w=info['packet_data_offset']-len(info['world']);p=reader.parse_world_snapshot(info)['player_start']
    if struct.unpack_from('<Iii',raw,w)!=(int(p['serial'],16),*result['original_xy']):raise ValueError('Snapshot identity changed')
    struct.pack_into('<ii',raw,w+4,*result['effective_xy'])
    chunks=[];off=29;pos=0
    while off<len(original):
        clen,ulen=struct.unpack_from('<II',original,off);off+=8+clen
        compressed=zlib.compress(raw[pos:pos+ulen]);pos+=ulen
        chunks.append(struct.pack('<II',len(compressed),ulen)+compressed)
    if pos!=len(raw):raise ValueError('Unexpected block size')
    payload=original[17:29]+b''.join(chunks)
    destination.parent.mkdir(parents=True,exist_ok=True)
    with destination.open('xb') as f:f.write(original[:1]+hashlib.md5(payload).digest()+payload)
    try:
        out=reader.inspect(destination)
        if not out['md5_valid'] or out['raw']!=raw or out['raw'][:w+4]!=info['raw'][:w+4] or out['raw'][w+12:]!=info['raw'][w+12:]:raise ValueError('Copy verification failed')
        if reader.read_bounded(source)!=original:raise ValueError('Original changed during calibration')
        result['effective_sha256']=hashlib.sha256(reader.read_bounded(destination)).hexdigest()
        result['identical_packet_stream']=True
    except Exception:
        destination.unlink(missing_ok=True);raise
    return destination


def prepare(source,session):
    """Fail closed to ordinary playback; no changes to user recording or renderer."""
    source=Path(source);session=Path(session)
    try:
        result=analyze(source)
        effective=write_copy(source,session/'calibrated-input'/source.name,result) if result['status']=='apply' else source
    except Exception as exc:
        result={'status':'unchanged','offset':[0,0],'recording':source.name,'reason':'Calibration skipped: '+str(exc)}
        effective=source
    (session/'spatial_calibration_v185.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    return effective,result

if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser();ap.add_argument('recordings',nargs='+',type=Path);ap.add_argument('--out',type=Path,required=True);args=ap.parse_args()
    rows=[analyze(p) for p in args.recordings];args.out.write_text(json.dumps(rows,indent=2)+'\n');print(json.dumps(rows,indent=2))
