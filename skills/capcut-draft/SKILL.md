---
name: capcut-draft
description: Build and edit editable CapCut projects on a Mac from code, using this VectCutAPI fork — create a draft, lay video/audio/image pieces on the timeline, add text and SRT captions, keyframes and markers, save it straight into CapCut's project list, and edit an existing project's timeline safely. Covers how CapCut 8.2 stores projects on disk, the macOS sandbox, the "never write into an open project" rule, the keyframe / easing / marker format, and what to check when a project doesn't show up, opens empty or asks to "Link media". Use whenever you build, rebuild or edit a CapCut draft from a script, or a cutting/editing skill needs the "hands" for CapCut. Holds no editing taste — which takes to keep and how to style them is the caller's job.
---

# CapCut drafts from code (macOS)

This skill is the "hands": it turns a decision ("put 12.4–20.1 s of this file at 0 s, add these captions") into a CapCut project that opens in CapCut. What to cut and how it should look is decided by the caller — the user or an editing skill such as `capcut-montage-example`.

## Where things are

The skill lives inside the VectCutAPI fork; `~/.claude/skills/capcut-draft` is a symlink into it. Find the repo first and use its venv for every call:

```bash
REPO="$(cd "$(dirname "$(readlink -f ~/.claude/skills/capcut-draft/SKILL.md)")/../.." && pwd)"
PY="$REPO/.venv/bin/python"
```

- Projects: `~/Movies/CapCut/User Data/Projects/com.lveditor.draft/<name>`.
- Config: `$REPO/config.json` (JSON with `//` comments, read with json5) with `"draft_profile": "capcut_legacy"` — CapCut 8.2 opens the `draft_info.json` this profile writes to the project root.
- `$REPO/cutdraft.py` — builds a project from a JSON plan (below).
- `scripts/capcut_project.py`, `scripts/markers.py` (in this skill) — edit / read an existing project directly, without VectCutAPI.

Tested with CapCut 8.2 (international build) on Apple Silicon. The JianYing (Chinese) app and its `Timelines/`-only format are not covered.

## Calling VectCutAPI: directly, no server

No HTTP server (port 9001) or MCP is needed: call the same functions that back the MCP tools straight from Python. Extra arguments (`project_name`, `draft_folder`) pass through.

```python
import os, sys
REPO = "<repo path>"
os.chdir(REPO); sys.path.insert(0, REPO)
from mcp_server import execute_tool

def call(tool, args):
    r = execute_tool(tool, args)
    if not r.get("success"):
        raise RuntimeError(f"{tool}: {r.get('error')}")
    return r["result"]

did = call("create_draft", {"width": 1080, "height": 1920})["draft_id"]
call("add_video", {"draft_id": did, "video_url": "/abs/IMG_0001.MOV",
                   "start": 12.4, "end": 20.1, "target_start": 0})
call("add_subtitle", {"draft_id": did, "srt_path": "/abs/captions.srt",
                      "font_size": 10, "bold": True, "border_width": 20})
call("save_draft", {"draft_id": did, "project_name": "MyReel"})
# -> ~/Movies/CapCut/User Data/Projects/com.lveditor.draft/MyReel
```

Run it with `$PY`. Draft state lives in the process memory, so all calls for one draft happen in one process. After a manual `save_draft` delete the intermediate `dfd_*` folder in the repo (a full copy of the media), and call `cutdraft.fix_video_sizes(<project dir>)` if the source is phone video (see "Canvas and orientation").

## cutdraft.py — a project from a plan

For cutting a talking-head video, `cutdraft.py` does the whole build in one call:

```json
{"source": "/abs/IMG_5965.MOV", "name": "MyReel_select", "language": "en", "max_words": 2,
 "segments": [[391.42, 405.40], [420.88, 428.70]],
 "hooks": [[391.42, 395.10]], "last_wins": [[391.42, 395.10], [420.88, 428.70]],
 "subtitles": false}
```

