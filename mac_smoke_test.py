"""Check a macOS install end to end: speech -> Whisper -> a CapCut project in CapCut's list.

Usage: .venv/bin/python mac_smoke_test.py

Makes a 1080x1920 test video with a spoken English line (macOS `say`), builds the
project "VectCutAPI_smoke_test" through cutdraft.py (transcription included; the first
run downloads the Whisper model, ~1.6 GB) and checks what CapCut will find on disk.
Then quit and reopen CapCut: the project should be first in the list and open with
no "Link media" window. Delete it in CapCut afterwards.
"""
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECTS = os.path.expanduser("~/Movies/CapCut/User Data/Projects/com.lveditor.draft")
NAME = "VectCutAPI_smoke_test"
LINE = "This is a test of the VectCut API install. If you can read this, it works."


def fail(msg):
    sys.exit(f"FAIL: {msg}")


def check_env():
    if platform.system() != "Darwin":
        fail("macOS only")
    if platform.machine() != "arm64":
        fail("Apple Silicon needed for mlx-whisper")
    for tool in ("ffmpeg", "ffprobe", "say"):
        if not shutil.which(tool):
            fail(f"{tool} not found on PATH (ffmpeg: `brew install ffmpeg`)")
    if not os.path.isdir("/Applications/CapCut.app"):
        fail("CapCut not found in /Applications")
    if not os.path.isdir(PROJECTS):
        fail(f"{PROJECTS} missing: open CapCut once and create any project, then rerun")
    cfg = os.path.join(HERE, "config.json")
    if not os.path.isfile(cfg):
        fail("config.json missing: see INSTALL.md")
    if '"capcut_legacy"' not in open(cfg).read():
        fail('config.json must set "draft_profile": "capcut_legacy"')
    if subprocess.run(["pgrep", "-f", "CapCut.app/Contents/MacOS/CapCut"], capture_output=True).returncode == 0:
        print("note: CapCut is running; the project shows up after you restart it")


def make_video(work):
    aiff, mov = os.path.join(work, "line.aiff"), os.path.join(work, "smoke.mov")
    subprocess.run(["say", "-o", aiff, LINE], check=True)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=30",
                    "-i", aiff, "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", mov], check=True)
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", mov],
                               capture_output=True, text=True, check=True).stdout)
    return mov, dur


def main():
    check_env()
    work = tempfile.mkdtemp(prefix="vectcut_smoke_")
    mov, dur = make_video(work)
    plan = os.path.join(work, "plan.json")
    json.dump({"source": mov, "name": NAME, "language": "en", "max_words": 3,
               "segments": [[0, round(dur, 2)]], "hooks": [[0, 2.0]], "last_wins": [[0, round(dur, 2)]]}, open(plan, "w"))
    r = subprocess.run([sys.executable, os.path.join(HERE, "cutdraft.py"), plan], capture_output=True, text=True)
    if r.returncode:
        fail("cutdraft.py failed:\n" + r.stderr[-3000:])
    out = json.loads(r.stdout.strip().splitlines()[-1])

    proj = os.path.join(PROJECTS, NAME)
    if os.path.realpath(out["draft"]) != os.path.realpath(proj):
        fail(f"project was not deployed into CapCut's folder, got {out['draft']}")
    draft = json.load(open(os.path.join(proj, "draft_info.json")))
    paths = [m["path"] for m in draft["materials"]["videos"]]
    outside = [p for p in paths if not os.path.realpath(p).startswith(os.path.realpath(os.path.expanduser("~/Movies")))]
    if outside:
        fail(f"media outside ~/Movies, CapCut will ask to link it: {outside}")
    words = open(os.path.join(work, NAME + ".transcript.txt")).read().strip()
    if "test" not in words.lower():
        fail(f"Whisper transcript looks wrong: {words!r}")
    main, *rest = draft["tracks"]
    if main.get("flag") != 0 or len(main["segments"]) != 1:
        fail("the rough cut is not on the main track")
    shown = [t.get("name") for t in rest if t["type"] == "video" and not t.get("attribute", 0) & 2]
    if shown:
        fail(f"overlay video tracks should be hidden: {shown}")
    if rest and rest[0]["type"] != "text":
        fail("captions should sit right above the main track")
    tracks = [(t["type"], t.get("name") or "main", len(t["segments"]),
               "hidden" if t.get("attribute", 0) & 2 else "shown") for t in draft["tracks"]]
    shutil.rmtree(work, ignore_errors=True)
    print(json.dumps({"ok": True, "project": proj, "tracks": tracks, "captions": out["captions"],
                      "transcript": words}, ensure_ascii=False, indent=1))
    print(f"\nOK. Quit and reopen CapCut: '{NAME}' should be first in the list and play with captions;\n"
          "the candidates and hooks tracks above the main one are hidden.")


if __name__ == "__main__":
    main()
