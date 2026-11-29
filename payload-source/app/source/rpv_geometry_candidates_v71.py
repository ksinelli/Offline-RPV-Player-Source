"""A deliberately permissive geometry candidate model. Modern assets are not
historical collision proof; recorded visited surfaces override reference conflicts.
No position inferred here is automatically applied to playback."""
from collections import defaultdict
from pathlib import Path
from uo_assets import MapSource
from uo_equipment import TileDataBank
from rpv_map_geometry_v43 import dimensions_from_static_index
from offline_rpv import DIRECTIONS
IMPASSABLE=0x40; SURFACE=0x200; BRIDGE=0x400

def expand_graph(root,facet,observed,locations):
    if facet!=0:raise ValueError('Only map0 dimension inference is currently supported')
    width,height=dimensions_from_static_index(root);m=MapSource(root,facet,width,height);tiles=TileDataBank(root)
    if not tiles.ready:raise ValueError('Tiledata required')
    byxy=defaultdict(set);seen=set(locations)
    for a,bs in observed.items():seen.add(a);seen.update(bs)
    for a in seen:byxy[a[:2]].add(a[2])
    xy=set(byxy);near={(x+dx,y+dy) for x,y in xy for dx,dy in ((0,0),)+DIRECTIONS}
    blocked=defaultdict(list);added=set()
    land_size=tiles.flag_width+22;land_group=4+32*land_size
    def land_flags(art):
        if not 0<=art<512*32:return IMPASSABLE
        o=(art//32)*land_group+4+(art%32)*land_size
        return int.from_bytes(tiles.data[o:o+tiles.flag_width],'little')
    try:
        for x,y in sorted(near):
            land=m.terrain(x,y);statics=m.static_area(x,y,x,y)
            if not land:continue
            surfaces=set();lflags=land_flags(land.art_id)
            if land.art_id not in (0,1,2,0x244) and not lflags&IMPASSABLE:
                corners=[m.terrain(x+dx,y+dy) for dx,dy in [(0,0),(1,0),(0,1),(1,1)]]
                if all(c is not None for c in corners):
                    z0,z1,z2,z3=[c.z for c in corners];surfaces.add(land.z)
                    # Two diagonals, both rounding possibilities. Not a claim of historical slope calculation.
                    for a,b in [(z0,z3),(z1,z2)]:surfaces.update(((a+b)//2,-(-(a+b)//2)))
                else:surfaces.add(land.z)
            for st in statics:
                td=tiles.item(st.art_id)
                if td is None:continue
                if td.flags&IMPASSABLE:blocked[(x,y)].append((st.z,st.z+max(td.height,1)))
                if td.flags&(SURFACE|BRIDGE) and not td.flags&IMPASSABLE:
                    surfaces.add(st.z+(td.height//2 if td.flags&BRIDGE else td.height))
            for z in surfaces:
                # Ignore unobserved elevation distant from observed movement at this or adjacent tiles.
                if not any(abs(z-q)<=5 for dx,dy in ((0,0),)+DIRECTIONS for q in byxy.get((x+dx,y+dy),()) if (x+dx,y+dy,q) in seen):continue
                if any(lo<=z<hi for lo,hi in blocked[(x,y)]):continue
                if (x,y,z) not in seen:added.add((x,y,z))
        for x,y,z in added:byxy[(x,y)].add(z)
        graph=defaultdict(set,{a:set(bs) for a,bs in observed.items()});extra=0
        for x,y,z in seen|added:
            for dx,dy in DIRECTIONS:
                for zz in byxy.get((x+dx,y+dy),()):
                    b=(x+dx,y+dy,zz);a=(x,y,z)
                    if abs(zz-z)>5 or b in graph[a]:continue
                    # Unlike direct edges, inferred transitions cannot enter a blocked volume.
                    if any(lo<=zz<hi for lo,hi in blocked[b[:2]]) and b not in seen:continue
                    graph[a].add(b);extra+=1
        return graph,{'recorded_or_candidate_xyz':len(seen),'reference_added_xyz':len(added),'expanded_graph_edges':sum(map(len,graph.values())),'inferred_edges':extra,'asset_layout':tiles.format,'historical_asset_identity_verified':False,'note':'Observed endpoints and nearby modern terrain/static surface candidates; one-tile adjacency; static obstruction guard does not establish dynamic line-of-sight or historical path legality. No inferred route applied.'}
    finally:m.close()
