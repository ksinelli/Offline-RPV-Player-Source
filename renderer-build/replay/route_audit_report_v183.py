"""Turn native v183 TRACE lines into a small CSV+JSON report after playback.

No game files or RPVs are modified. Diagnostic output only. No change to the
actual ClassicUO movement integration, replay chronology, or saved profiles.
"""
from __future__ import annotations
from collections import Counter
from pathlib import Path
import csv,json

PREFIX_TRACE='RPV WALK v183 TRACE '
PREFIX_CP='RPV WALK v183 CHECKPOINT '
TRACE_FIELDS=('index','t','packet_dir','before','facing','after','moved',
              'native_ok','native_dir','native_xyz','agrees','redirected',
              'map_error','forced_conflicts')
CP_FIELDS=('index','t','predicted','recorded','xy_error','checked','steps',
           'map_conflicts','redirects')


def tokens(s):
    obj={}
    for part in s.split():
        if '=' not in part:continue
        k,v=part.split('=',1)
        obj[k]=v
    return obj


def generate(session):
    session=Path(session)
    log=session/'native-preview.log'
    if not log.is_file():raise FileNotFoundError(log)
    traces=[];checkpoints=[];client_version=None;client_assets=None
    with log.open(encoding='utf-8',errors='replace') as source:
        for line in source:
            if 'Client version: ' in line:
                client_version=line.split('Client version: ',1)[1].strip()
            if 'Client path: ' in line:
                client_assets=line.split('Client path: ',1)[1].strip()
            if PREFIX_TRACE in line:
                traces.append(tokens(line[line.index(PREFIX_TRACE)+len(PREFIX_TRACE):]))
            elif PREFIX_CP in line:
                checkpoints.append(tokens(line[line.index(PREFIX_CP)+len(PREFIX_CP):]))
    if not traces and not checkpoints:
        return None # User may have stopped before first recorded packet.
    csv_path=session/'route_audit_v183.csv'
    with csv_path.open('w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=TRACE_FIELDS,extrasaction='ignore')
        writer.writeheader();writer.writerows(traces)
    cp_path=session/'route_checkpoints_v183.csv'
    with cp_path.open('w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=CP_FIELDS,extrasaction='ignore')
        writer.writeheader();writer.writerows(checkpoints)
    moving=[row for row in traces if row.get('moved')=='1']
    contradictions=[row for row in moving if row.get('agrees')=='0']
    redirections=[row for row in traces if row.get('redirected')=='1']
    errors=[row for row in traces if row.get('map_error')=='1']
    summary={
        'source':'v183 native ClassicUO route audit, opt-in',
        'loaded_client_version':client_version,
        'loaded_asset_directory':client_assets,
        'movement_changed':False,
        'speed_gate_enabled':False,
        'hard_collision_veto_enabled':False,
        'window_limit_ms':35000,
        'recorded_directions_examined':len(traces),
        'v181_reconstructed_steps':len(moving),
        'native_disagreements_with_v181_steps':len(contradictions),
        'native_direction_redirections':len(redirections),
        'native_diagnostic_errors':len(errors),
        'first_disagreement':contradictions[0] if contradictions else None,
        'first_checkpoint':checkpoints[0] if checkpoints else None,
        'checkpoints':checkpoints,
        'interpretation':'The map collision results reflect the currently installed game assets; they do not prove the original Defiance path.',
        'trace_file':csv_path.name,
        'checkpoint_file':cp_path.name,
        'source_log':log.name,
    }
    (session/'route_audit_summary_v183.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8')
    return summary
