# Install on macOS (CapCut 8.2 + Claude Code)

Steps for a person or for an agent (Claude Code, Codex) doing the install. Each step has a check; don't move on until it passes. Run commands from the repo root unless stated otherwise.

## Requirements

- Mac on Apple Silicon (M1 or later): local Whisper runs on `mlx`.
- **CapCut for Mac, international build, 8.2** — from capcut.com or the App Store, not JianYing. Open it once and create any project, so that `~/Movies/CapCut/User Data/Projects/com.lveditor.draft` exists.
- Homebrew (https://brew.sh), ~3 GB free disk (venv + Whisper model), plus room for project copies of your footage in `~/Movies`.

## 1. Tools

```bash
brew install ffmpeg
python3 --version
```

Python must be 3.10–3.12. If it's older or missing: `brew install python@3.12` and use `python3.12` instead of `python3` below.

Check: `ffmpeg -version` and `ffprobe -version` print a version; `ls /Applications/CapCut.app` succeeds.

## 2. Code

```bash
git clone https://github.com/SoriUR/VectCutAPI.git ~/VectCutAPI
cd ~/VectCutAPI
python3 -m venv .venv
.venv/bin/pip install -r requirements-mac.txt
cp config.json.example config.json
```

Any folder works instead of `~/VectCutAPI`; the skills find the repo through their symlinks. `config.json.example` already has `"draft_profile": "capcut_legacy"` — keep it.

Check: `.venv/bin/python -c "import mlx_whisper, mcp_server"` exits silently.

## 3. Smoke test

```bash
.venv/bin/python mac_smoke_test.py
```

It makes a test video with a spoken line, transcribes it (the first run downloads the Whisper model, ~1.6 GB, a few minutes) and builds the project `VectCutAPI_smoke_test` in CapCut's folder. Check: it ends with `OK.`

Then quit and reopen CapCut: the project is first in the list, opens without a "Link media" window, and plays the test pattern with captions. An agent asks the user to confirm this — it can't see CapCut's window. Delete the test project in CapCut afterwards.

## 4. Skills

Claude Code loads skills from `~/.claude/skills`. Link them, so `git pull` updates them:

```bash
mkdir -p ~/.claude/skills
ln -s "$PWD/skills/capcut-draft" ~/.claude/skills/capcut-draft
ln -s "$PWD/skills/capcut-montage-example" ~/.claude/skills/capcut-montage-example
```

If a folder with that name already exists, stop and ask the user instead of replacing it. For Codex, link the same folders into `~/.codex/skills`.

- `capcut-draft` — how to build and edit CapCut projects from code (needed for anything else).
- `capcut-montage-example` — an example editing skill: cuts a talking-head video into a project for picking takes. Use as is or copy and adapt.

Check: start a new Claude Code session (skills load at start) and ask "what CapCut skills do you have?" — both are listed.

## 5. First real run

In a new Claude Code session: "Cut /path/to/video.MOV for CapCut, it's about <topic>". Claude closes CapCut (asks first), builds the project and reports what it dropped.

## Updating

```bash
cd ~/VectCutAPI && git pull && .venv/bin/pip install -r requirements-mac.txt
```

## Troubleshooting

- **Project not in the list** — CapCut was open during the build: quit and reopen it. If still missing, check the folder exists under `~/Movies/CapCut/User Data/Projects/com.lveditor.draft/`.
- **"Link media" window** — media path outside `~/Movies`; rebuild through `save_draft` / `cutdraft.py`, don't copy project folders by hand.
- **Project opens empty or loses edits** — something wrote into it while CapCut had it open; CapCut's autosave wins. Close CapCut before every build or edit.
- More in `skills/capcut-draft/SKILL.md`.
