#!/usr/bin/env python3
"""One pass before cutting: audio -> speech islands -> Whisper with word timestamps.

Usage (needs mlx_whisper from the VectCutAPI venv):
  <repo>/.venv/bin/python <repo>/skills/capcut-montage-example/scripts/prep.py <video> <out_dir> [--language en]

Writes to <out_dir>:
  islands.json - [{"i", "start", "end", "text", "words": [[word, start, end], ...]}]
  islands.txt  - one line per island: "#i start-end (length) text";
                 "‖@t" inside the text marks a pause >= 0.8 s between words (Whisper glued a
                 restart or a retake onto the take), t is the middle of the pause: a ready cut point.
Island bounds already include 0.1 s of air - put them into the plan as they are.
Without --language Whisper detects the language itself.
"""
import json, os, re, subprocess, sys, wave
import numpy as np

AIR, MIN_SIL, MIN_ISL, GAP = 0.1, 0.45, 0.25, 0.8
# Whisper's hallucinations on silence and noise.
JUNK = re.compile(r"продолжение следует|субтитры (сделал|создавал)|редактор субтитров|спасибо за просмотр|"
                  r"звучит музыка|thanks? for watching|subtitles by|please subscribe|\[music\]", re.I)

args = sys.argv[1:]
language = None
if "--language" in args:
    k = args.index("--language"); language = args[k + 1]; del args[k:k + 2]
src, out = args[0], args[1]
os.makedirs(out, exist_ok=True)
wav = os.path.join(out, "audio.wav")
if not os.path.exists(wav):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", src, "-vn", "-ac", "1", "-ar", "16000", wav], check=True)
w = wave.open(wav); sr = w.getframerate()
a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
dur = len(a) / sr

# Silence threshold comes from the recording's own noise floor, not a constant: a quiet
# speaker on a phone mic sits around -45..-50 dB, and a fixed -35 dB eats the speech.
n = sr // 100
db = 20 * np.log10(np.sqrt((a[: len(a) // n * n].reshape(-1, n) ** 2).mean(1)) + 1e-9)
thr = float(np.percentile(db, 10)) + 15
voice = db > thr
isl, i, N = [], 0, len(voice)
while i < N:
    if voice[i]:
        j = i
        while j < N:
            if voice[j]:
                j += 1; continue
            k = j
            while k < N and not voice[k]: k += 1
            if (k - j) / 100 >= MIN_SIL or k == N: break
            j = k
        if (j - i) / 100 >= MIN_ISL: isl.append([i / 100, j / 100])
        i = j
    else:
        i += 1

import mlx_whisper
# Packs of <= 25 s (Whisper's window is 30 s): islands joined with 0.6 s of silence, one call per pack.
# One island per call is ~5x slower: every call decodes a full window.
SEP, PACK = 0.6, 25.0
spans = [[max(0, s - AIR), min(dur, e + AIR)] for s, e in isl]
packs, cur, ln = [], [], 0.0
for k, (s, e) in enumerate(spans):
    if cur and ln + (e - s) > PACK: packs.append(cur); cur, ln = [], 0.0
    cur.append(k); ln += (e - s) + SEP
if cur: packs.append(cur)
words = {k: [] for k in range(len(spans))}
gap = np.zeros(int(SEP * sr), dtype=np.float32)
for p in packs:
    buf, table, t = [], [], 0.0
    for k in p:
        s, e = spans[k]; chunk = a[int(s * sr): int(e * sr)]
        table.append((t, t + len(chunk) / sr, k, s)); buf += [chunk, gap]; t += len(chunk) / sr + SEP
    r = mlx_whisper.transcribe(np.concatenate(buf), path_or_hf_repo="mlx-community/whisper-large-v3-turbo",
                               language=language, word_timestamps=True, condition_on_previous_text=False)
    for sg in r["segments"]:
        for x in sg["words"]:
            mid = (x["start"] + x["end"]) / 2
            for t0, t1, k, s in table:
                if t0 - SEP / 2 <= mid < t1 + SEP / 2:
                    words[k].append([x["word"].strip(), round(min(max(x["start"], t0), t1) - t0 + s, 2),
                                     round(min(max(x["end"], t0), t1) - t0 + s, 2)]); break
res = []
for k, (s, e) in enumerate(spans):
    ws = words[k]; text = " ".join(x[0] for x in ws)
    if not ws or JUNK.search(text): continue
    res.append({"i": k, "start": round(s, 2), "end": round(e, 2), "text": text, "words": ws})

json.dump(res, open(os.path.join(out, "islands.json"), "w"), ensure_ascii=False)
with open(os.path.join(out, "islands.txt"), "w") as f:
    f.write(f"# {os.path.basename(src)}  {dur:.1f} s, silence threshold {thr:.0f} dB, islands with speech {len(res)}\n")
    for r in res:
        parts, prev = [], None
        for t, b, c in r["words"]:
            if prev is not None and b - prev >= GAP: parts.append(f"‖@{(prev + b) / 2:.2f}")
            parts.append(t); prev = c
        f.write(f"#{r['i']} {r['start']:.2f}-{r['end']:.2f} ({r['end'] - r['start']:.1f}) {' '.join(parts)}\n")
print(os.path.join(out, "islands.txt"))
