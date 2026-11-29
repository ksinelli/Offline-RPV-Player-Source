"""Incremental v146 visibility overlay on the cumulative v141 source.

v141.apply() already includes v140 animation lifecycle and v141 house integrity.
Reapplying either patch to the same files fails closed on its original source
anchors. Only v146's visibility changes belong here.
"""
from patch_presentation_v109 import once, sha, ADAPTER, GUARD
import patch_house_integrity_v141 as house


def patch_importer(s):
    # Require the cumulative v140/v141 changes to have already landed, rather
    # than rerunning their non-idempotent source transforms.
    for anchor in ('OfflineRecordedAnimationV140', 'cached_house_v141'):
        if anchor not in s:
            raise ValueError('v146 requires the cumulative v141 importer: missing ' + anchor)
    s = once(s, '        public void ResetSnapshot(string path)\n        {',
             '        public void ResetSnapshot(string path)\n        {\n            OfflineVisibilityV146.Reset();')
    return once(s, '            CurrentReplayTimeMs = t;',
                '            OfflineVisibilityV146.Apply(delta, PlayerSerial);\n            CurrentReplayTimeMs = t;')


def patch_view(s):
    anchor='            if (' + GUARD + ') return false;'
    if s.count(anchor) != 2: raise ValueError('Expected two v109 visibility guards')
    return s.replace(anchor, anchor + '\n            if (ClassicUO.Game.OfflineReplay.OfflineVisibilityV146.Suppress(Serial)) return false;')


def apply(fork):
    report = house.apply(fork)
    root = fork/'src/ClassicUO.Client'
    dest = root/'Game/OfflineReplay'
    helper = dest/'OfflineVisibilityV146.cs'
    if helper.exists(): raise ValueError('Visibility source already present; v146 overlay must run once')
    files = [(dest/'OfflineBootstrapWorldImporter.cs', patch_importer, 'importer_sha256'),
             (root/'Game/GameObjects/Views/MobileView.cs', patch_view, 'mobile_view_sha256')]
    # Check both anchors before writing either source file.
    updates = [(p, fn(p.read_text(encoding='utf-8-sig')), key) for p,fn,key in files]
    for p, s, key in updates:
        p.write_text(s,encoding='utf-8',newline='\n')
        report[key] = sha(p)
    helper.write_bytes((ADAPTER/helper.name).read_bytes())
    report.update(visibility_v146_sha256=sha(helper), animation_lifecycle='v140_source',
                  house_integrity='v141_source', visibility='v146_presentation')
    return report
