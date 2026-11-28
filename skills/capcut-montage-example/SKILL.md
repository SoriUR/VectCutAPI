---
name: capcut-montage-example
description: Example editing skill — cut raw talking-head footage into an editable CapCut project for picking takes: drop pauses, false starts, broken and off-topic takes, put a rough cut from the last good take of each piece on the main track, and keep every good take and every opening-line variant on hidden tracks above it. Use when the user gives a .MOV/.MP4 and asks to cut, trim, clean up or rough-cut it for CapCut ("cut this video for CapCut", "make a CapCut project from this", "remove pauses and bad takes"). The CapCut mechanics come from the capcut-draft skill. A starting point to copy and adapt to your own way of editing.
---

# Cutting a talking-head video for CapCut (example)

This is an example of an editing skill on top of `capcut-draft`: it decides **what** to keep, `capcut-draft` knows **how** to put it into CapCut. Copy it, rename it and change the rules to match how you edit.

The setup it assumes: someone records themselves talking to a phone camera, portrait, in several takes; the result is not a finished mp4 but an **editable CapCut project** where they choose takes by hand.

Load `capcut-draft` first: it has the repo path (`$REPO`, `$PY`), the plan format of `cutdraft.py` and the rule about closing CapCut. Scripts of this skill are in `$REPO/skills/capcut-montage-example/scripts/`.

## The project it produces

A rough cut to refine, with the alternatives at hand. The user opens the project and sees one visible track that already plays as a video; the rest is hidden. Tracks bottom-up (laid out by `cutdraft.py`), nothing else:

1. **Main — the rough cut** (`last_wins`). CapCut's magnetic track: the last good hook, then each piece of the script in its last good take, in script order. The user swaps takes here and trims it into the final cut.
2. **Candidates** (`segments`), hidden — every cleanly finished take in shooting order, pauses removed, hook takes included. The user shows the track to pick a different take.
3. **Hooks** (`hooks`), hidden — only variants of the opening: the first 3–5 seconds, usually recorded several times in a row at the start, before the main thought.

Every track runs end to end from 0. The main track and hooks are copies of ranges from candidates: candidates lose nothing. Don't throw out a good take because it repeats — "last take wins" applies only to the main track. What doesn't go into candidates doesn't go into the project at all. No captions or effects at this stage.

## How people talk to the camera

A sentence comes in pieces — phrase, pause, continuation, pause. A piece is often repeated with different intonation, and then the whole sentence may come in one breath:

```
"I'm tired of carrying my laptop around like this"   — pause
"the thing is"                                       — pause
"an AI agent is running on it"                       — pause
"and it stops if I close the lid" ×3 (intonations)   — pause
"I'm tired of… (the whole sentence in one go)"
```

Expected: pauses cut out, all six pieces kept — the three repeats and the whole sentence.

## What to keep and what to drop

**Candidates** — a piece finished cleanly: no stumble, no cut-off, no restart. Repeats and different intonations count.

**Pauses** — silence longer than ~0.5 s — are cut completely. Leave ~0.1–0.15 s of air at the edges so the first and last sounds survive.

**Dropped:**
- cut-off ("and it stops if…" and silence), stumbled, restarted. A restart inside a piece with no pause ("I'm ti… I'm tired of carrying") — cut only the broken start, keep the finished part;
- off-topic talk: "wait, what did I say?", "OK, done", "let's say that's it", talk off camera.

**Hook** — a variant of the opening line: a short catchy phrase after which the main thought starts. An opening line said several times in a row is a hook: its takes go to both candidates and hooks. If none is visible (the first line isn't repeated and doesn't differ from the main text), leave `hooks` empty and say so in the report.

**Main track (last wins)** — for each piece of the script take its last good take from candidates. If the speaker ended with a whole sentence covering several pieces, it replaces them.

**The topic** tells script from chatter. If the user didn't say what the video is about, ask in one line; with no answer, infer it from the transcript: what is said many times is the script.

## Steps

1. **Prep** — one pass of `prep.py`: silence threshold from the noise floor, speech islands, Whisper with word timestamps.
   ```bash
   $PY $REPO/skills/capcut-montage-example/scripts/prep.py /abs/video.MOV /abs/work_dir [--language en]
   ```
   Read `work_dir/islands.txt`: a header line (audio length, silence threshold, island count), then one line per island, `#i start-end (length) text`; `islands.json` has the same islands with per-word times. Island bounds are the detected sound plus 0.1 s of air (Whisper may still put the first word right at the bound) — use them in the plan as they are. Short pauses (< 0.45 s) stay inside an island. `‖@t` marks a pause > 0.8 s between words where Whisper glued a restart or chatter onto a take; `t` is a ready cut point — a piece starts or ends there. The only other cut inside an island is a restart with no pause (see "Dropped"): cut between the last word of the broken start and the first word of the full take, taking the word times from `islands.json`. Nothing else. Typical Whisper junk on silence is already filtered.
2. **Plan** — write `work_dir/plan.json` with `source`, `name` (the name the user gave, else `<Topic>_select`), `language`, `segments`, `hooks`, `last_wins`, `"subtitles": false`.
3. **Build** — close CapCut (see `capcut-draft`), `$PY $REPO/cutdraft.py work_dir/plan.json`, then `open -a CapCut` (unless the user asked not to — then tell them to restart CapCut to see the project).
4. **Report**, then stop: the user refines the rough cut by hand now.

**Speed beats precision.** The user wants 80% of the result in 20% of the time: the whole cut is 3–5 minutes, not 15. One `prep.py` pass, one read, one build. Don't re-transcribe pieces, don't tune the silence threshold by hand, don't refine bounds to a tenth of a second — the user looks at every take anyway. Keep a doubtful piece (odd grammar, an unclear word) in candidates and name it in the report.

## Report

- Project name, length of the rough cut on the main track and how many pieces it has; how many candidates and hooks are on the hidden tracks.
- What was dropped, with its text and the reason: "cut off", "stumble", "off-topic".
- Doubtful pieces kept in candidates, and anything decided without a rule.
