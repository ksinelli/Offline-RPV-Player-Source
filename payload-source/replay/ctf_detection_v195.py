"""Recognize the recorded Defiance CtF arena from the v4 snapshot, not names.
Initial-location diagnostic only in v196; gameplay rules use live facet,
object coordinates and recorded hue.
"""
import calibration_rpv_reader_v185 as reader


# Historical source reference: DefianceUO-Pre1.10, dc760925ff916077b84d202e6d2fedb6d47b3d65
# GameRegion.cs, Felucca. Coordinate facts, not imported server code.
# A region rectangle is half-open (x <= tile < x + width).
ARENAS = (
    ("new", 4905, 1068, 200, 200),
    ("old", 5896, 393, 111, 111),
    ("Alfa/Daed", 5121, 257, 250, 250),
    ("Quake", 5294, 1063, 38, 70),
    ("Rasputin", 5387, 1188, 96, 91),
)


def arena_name(x, y):
    return next((name for name, left, top, width, height in ARENAS
                 if left <= x < left + width and top <= y < top + height), None)


def csharp_arena_expression():
    # Generate the native predicate from the same coordinate table so
    # preparation and presentation cannot disagree at an arena boundary.
    return " ||\n                ".join(
        f"(x >= {left} && x < {left + width} && y >= {top} && y < {top + height})"
        for _, left, top, width, height in ARENAS)


def classify(shard, player):
    return ('defiance' in shard.casefold() and player.get('facet') == 0
            and arena_name(player['x'], player['y']) is not None)


def detect(path):
    info = reader.inspect(path)
    if not info['md5_valid']:
        raise ValueError('RPV checksum mismatch during CtF detection')
    snap = reader.parse_world_snapshot(info)
    if not snap.get('supported') or not snap.get('snapshot_fully_decoded'):
        return dict(shard=info['shard'], ctf=False, reason='unsupported snapshot')
    p = snap['player_start']
    return dict(shard=info['shard'], ctf=classify(info['shard'], p),
                facet=p['facet'], x=p['x'], y=p['y'], z=p['z'],
                reason='recorded initial player location')
