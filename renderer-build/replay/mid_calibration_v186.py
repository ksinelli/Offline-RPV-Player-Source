"""Conservative Defiance movement inference. Original RPV is never edited.
Only insert an extra same-heading command after a recorded turn, with a unique
minimal turn/step reclassification supported by independent landmarks and an
absolute checkpoint. Never suppress recorded packets or invent a path.
"""
from collections import Counter
from itertools import combinations
from pathlib import Path
import hashlib,json,struct,zlib
import calibration_rpv_reader_v185 as reader
from calibration_v185 import parse_profile,prepare as prepare_start
from calibration_shadow_v185 import OFFSETS
from calibration_spatial_v185 import audit
from repeated_landmark_audit import summarize


def choose(case):
    start,end=case['start'],case['end']; votes=case['landmark_votes']; strips=case['baseline_strips']; cmds=case['movement_commands']
    def reject(reason):return dict(interval=case['interval'],status='unchanged',reason=reason)
    if not start or any(start['residual']) or end['op']!='0x77':return reject('Requires exact preceding anchor and ordinary mobile-update endpoint')
    residual=tuple(end['residual'])
    if not 0<max(map(abs,residual))<=2:return reject('Residual outside small correction bound')
    if len(votes)<12 or len(strips)<6 or len({v['t_ms'] for v in votes})<8:return reject('Too few independent observations')
    for axis,sides in enumerate(('WE','NS')):
        relevant=[v for v in votes if v['axis']=='xy'[axis]]
        for side in sides:
            if sum(v['side']==side and v['offset']==residual[axis] for v in relevant)<2:return reject('Opposite edges do not independently confirm endpoint residual')
        if any(v['offset'] not in (0,residual[axis]) for v in relevant):return reject('Conflicting landmark offsets')
        if residual[axis] and sum(s['axis']=='xy'[axis] and s['offset']==residual[axis] for s in strips)<3:return reject('Too few corroborating multi-tile strips')
    # Test BOTH step->turn and turn->step over the whole interval, not just early commands.
    # A candidate is accepted only if the globally minimal <=2-flip solution is unique.
    if len(cmds)>250:return reject('Interval exceeds bounded search')
    constraints=sorted([(v['t_ms'],'xy'.index(v['axis']),v['offset']) for v in votes+strips])
    def delta(c):
        dx,dy=OFFSETS[c['direction']&7];return (-dx,-dy) if c['stepped'] else (dx,dy)
    ds=[delta(c) for c in cmds]; solutions=[]
    for n in (1,2):
        for ids in combinations(range(len(cmds)),n):
            if tuple(sum(ds[i][a] for i in ids) for a in (0,1))!=residual:continue
            if not all(sum(ds[i][a] for i in ids if cmds[i]['t_ms']<=t)==v for t,a,v in constraints):continue
            solutions.append(ids)
            if len(solutions)>1:return reject('Multiple minimal explanations')
        if solutions:break
    if not solutions:return reject('No bounded solution consistent with all observations')
    chosen=[cmds[i] for i in solutions[0]]
    if any(c['stepped'] or c['direction']>7 for c in chosen):return reject('Solution requires unsupported change to recorded step or running flag')
    if any(sum(k['t_ms']==c['t_ms'] for k in cmds)!=1 for c in chosen):return reject('Ambiguous same-time command ordering')
    return dict(interval=case['interval'],status='apply',reason='Unique minimal insertion hypothesis, corroborated by strips and opposing landmarks',residual=list(residual),start_ms=start['t_ms'],end_ms=end['t_ms'],votes=len(votes),strips=len(strips),insertions=[dict(index=c['index'],t_ms=c['t_ms'],direction=c['direction']) for c in chosen])


def analyze(source):
    info=reader.inspect(source)
    if info['format_version']!=4 or not info['md5_valid'] or info['shard'].strip().casefold()!='defiance uor':raise ValueError('Unsupported recording or checksum')
    summary=summarize(source)
    result=dict(status='unchanged',reason='',recording=Path(source).name,source_sha256=hashlib.sha256(reader.read_bounded(source)).hexdigest(),packet_count=summary['packet_count'],control_votes=summary['control_votes'],control_matches=summary['control_matches'],decisions=[],insertions=[])
    if not summary['clock_valid'] or summary['clock_anomalies']:result['reason']='Anomalous recording clock';return result
    if summary['control_votes']<30 or summary['control_matches']!=summary['control_votes']:result['reason']='Independent landmark controls insufficient or inconsistent';return result
    result['decisions']=[choose(c) for c in summary['candidates']]
    result['insertions']=[p for d in result['decisions'] if d['status']=='apply' for p in d['insertions']]
    if result['insertions']:result.update(status='apply',reason='Evidence-gated movement corrections')
    else:result['reason']='No supported mid-recording correction'
    return result


