#!/usr/bin/env python3
"""Integrate owner-supplied CTF architectural context with prior cluster summaries.

Research-only heuristic triage. This does not prove historical collision or exact map registration.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Dict, List

USER_CONTEXT = {
    "supply_room": "Players begin in a supply/equipment room. Red tiles are teleporters into the flag room. Returning to this room normally occurs on respawn after death.",
    "walkable_wall_tops": "Certain interior wall-top tiles are walkable when they share the same floor-like tile appearance as the supply-room floor. These elevated wall surfaces are reached via teleports from the flag room rather than direct ground-floor walking.",
    "flag_room_stairs": "Each base flag room has two staircases leading up to the flag. The flag object may appear in UO assets as a banner sprite but functioned as the capture-the-flag objective on Defiance UOR.",
    "hallway_and_maze": "Each flag room exits into a hallway and then a maze area with staggered walls. The hallway segment between the flag-room entrance and the maze walls includes a gentle slope rather than steep stair steps.",
}


def read_clusters(path: Path) -> List[Dict[str, object]]:
    rows: List[Dict[str, object]] = []
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            parsed: Dict[str, object] = {"id": row["id"]}
            for key, value in row.items():
                if key == "id":
                    continue
                if value == "":
                    parsed[key] = value
                else:
                    parsed[key] = int(value)
            rows.append(parsed)
    return rows


def classify_cluster(row: Dict[str, object]) -> Dict[str, str]:
    cid = row["id"]
    events = int(row["events"])
    flat = int(row["flat_3x3_events"])
    gap12 = int(row["envelope_gap_one_or_two"])
    largest = int(row["largest_gap_beyond_envelope"])
    above = int(row["position_above_envelope"])
    below = int(row["position_below_envelope"])

    if cid == "C014":
        return {
            "status": "substantially_explained",
            "hypothesis": "flag_room_staircase",
            "priority": "complete",
            "reason": "Resolved by v0.49 twin-stair reconstruction and owner confirmation of the flag-room staircase layout.",
        }

    flat_ratio = flat / events if events else 0.0
    near_ratio = gap12 / events if events else 0.0
    all_above = above == events and events > 0
    all_below = below == events and events > 0

    if all_above and flat_ratio >= 0.75 and largest <= 4:
        return {
            "status": "high_value_followup",
            "hypothesis": "walkable_wall_top_or_gentle_elevated_surface",
            "priority": "high",
            "reason": "Mostly or entirely flat-neighborhood events with small positive offsets above local terrain; consistent with owner-described walkable wall tops or mild hallway elevation.",
        }

    if all_above and near_ratio >= 0.5 and largest <= 4:
        return {
            "status": "high_value_followup",
            "hypothesis": "gentle_hallway_slope_or_other_low_gradient_structure",
            "priority": "high",
            "reason": "Positive offsets stay near the local terrain envelope, which matches the owner-reported hallway slope better than a steep staircase pattern.",
        }

    if all_below and flat_ratio >= 0.5 and largest <= 4:
        return {
            "status": "followup",
            "hypothesis": "lowered_walkable_structure_or_reference_map_difference",
            "priority": "medium",
            "reason": "Repeated small negative offsets in a locally simple area suggest a persistent structure level or map-asset mismatch rather than a one-off packet anomaly.",
        }

    if largest >= 6:
        return {
            "status": "followup",
            "hypothesis": "complex_structure_or_unmatched_reference_geometry",
            "priority": "medium",
            "reason": "Larger gaps remain less compatible with the mild hallway slope and need more scene-specific geometry investigation.",
        }

    return {
        "status": "followup",
        "hypothesis": "mixed_or_unresolved_architecture",
        "priority": "medium",
        "reason": "Cluster remains architecture-like but cannot yet be tied confidently to stairs, wall tops, or the hallway slope.",
    }


def make_summary(rows: List[Dict[str, object]]) -> Dict[str, object]:
    evaluated = []
    for row in rows:
        verdict = classify_cluster(row)
        evaluated.append({**row, **verdict})

    explained = [r for r in evaluated if r["status"] == "substantially_explained"]
    high = [r for r in evaluated if r["priority"] == "high"]
    medium = [r for r in evaluated if r["priority"] == "medium"]

    return {
        "user_context": USER_CONTEXT,
        "clusters": evaluated,
        "summary": {
            "cluster_count": len(evaluated),
            "explained_cluster_ids": [r["id"] for r in explained],
            "high_priority_followup_ids": [r["id"] for r in high],
            "medium_priority_followup_ids": [r["id"] for r in medium],
            "flat_small_positive_candidates": [
                r["id"]
                for r in evaluated
                if r["hypothesis"] == "walkable_wall_top_or_gentle_elevated_surface"
            ],
            "gentle_slope_candidates": [
                r["id"]
                for r in evaluated
                if r["hypothesis"] == "gentle_hallway_slope_or_other_low_gradient_structure"
            ],
        },
    }


def write_outputs(data: Dict[str, object], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "ctf_architecture_context_v50.json"
    json_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    csv_path = out_dir / "ctf_architecture_cluster_triage_v50.csv"
    fieldnames = [
        "id", "events", "tiles", "flat_3x3_events", "envelope_gap_one_or_two",
        "largest_gap_beyond_envelope", "position_above_envelope", "position_below_envelope",
        "status", "hypothesis", "priority", "reason",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in data["clusters"]:
            writer.writerow({k: row.get(k, "") for k in fieldnames})

    md_path = out_dir / "ctf_architecture_context_v50.md"
    lines: List[str] = []
    lines.append("# RPV v0.50 — Owner-supplied CTF architecture context\n")
    lines.append("**Research-only contextual triage.** This integrates the recording owner's scene explanation with earlier v0.47–v0.49 cluster results. It does **not** prove walkability, exact coordinate registration of the screenshots, or historical asset identity.\n")
    lines.append("## Owner-confirmed architectural features\n")
    for key, text in USER_CONTEXT.items():
        lines.append(f"- **{key.replace('_', ' ')}:** {text}")
    lines.append("\n## Cluster triage summary\n")
    lines.append(f"- Total clusters reviewed: **{data['summary']['cluster_count']}**")
    lines.append(f"- Substantially explained cluster(s): **{', '.join(data['summary']['explained_cluster_ids']) or 'none'}**")
    lines.append(f"- High-priority follow-up cluster(s): **{', '.join(data['summary']['high_priority_followup_ids']) or 'none'}**")
    lines.append(f"- Flat/small-positive candidate cluster(s): **{', '.join(data['summary']['flat_small_positive_candidates']) or 'none'}**")
    lines.append(f"- Gentle-slope candidate cluster(s): **{', '.join(data['summary']['gentle_slope_candidates']) or 'none'}**")
    lines.append("\n## Per-cluster interpretation\n")
    lines.append("| Cluster | Events | Flat 3×3 events | Largest gap | Hypothesis | Priority |")
    lines.append("|---|---:|---:|---:|---|---|")
    for row in data["clusters"]:
        lines.append(
            f"| {row['id']} | {row['events']} | {row['flat_3x3_events']} | {row['largest_gap_beyond_envelope']} | {row['hypothesis']} | {row['priority']} |"
        )
    lines.append("\n## Interpretation\n")
    lines.append("- **C014** is no longer treated as an unexplained anomaly: the owner description and the v0.49 stair-object reconstruction point to the twin flag-room staircases.")
    lines.append("- Clusters dominated by **small positive offsets in flat neighborhoods** are the best matches for the newly supplied context about **walkable wall tops** and the **gentle hallway slope**.")
    lines.append("- The screenshots are scene references, not packet-derived coordinate registrations; therefore the cluster-to-scene mapping remains heuristic.")
    lines.append("- This audit is intended to prioritize future renderer checks and scene reconstructions, not to modify movement or collision playback directly.")
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("cluster_summary_csv", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rows = read_clusters(args.cluster_summary_csv)
    data = make_summary(rows)
    write_outputs(data, args.out)
    print(json.dumps(data["summary"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
