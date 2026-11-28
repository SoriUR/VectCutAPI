"""Build a CapCut draft from a cut list: kept source ranges + 1-2 word captions.

Usage: .venv/bin/python cutdraft.py plan.json [--words]
plan.json: {"source": "/abs/video.mov", "name": "capcut_project_name",
            "segments": [[start_s, end_s], ...], "language": "en",
            "width": 1080, "height": 1920, "max_words": 2,
            "hooks": [[start_s, end_s], ...], "last_wins": [[start_s, end_s], ...],
            "subtitle_style": "/abs/subtitle_reference.json", "subtitle_position": [x, y],
            "subtitles": true}

"language" is passed to Whisper; leave it out to auto-detect.

"subtitles": false builds the draft without a subtitle track (words are still
transcribed into <name>.words.json).

Tracks bottom-up, each starting at 0: the main track holds "last_wins" - a rough cut
from the last good take of each piece (empty if last_wins is empty); above it two
hidden, muted overlay tracks: "candidates" - every good take ("segments", hook takes
included) in shooting order, and "hooks" - only the takes of the opening line.
hooks and last_wins repeat ranges from segments. Words and captions follow the
main track (the candidates track when last_wins is empty).

Captions are transcribed segment by segment and shifted onto the new timeline;
words go to <name>.words.json, captions to <name>.srt (next to the plan file).
`--words` stops after that. Captions grouped by meaning (by Claude) go into the
plan as "captions": [[first_word_i, last_word_i, "text"], ...]; the next build
takes timings from <name>.words.json instead of transcribing again.
"""
import json
import os
import re
import shutil
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.chdir(HERE)

# Short function words glue to the next word instead of standing alone (Russian and English).
GLUE = {"в", "во", "на", "и", "а", "но", "не", "ни", "с", "со", "к", "ко", "у", "о", "об", "от", "до",
        "по", "за", "из", "же", "бы", "ли", "то", "я", "что", "как", "при", "для", "без", "под", "над",
        "a", "an", "the", "and", "or", "but", "to", "of", "in", "on", "at", "for", "with", "i", "is"}


def load_audio(source):
    raw = subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-i", source, "-map", "0:a:0", "-ac", "1", "-ar", "16000",
         "-f", "s16le", "-"],
        capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768


def transcribe_segments(audio, segments, language, sr=16000):
    """Transcribe each kept segment on its own and shift words onto the new timeline.

    Whisper on one long concatenation of many short takes silently drops whole
    stretches (no words, no timestamps), so captions came out with holes.
    """
    import mlx_whisper
    words, t = [], 0.0
    for a, b in segments:
        r = mlx_whisper.transcribe(audio[int(a * sr):int(b * sr)],
                                   path_or_hf_repo="mlx-community/whisper-large-v3-turbo",
                                   language=language, word_timestamps=True, condition_on_previous_text=False)
        for seg in r["segments"]:
            for w in seg.get("words", []):
                words.append({"word": w["word"], "start": t + w["start"], "end": min(t + w["end"], t + b - a)})
        t += b - a
    return words


def normalize_words(words):
    """Caption text without punctuation, sentence starts lowercased (Cyrillic only).

    Whisper splits hyphenated words ("какой-то" -> "какой" + "-то"); the suffix is glued
    back. Acronyms (ИИ) and Latin brand names (MacBook) keep their case.
    """
    out, sentence_start = [], True
    for w in words:
        raw = w["word"].strip()
        if not raw:
            continue
        if raw.startswith("-") and out:
            out[-1]["text"] += raw.rstrip(".,!?;:…")
            out[-1]["end"] = w["end"]
            out[-1]["brk"] = bool(re.search(r"[.,!?;:…]$", raw))
            sentence_start = bool(re.search(r"[.!?…]$", raw))
            continue
        text = re.sub(r"[^\w\-]", "", raw).strip("-")
        if sentence_start and re.match(r"[А-ЯЁ]([а-яё]|$)", text):
            text = text[0].lower() + text[1:]
        out.append({"text": text, "start": w["start"], "end": w["end"],
                    "brk": bool(re.search(r"[.,!?;:…]$", raw))})
        sentence_start = bool(re.search(r"[.!?…]$", raw))
    return [w for w in out if w["text"]]


def group_words(words, max_words):
    groups, cur = [], []
    for w in words:
        cur.append((w["text"], w["start"], w["end"]))
        if w["brk"]:
            groups.append(cur)
            cur = []
        elif len(cur) >= max_words:
            # A trailing function word ("когда я") reads better leading the next caption.
            carry = cur.pop() if len(cur) > 1 and w["text"].lower() in GLUE else None
            groups.append(cur)
            cur = [carry] if carry else []
    if cur:
        groups.append(cur)
    return groups


