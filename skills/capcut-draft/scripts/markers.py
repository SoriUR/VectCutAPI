"""List CapCut markers of a project with their timeline position and owning clip.

Usage: .venv/bin/python skills/capcut-draft/scripts/markers.py <project name | project dir> [--words <name>.words.json]

Clip markers come in source time and are mapped to the timeline as
target.start + (mark - source.start); timeline markers (root "time_marks") are
already in timeline time. Read-only: safe while CapCut is open, but CapCut writes
new markers to disk only on its autosave.
"""
import json
import sys

from capcut_project import US, color_name, load


def items(groups):
    groups = groups if isinstance(groups, list) else [groups] if groups else []
    return [(g.get("id"), i) for g in groups for i in g.get("mark_items", [])]


def list_markers(draft):
    by_group = {}
    for gid, item in items(draft["materials"].get("time_marks")):
        by_group.setdefault(gid, []).append(item)
    videos = {m["id"]: m for m in draft["materials"].get("videos", [])}
    out = []
    for ti, track in enumerate(draft["tracks"]):
        for seg in track["segments"]:
            for ref in seg.get("extra_material_refs", []):
                for item in by_group.get(ref, []):
                    tr, sr = seg["target_timerange"], seg["source_timerange"]
                    mark = item["time_range"]["start"]
                    out.append({
                        "title": item.get("title"), "color": item.get("color"), "color_name": color_name(item.get("color")),
                        "timeline_s": round((tr["start"] + mark - sr["start"]) / US, 3),
                        "source_s": round(mark / US, 3),
                        "track_index": ti, "track_type": track["type"], "track_flag": track.get("flag"),
                        "clip": {"segment_id": seg["id"], "media": videos.get(seg["material_id"], {}).get("path"),
                                 "timeline": [round(tr["start"] / US, 3), round((tr["start"] + tr["duration"]) / US, 3)],
                                 "source": [round(sr["start"] / US, 3), round((sr["start"] + sr["duration"]) / US, 3)]},
                    })
    for _, item in items(draft.get("time_marks")):
        out.append({"title": item.get("title"), "color": item.get("color"), "color_name": color_name(item.get("color")),
                    "timeline_s": round(item["time_range"]["start"] / US, 3), "source_s": None,
                    "track_index": None, "clip": None})
    return sorted(out, key=lambda m: m["timeline_s"])


def attach_words(markers, words_path):
    """Word under each marker from cutdraft's <name>.words.json — valid only while the clip
    still sits where cutdraft put it."""
    with open(words_path, encoding="utf-8") as f:
        words = json.load(f)
    for m in markers:
        t = m["timeline_s"]
        w = min(words, key=lambda w: 0 if w["start"] <= t <= w["end"] else min(abs(w["start"] - t), abs(w["end"] - t)))
        m["word"] = w["text"]


def main():
    markers = list_markers(load(sys.argv[1]))
    if "--words" in sys.argv:
        attach_words(markers, sys.argv[sys.argv.index("--words") + 1])
    print(json.dumps(markers, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