- `$PY $REPO/cutdraft.py plan.json` builds the project. Tracks bottom-up, each laid end to end from 0: the main track (`flag 0`, CapCut's magnetic track) holds `last_wins`, the rough cut the editor refines into the final one; above it overlay video tracks (`flag 2`) `candidates` (= `segments`) and `hooks`, both **hidden and muted** (`attribute 3`), so the project plays just the rough cut and the editor shows a track only to pick a take from it. `hooks` and `last_wins` repeat ranges from `segments`; any may be empty (empty `last_wins` = empty main track). A caption track (`flag 1`, unless `"subtitles": false`) sits right above the main track, below the hidden ones; captions and `duration` follow the main track (the candidates when `last_wins` is empty).
- Words are always transcribed per segment (mlx-whisper large-v3-turbo; one long concatenation drops whole stretches) and written next to the plan: `<name>.words.json` (numbered words with times on the new timeline), `<name>.transcript.txt`, a rough `<name>.srt` grouped by `max_words`. `--words` stops after that. ~30 s for 25 segments; the first run downloads the model (~1.6 GB).
- `"captions": [[first_word_i, last_word_i, "text"], ...]` — captions grouped by meaning; timings come from `words.json`, no second transcription. The text may fix misrecognitions; only the word range sets the timing.
- `"language"` goes to Whisper; omit it to auto-detect. `max_words` (default 2) only shapes the rough SRT.
- Output: one JSON line `{"draft", "duration", "captions", "srt"}`; `captions` is the number of lines in the `.srt`, written even with `"subtitles": false` (then nothing goes into the project).
- `"subtitle_style": "/abs/ref.json"` restyles every caption after a reference block: `{"material": <materials.texts[] item>, "segment_clip": <that segment's clip>}` copied out of a project where you styled one caption by hand in CapCut. `add_subtitle` alone can't set an arbitrary font or shadow. `"subtitle_position": [x, y]` places them.

## Main tool parameters

Time is in seconds everywhere. Full parameter lists: `MCP_Documentation_English.md` or the signatures in `*_impl.py`.

- **create_draft** — `width`, `height` (1080×1920 portrait, 1920×1080 landscape). Returns `draft_id`.
- **add_video** — `video_url` (local path or URL), `start`/`end` (what to take from the source), `target_start` (where on the timeline), `speed`, `volume`, `scale_x/y`, `transform_x/y`, `track_name` (default `main`), `relative_index` (track order), `transition` + `transition_duration`, `mask_type`, `background_blur` (1–4). The same file added many times is copied into the project once.
- **add_subtitle** — `srt_path` (not `srt_url`), `font_size` (default 8), `font_color`, `bold`/`italic`/`underline`, `border_width` + `border_color`, `background_color` + `background_alpha`, `transform_y`, `time_offset`, `font` (names from the `Font_type` enum only; `get_font_types` lists them). Every SRT line becomes its own text block on the `subtitle` track.
- **add_text** — one text block: `text`, `start`, `end`, `font_size`, `font_color`, `shadow_enabled`, `background_color`, `intro_animation`/`outro_animation`, `text_styles` (colours per character range).
- **add_audio**, **add_image**, **add_effect**, **add_sticker**, **add_video_keyframe** (`property_types`, `times`, `values`), **get_video_duration**.
- **save_draft** — `draft_id`, `project_name` (the name in CapCut; without it the project is called `dfd_cat_…`). **A project with the same name is deleted and replaced** — pick a new name unless rebuilding your own draft.

Coordinates: `transform_x/y` run from -1 to 1, 0 is the centre, `transform_y` -1 is the bottom edge. On a 9:16 reel, 75–80% of the height down is about `transform_y` -0.5…-0.6; `add_subtitle`'s default -0.8 already sits under Reels/TikTok UI.

## How CapCut stores a project

```
~/Movies/CapCut/User Data/Projects/com.lveditor.draft/
├── root_meta_info.json        <- registry of all projects (the home screen list)
├── <Project>/
│   ├── draft_info.json        <- timeline: materials, tracks, segments
│   ├── draft_meta_info.json   <- name, id, path, dates, cover
│   ├── assets/video|audio|image/   <- media copies (VectCutAPI puts them here)
│   └── Timelines/<UUID>/draft_info.json  <- second copy of the timeline, CapCut makes it itself
└── .recycle_bin/
```

- The timeline is plain, unencrypted JSON in `draft_info.json`.
- After CapCut first saves a project, a second timeline copy appears in `Timelines/<UUID>/`. External edits go to **every** copy (`capcut_project.edit()` does this).
- On save CapCut rewrites media paths inside the project as `##_draftpath_placeholder_<id>_##/assets/…` — the project folder.
- CapCut rebuilds `root_meta_info.json` on launch from each folder's `draft_meta_info.json`; don't edit the registry by hand.
- The list is sorted by `tm_draft_modified` (microseconds): a stale date puts the project at the very bottom.

## The macOS sandbox

CapCut runs in the App Sandbox and can read only `~/Movies` and files picked in its own dialogs. Media outside `~/Movies` (`~/Desktop`, `~/Downloads`, …) makes the project open with **"Link media — Couldn't find some of the imported media files"**. Every path in `materials.videos[].path` / `audios[].path` must point inside `~/Movies`, ideally into `<project>/assets/…`. The fork's `save_draft` copies the media there and rewrites the paths (`relocate_deployed_draft`).

## Never write into an open project

CapCut keeps the open project in memory, doesn't watch the files, and its autosave overwrites any external edit. Before building or editing:

```bash
osascript -e 'quit app "CapCut"'        # may print "User canceled" - the process still quits
pgrep -f "CapCut.app/Contents/MacOS/CapCut" || echo closed   # right after launch CapCut ignores quit - repeat
# ... build / edit the project ...
rm -f "<project>/.locked"               # if one is left
open -a CapCut                          # new and changed projects are picked up on launch
```

Ask the user before quitting CapCut if they may be editing something. A new project only appears in the list after CapCut restarts.

## Editing an existing project

Write small scripts next to `scripts/capcut_project.py` and import from it:

- `load(project)` — read the timeline (`project` is a name or a folder path).
- `edit(project, change)` — refuses to run while CapCut is open, keeps `draft_info.json.before-edit` on the first write (the user's manual work), runs `change(draft, project_dir)` on every timeline copy and saves.
- `keyframe`, `keyframe_group`, `ease_out`, `set_clip_to_last_keys` — keyframes in CapCut's format; `main_track(draft)` — clips of the magnetic track left to right.
- `marks_on`, `marked_segments`, `text_segments`, `color_name` — find clips by marker colour or title, text blocks by their text.

`$PY scripts/markers.py <project> [--words <name>.words.json]` lists every marker with its colour, timeline and source time, and the clip it sits on (and the word under it, while the clip is where `cutdraft.py` put it). Read-only, safe with CapCut open — but CapCut writes new markers to disk only on autosave.

## Canvas and orientation

- Portrait is set in `create_draft` (`width: 1080, height: 1920`) and stored in `canvas_config`; without it the preview opens 16:9.
- iPhone stores portrait video as 1920×1080 + `rotation=-90`. The material (`materials.videos[].width/height`) must hold the displayed size 1080×1920, as CapCut writes it, and `check_flag = 62978047`. Otherwise the selection box is landscape and keyframed scale moves only the box, not the picture. `cutdraft.py` fixes both (`fix_video_sizes`).

## Keyframes, easing, markers

- Clip keyframes are `segment["common_keyframes"]`: one group per property (`KFTypePositionX/Y`, `KFTypeScaleX`, `KFTypeRotation`, `KFTypeAlpha`; text opacity is `KFTypeGlobalAlpha`). A group's `material_id` must be **empty** — with a non-empty one CapCut applies it to another material and nothing happens on the clip.
- `time_offset` is **source** time of the clip (`source_timerange.start` + offset inside the clip), in microseconds. CapCut keeps the clip's static `clip.scale/transform` equal to the last keyframe's values.
- Easing is a CapCut preset referenced by `graphID` → an entry in the root `keyframe_graph_list` (`resource_id`, `resource_name`). One entry per keyframe: CapCut duplicates a shared one and resets the references. "Ease Out" = `7002056258991690241`, the keyframe's left handle at 42% of the incoming span.
- CapCut regenerates keyframe group ids on save — you can't tag "your" keys by id.
- A clip marker lives in `materials.time_marks` (`mark_items`: `title`, `color`, `time_range`); the clip points at its group through `extra_material_refs`. Marker time is source time; its timeline position is `target.start + (mark − source.start)`. Timeline markers are in the root `time_marks`.

## What the fork changes vs. upstream

Without these, CapCut 8.2 on macOS breaks:

1. **Projects folder.** Upstream knows only the JianYing folder on macOS; `~/Movies/CapCut/...com.lveditor.draft` is added (`save_draft_impl.py`).
2. **Sandbox.** Media paths point to the copy inside the project (`relocate_deployed_draft()`), otherwise "Link media".
3. **Metadata.** The template carries 2025 dates and someone else's path, burying the project at the bottom of the list; `relocate_deployed_draft()` sets fresh dates, a new `draft_id`, name and path.
4. **SRT without a font** crashed with `NameError: font_type` (`pyJianYingDraft/script_file.py`).
5. **Video size and `check_flag`** for rotated phone video (`cutdraft.py::fix_video_sizes`).

## Before handing over

1. Rebuilt the project → restarted CapCut → it is first in the list, no "Link media".
2. Timeline length equals the sum of segments; captions sit on their own track.
3. Disk: `save_draft` copies the whole source into the project — 600 MB of footage = 600 MB more in `~/Movies`.

## Not available on macOS

The upstream web preview (`web_preview.py`, `http://127.0.0.1:9001/preview`) and CapCut hot reload (`desktop_companion.py`, MCP tool `capcut_reload_desktop`) are hard-wired to Windows paths. Use direct calls and restart CapCut by hand.