def srt_time(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def write_srt(groups, path):
    lines = []
    for i, g in enumerate(groups):
        start = g[0][1]
        # Hold each caption until the next one starts so the screen never blinks empty mid-sentence.
        end = groups[i + 1][0][1] if i + 1 < len(groups) and groups[i + 1][0][1] - g[-1][2] < 0.6 else g[-1][2]
        text = " ".join(t for t, _, _ in g)
        lines += [str(i + 1), f"{srt_time(start)} --> {srt_time(end)}", text, ""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


# Video tracks bottom-up; the relative_index keeps this order. last_wins becomes the main track.
VIDEO_TRACKS = [("last_wins", "last_wins"), ("segments", "candidates"), ("hooks", "hooks")]
MAIN_TRACK = "last_wins"
# Track attribute bits as CapCut writes them: 1 = muted, 2 = hidden.
HIDDEN_TRACKS = {"candidates": 3, "hooks": 3}


def kept_ranges(plan):
    """Ranges of the visible video in timeline order: words and captions follow it."""
    return plan.get("last_wins") or plan["segments"]



def display_size(path):
    """Width and height as the video is shown: iPhone stores portrait as 1920x1080 + rotation -90."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:stream_side_data=rotation", "-of", "json", path],
                         capture_output=True, text=True, check=True).stdout
    st = json.loads(out)["streams"][0]
    rot = next((sd.get("rotation", 0) for sd in st.get("side_data_list", []) if "rotation" in sd), 0)
    w, h = st["width"], st["height"]
    return (h, w) if abs(int(rot)) % 180 == 90 else (w, h)


CAPCUT_CHECK_FLAG = 62978047


def fix_video_sizes(draft_dir):
    """VectCutAPI records the coded size; CapCut needs the displayed one, as it writes itself.

    With 1920x1080 for a portrait iPhone clip CapCut draws a landscape selection box and
    keyframed scale stops matching the picture (the zoom box grows, the video doesn't).
    """
    for name in ("draft_info.json", "draft_info.json.bak"):
        p = os.path.join(draft_dir, name)
        if not os.path.isfile(p):
            continue
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        for m in d["materials"]["videos"]:
            # CapCut rewrites paths inside the project as "##_draftpath_placeholder_<id>_##/assets/..."
            path = re.sub(r"^##_draftpath_placeholder_[^#]*_##", draft_dir, m.get("path", ""))
            if m.get("type") == "video" and os.path.isfile(path):
                m["width"], m["height"] = display_size(path)
            # Capability bits CapCut sets on every material it imports itself; VectCutAPI's
            # 63487 lacks the high ones, and keyframed scale then moves only the selection box.
            m["check_flag"] = CAPCUT_CHECK_FLAG
        with open(p, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)


def finalize_tracks(draft_dir):
    """Lay tracks out bottom-up: main track (the rough cut), subtitles, hidden candidates and hooks.

    CapCut's main (magnetic) track is the one with flag 0: deleting a clip there
    closes the gap; the editor swaps takes on it to get the final cut. Candidates and
    hooks go on overlay video tracks (flag 2), hidden and muted so they neither cover
    nor double the main track; the editor shows one to pick a take from it. Text
    tracks carry flag 1. Tracks stack by list order (mirrored in each segment's
    track_render_index).
    """
    import uuid
    for name in ("draft_info.json", "draft_info.json.bak"):
        p = os.path.join(draft_dir, name)
        if not os.path.isfile(p):
            continue
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        tracks = [t for t in d["tracks"] if t["segments"]]
        main = next((t for t in tracks if t.get("name") == MAIN_TRACK and t["type"] == "video"), None)
        if main:
            tracks.remove(main)
            main.update({"attribute": 0, "flag": 0, "is_default_name": True, "name": ""})
        else:
            main = {"attribute": 0, "flag": 0, "id": str(uuid.uuid4()).upper(), "is_default_name": True,
                    "name": "", "segments": [], "type": "video"}
        # Captions sit right above the main track they were made from; hidden takes go above them.
        ordered = [main] + [t for t in tracks if t["type"] == "text"] + [t for t in tracks if t["type"] != "text"]
        for i, t in enumerate(ordered):
            if t is not main:
                t["flag"] = 1 if t["type"] == "text" else 2
                t["attribute"] = HIDDEN_TRACKS.get(t.get("name"), t.get("attribute", 0))
            for s in t["segments"]:
                s["track_render_index"] = i
                s["track_attribute"] = t["attribute"]
        d["tracks"] = ordered
        with open(p, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)


# A reference caption block (see the capcut-draft skill) restyles every caption; none = add_subtitle's style.
DEFAULT_SUBTITLE_STYLE = None


def apply_subtitle_style(draft_dir, ref_path, position):
    """Restyle every caption after a reference block saved from a CapCut project.

    add_subtitle can't set an arbitrary font or shadow, so the text material
    (font, shadow, type "subtitle", ...) and the block's scale come from the
    reference; only id, text and position are our own.
    """
    import copy
    with open(ref_path, encoding="utf-8") as f:
        ref = json.load(f)
    ref_mat, ref_clip = ref["material"], ref["segment_clip"]
    ref_style = json.loads(ref_mat["content"])["styles"][0]
    for name in ("draft_info.json", "draft_info.json.bak"):
        p = os.path.join(draft_dir, name)
        if not os.path.isfile(p):
            continue
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        for i, m in enumerate(d["materials"]["texts"]):
            text = json.loads(m["content"])["text"]
            style = copy.deepcopy(ref_style)
            style["range"] = [0, len(text.encode("utf-16-le")) // 2]
            new = copy.deepcopy(ref_mat)
            new["id"] = m["id"]
            new["content"] = json.dumps({"styles": [style], "text": text}, ensure_ascii=False)
            new["recognize_text"] = ""
            new["words"] = {"end_time": [], "start_time": [], "text": []}
            d["materials"]["texts"][i] = new
        for t in d["tracks"]:
            if t["type"] != "text":
                continue
            for seg in t["segments"]:
                seg["clip"] = copy.deepcopy(ref_clip)
                seg["clip"]["transform"] = {"x": position[0], "y": position[1]}
        with open(p, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)


def build_draft(plan, srt_path):
    from mcp_server import execute_tool
    w, h = plan.get("width", 1080), plan.get("height", 1920)

    def call(tool, args):
        r = execute_tool(tool, args)
        if not r.get("success"):
            raise RuntimeError(f"{tool} failed: {r.get('error')}")
        return r["result"]

    draft_id = call("create_draft", {"width": w, "height": h})["draft_id"]
    length = {}
    for idx, (key, track) in enumerate(VIDEO_TRACKS, start=1):
        pos = 0.0
        for a, b in plan.get(key, []):
            call("add_video", {"draft_id": draft_id, "video_url": plan["source"], "start": a, "end": b,
                               "target_start": pos, "width": w, "height": h, "track_name": track,
                               "relative_index": idx})
            pos += b - a
        length[key] = pos
    with_subs = plan.get("subtitles", True)
    if with_subs:
        call("add_subtitle", {"draft_id": draft_id, "srt_path": srt_path, "font_size": 10, "bold": True,
                              "border_width": 20, "border_color": "#000000", "transform_y": -0.4,
                              "width": w, "height": h})
    deployed = call("save_draft", {"draft_id": draft_id, "project_name": plan["name"]})["draft_url"]
    finalize_tracks(deployed)
    fix_video_sizes(deployed)
    style = plan.get("subtitle_style", DEFAULT_SUBTITLE_STYLE)
    if with_subs and style and os.path.isfile(style):
        apply_subtitle_style(deployed, style, plan.get("subtitle_position", [0.0, 0.0]))
    # The build folder holds a full copy of the source; CapCut only needs the deployed one.
    shutil.rmtree(os.path.join(HERE, draft_id), ignore_errors=True)
    return deployed, length["last_wins"] or length["segments"]


def groups_from_captions(words, captions):
    """captions: [[first_word_index, last_word_index, "text"], ...] over <name>.words.json.

    The text may differ from the words (fixed misrecognitions, merged "мой бук" →
    "макбук"); only the word range sets the timing.
    """
    return [[(text, words[i]["start"], words[j]["end"])] for i, j, text in captions]


def main():
    plan_path = os.path.abspath(sys.argv[1])
    words_only = "--words" in sys.argv[2:]
    plan = json.load(open(plan_path))
    out_base = os.path.join(os.path.dirname(plan_path), plan["name"])
    words_path = out_base + ".words.json"

    if plan.get("captions") and not words_only:
        with open(words_path, encoding="utf-8") as f:
            words = json.load(f)
        groups = groups_from_captions(words, plan["captions"])
    else:
        audio = load_audio(plan["source"])
        raw = transcribe_segments(audio, kept_ranges(plan), plan.get("language"))
        words = normalize_words(raw)
        with open(words_path, "w", encoding="utf-8") as f:
            json.dump([{"i": i, **w} for i, w in enumerate(words)], f, ensure_ascii=False, indent=0)
        with open(out_base + ".transcript.txt", "w", encoding="utf-8") as f:
            f.write("".join(w["word"] for w in raw).strip() + "\n")
        groups = group_words(words, plan.get("max_words", 2))
    write_srt(groups, out_base + ".srt")
    if words_only:
        print(json.dumps({"words": words_path, "count": len(words)}, ensure_ascii=False))
        return

    deployed, duration = build_draft(plan, out_base + ".srt")
    print(json.dumps({"draft": deployed, "duration": round(duration, 2), "captions": len(groups),
                      "srt": out_base + ".srt"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
