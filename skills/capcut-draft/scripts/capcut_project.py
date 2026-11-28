"""Helpers for scripts that edit a CapCut 8.2 (macOS) project in place: opening and safely
writing it, keyframes, Ease Out, markers.

Import from a script next to this file: `from capcut_project import load, edit, ...`.

A project is ~/Movies/CapCut/User Data/Projects/com.lveditor.draft/<name>; its timeline
lives in draft_info.json and, once CapCut has saved it, also in
Timelines/<UUID>/draft_info.json — every edit goes to all copies. CapCut must be closed
(its autosave overwrites external edits); the first write keeps a backup in draft_info.json.before-edit.
"""
import colorsys
import glob
import json
import os
import shutil
import subprocess
import sys
import uuid

PROJECTS = os.path.expanduser("~/Movies/CapCut/User Data/Projects/com.lveditor.draft")
US = 1_000_000
EASE_OUT_RESOURCE = "7002056258991690241"  # CapCut preset "Ease Out"


def new_id():
    return str(uuid.uuid4()).upper()


def project_dir(project):
    return project if os.path.isdir(project) else os.path.join(PROJECTS, project)


def load(project):
    with open(os.path.join(project_dir(project), "draft_info.json"), encoding="utf-8") as f:
        return json.load(f)


def edit(project, change):
    """Run change(draft, project_dir) on every copy of the timeline and save; returns the root's result."""
    d = project_dir(project)
    if subprocess.run(["pgrep", "-f", "CapCut.app/Contents/MacOS/CapCut"], capture_output=True).returncode == 0:
        sys.exit("CapCut is running: quit it first, or its autosave overwrites the edit")
    root = os.path.join(d, "draft_info.json")
    if not os.path.exists(root + ".before-edit"):
        shutil.copy2(root, root + ".before-edit")
    result = None
    for i, path in enumerate([root] + glob.glob(os.path.join(d, "Timelines", "*", "draft_info.json"))):
        with open(path, encoding="utf-8") as f:
            draft = json.load(f)
        r = change(draft, d)
        prune_graphs(draft)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(draft, f, ensure_ascii=False)
        result = r if i == 0 else result
    return result


def option(name, default, cast=str):
    args = sys.argv[2:]
    return cast(args[args.index(name) + 1]) if name in args else default


# --- keyframes ---------------------------------------------------------------------------
# Clip keyframes sit in segment["common_keyframes"]: one group per property, material_id ""
# (a non-empty one makes CapCut apply the group to another material, i.e. nowhere visible).
# time_offset is in SOURCE time of the clip: source_timerange.start + offset in the clip.

def keyframe(t, value):
    return {"id": new_id(), "curveType": "Line", "time_offset": t,
            "left_control": {"x": 0.0, "y": 0.0}, "right_control": {"x": 0.0, "y": 0.0},
            "values": [round(value, 6)], "string_value": "", "graphID": ""}


def keyframe_group(prop, keyframes):
    return {"id": new_id(), "material_id": "", "property_type": prop, "keyframe_list": keyframes}


def ease_out(draft, kf, span_us):
    """Decelerate the motion into kf. CapCut's preset "Ease Out" (CSS ease-out: left handle at
    42% of the incoming span) via its own keyframe_graph_list entry — one entry per keyframe,
    a shared one CapCut duplicates and resets."""
    gid = new_id()
    draft.setdefault("keyframe_graph_list", []).append(
        {"id": gid, "resource_id": EASE_OUT_RESOURCE, "resource_name": "Ease Out", "source_platform": 1,
         "graph_points": []})
    kf.update(curveType="FreeCurveInOut", graphID=gid, left_control={"x": -round(0.42 * span_us), "y": 0.0})


def prune_graphs(draft):
    """Drop Ease Out entries no keyframe points at any more (left over from rewritten keys)."""
    used = {k["graphID"] for t in draft["tracks"] for s in t["segments"]
            for g in s.get("common_keyframes", []) for k in g["keyframe_list"] if k["graphID"]}
    draft["keyframe_graph_list"] = [g for g in draft.get("keyframe_graph_list") or [] if g["id"] in used]


def set_clip_to_last_keys(seg):
    """CapCut keeps a clip's static transform at its last keyframe values."""
    last = {g["property_type"]: g["keyframe_list"][-1]["values"][0] for g in seg["common_keyframes"]}
    c = seg["clip"]
    if "KFTypeScaleX" in last:
        c["scale"] = {"x": last["KFTypeScaleX"], "y": last["KFTypeScaleX"]}
    c["transform"]["x"] = last.get("KFTypePositionX", c["transform"]["x"])
    c["transform"]["y"] = last.get("KFTypePositionY", c["transform"]["y"])


def main_track(draft):
    """CapCut's magnetic main track (flag 0); clips left to right."""
    track = next(t for t in draft["tracks"] if t["type"] == "video" and t.get("flag") == 0)
    return sorted(track["segments"], key=lambda s: s["target_timerange"]["start"])


# --- markers -----------------------------------------------------------------------------
# A clip marker lives in materials.time_marks; the clip points at its group through
# extra_material_refs. Its time is SOURCE time of the clip, so it travels with the clip.

def color_name(hex_color):
    """CapCut marker colours by hue: red, orange, yellow, green, cyan, blue, purple, pink."""
    h = (hex_color or "#888888").lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    hue, _, sat = colorsys.rgb_to_hls(r, g, b)
    if sat < 0.15:
        return "grey"
    deg = hue * 360
    for limit, name in ((15, "red"), (45, "orange"), (70, "yellow"), (160, "green"), (200, "cyan"),
                        (250, "blue"), (300, "purple"), (340, "pink"), (360, "red")):
        if deg < limit:
            return name


def marker_matches(item, color=None, title=None):
    """By title, or by colour: a name (purple, green…) or an exact #HEX."""
    if title is not None:
        return item.get("title") == title
    c = item.get("color") or ""
    return c.lower() == color.lower() if color.startswith("#") else color_name(c) == color


def marks_on(draft, seg, color=None, title=None):
    """Source times of the matching markers on this clip."""
    refs = set(seg.get("extra_material_refs", []))
    return sorted(i["time_range"]["start"] for g in draft["materials"].get("time_marks") or [] if g["id"] in refs
                  for i in g.get("mark_items", []) if marker_matches(i, color, title))


def marked_segments(draft, color=None, title=None):
    return [(t, s) for t in draft["tracks"] for s in t["segments"] if marks_on(draft, s, color, title)]


def text_segments(draft, needle):
    """Text blocks whose text contains needle (case-insensitive) — CapCut can't put markers on text."""
    texts = {m["id"]: json.loads(m["content"]).get("text", "") for m in draft["materials"].get("texts", [])}
    return [(t, s) for t in draft["tracks"] if t["type"] == "text" and not t.get("attribute", 0) & 2
            for s in t["segments"] if needle.lower() in texts.get(s["material_id"], "").lower()]