def write_copy(source,dest,result):
    source,dest=Path(source),Path(dest)
    if source.resolve()==dest.resolve() or dest.exists():raise ValueError('Refusing overwrite')
    original=reader.read_bounded(source); info=reader.inspect(source);length,parsed=parse_profile(info)
    if hashlib.sha256(original).hexdigest()!=result['source_sha256'] or not info['md5_valid'] or parsed['total_ms']>info['duration_ms']:raise ValueError('Source changed or invalid')
    inserts={c['index']:c for c in result['insertions']}
    if not inserts or len(inserts)!=len(result['insertions']):raise ValueError('Missing or duplicate insertions')
    raw=info['raw']; out=bytearray(raw[:info['packet_data_offset']]); expected=[]; synthetic=set(); old=[]
    for i,e in enumerate(parsed['events']):
        b=raw[e['raw_offset']:e['raw_offset']+e['packet_size']];p=(e['time_ms'],b)
        out.extend(struct.pack('<I',e['delay_ms']));out.extend(b);old.append(p);expected.append(p)
        if i in inserts:
            c=inserts[i]
            if b!=bytes([0x97,c['direction']]) or e['time_ms']!=c['t_ms']:raise ValueError('Packet identity mismatch')
            synthetic.add(len(expected));expected.append(p);out.extend(b'\0\0\0\0'+b)
    if len(synthetic)!=len(inserts):raise ValueError('Insertion outside packet stream')
    out.extend(struct.pack('<I',parsed['final_marker_delay_ms'])+b'\xff')
    blocks=[];pos=0;idx=29
    while idx<len(original):
        clen,ulen=struct.unpack_from('<II',original,idx);idx+=8+clen
        if idx==len(original):ulen=len(out)-pos
        b=zlib.compress(out[pos:pos+ulen]);blocks.append(struct.pack('<II',len(b),ulen)+b);pos+=ulen
    if pos!=len(out):raise ValueError('Block length mismatch')
    payload=original[17:29]+b''.join(blocks);data=original[:1]+hashlib.md5(payload).digest()+payload
    dest.parent.mkdir(parents=True,exist_ok=True)
    with dest.open('xb') as f:f.write(data)
    try:
        new=reader.inspect(dest); p=reader.parse_events(new,container_item_length=length)
        actual=[(e['time_ms'],new['raw'][e['raw_offset']:e['raw_offset']+e['packet_size']]) for e in p['events']]
        if not(new['md5_valid'] and p['complete'] and new['world']==info['world'] and new['duration_ms']==info['duration_ms'] and p['final_marker_delay_ms']==parsed['final_marker_delay_ms'] and actual==expected and [v for j,v in enumerate(actual) if j not in synthetic]==old and reader.read_bounded(source)==original):raise ValueError('Original packet/timing verification failed')
        a=audit(source,info=info,parsed=parsed);b=audit(dest,info=new,parsed=p); targets={d['interval'] for d in result['decisions'] if d['status']=='apply'}
        if len(a['anchors'])!=len(b['anchors']):raise ValueError('Anchor count changed')
        for i,(x,y) in enumerate(zip(a['anchors'],b['anchors'])):
            if i in targets:
                if y['residual']!=[0,0] or x['recorded']!=y['recorded'] or x['t_ms']!=y['t_ms']:raise ValueError('Target checkpoint not reconciled')
            elif x!=y:raise ValueError('Non-target checkpoint changed')
        key=lambda r:(r['interval'],r['t_ms'],r['axis'],r['side'],r['edge'])
        ar={key(r):r for r in a['rows']};br={key(r):r for r in b['rows']}
        # Selected turns have no original strict strip; require all old observations survive and no new mismatch.
        for k,r in ar.items():
            if k not in br:raise ValueError('Lost independent strip')
            if k[0] in targets:
                if br[k]['offset']!=0:raise ValueError('Target strip not reconciled')
            elif br[k]!=r:raise ValueError('Non-target strip changed')
        if any(k not in ar and r['offset']!=0 for k,r in br.items()):raise ValueError('New inconsistent strip')
        result.update(effective_sha256=hashlib.sha256(data).hexdigest(),effective_packet_count=len(actual),original_packets_and_times_preserved=True,verified=True)
    except Exception:
        dest.unlink(missing_ok=True);raise
    return dest


def prepare(source,session):
    """Retain verified v185 result even if mid-recording analysis fails."""
    source,session=Path(source),Path(session)
    base,start=prepare_start(source,session)
    try:
        mid=analyze(base)
        effective=write_copy(base,session/'movement-calibrated-input'/source.name,mid) if mid['status']=='apply' else base
    except Exception as exc:
        effective=base;mid=dict(status='unchanged',reason='Mid-recording calibration skipped: '+str(exc),insertions=[])
    (session/'movement_calibration_v186.json').write_text(json.dumps(mid,indent=2)+'\n',encoding='utf-8')
    return effective,start,mid
