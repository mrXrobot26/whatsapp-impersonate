"""Transcribe the voice notes in a folder with local Whisper (offline, on this PC's CPU).

    python -X utf8 -I transcribe.py DIR [--only 609,599] [--lang auto|ar|en] [--model NAME]

Writes DIR/transcripts.json: {"file": {"lang": "ar", "text": "..."}}, saved after every note, and
skips files already in it, so a rerun only does new ones. Notes go newest first (by the message
number in media.py's K_N_type names): on CPU a long backlog takes minutes, and the newest notes are
usually the ones still waiting for an answer. --only takes message numbers (#n) to do just those now;
run again without it for the rest. With --lang auto (default) the language is detected per note; a
note detected as something other than Arabic or English is redone as Arabic and marked "ar*".
Forcing Arabic on an English recording produces nonsense, which is why auto is the default.
Nothing leaves the machine; the model must already be downloaded.
"""
import argparse
import glob
import json
import os
import re
import sys
import time

AUDIO = (".ogg", ".opus", ".oga", ".m4a", ".mp3", ".wav", ".aac", ".amr", ".mp4", ".webm")
MODEL = "mobiuslabsgmbh/faster-whisper-large-v3-turbo"


def text_of(segments):
    return " ".join(s.text.strip() for s in segments).strip()


def msg_no(path):
    """The message number in media.py's K_N_type file names, or -1."""
    m = re.match(r"\d+_(\d+)_", os.path.basename(path))
    return int(m.group(1)) if m else -1


def main():
    p = argparse.ArgumentParser(description="Transcribe voice notes with local faster-whisper.")
    p.add_argument("dir")
    p.add_argument("--only", help="message numbers (#n) to transcribe now, comma separated")
    p.add_argument("--lang", default="auto", help="auto (default), ar, en, ...")
    p.add_argument("--model", default=MODEL)
    a = p.parse_args()
    files = [f for f in glob.glob(os.path.join(a.dir, "*")) if f.lower().endswith(AUDIO)]
    files.sort(key=lambda f: (msg_no(f), os.path.basename(f)), reverse=True)  # newest first
    out_path = os.path.join(a.dir, "transcripts.json")
    out = {}
    if os.path.exists(out_path):
        with open(out_path, encoding="utf-8") as f:
            out = json.load(f)
    todo = [f for f in files if os.path.basename(f) not in out]
    if a.only:
        keep = {int(v) for v in a.only.split(",") if v.strip()}
        todo = [f for f in todo if msg_no(f) in keep]
    print(f"{len(files)} audio files, {len(todo)} to transcribe now (newest first)", flush=True)
    if not todo:
        return
    from faster_whisper import WhisperModel
    try:
        model = WhisperModel(a.model, device="cpu", compute_type="int8", local_files_only=True)
    except Exception as e:  # model missing from the local cache
        sys.exit(f"model {a.model} is not on this PC ({e}). Downloading it (~1.6 GB) needs the user's OK.")
    for k, path in enumerate(todo, 1):
        name = os.path.basename(path)
        started, dur = time.time(), 0
        try:
            lang = None if a.lang == "auto" else a.lang
            segs, info = model.transcribe(path, language=lang, beam_size=5, vad_filter=True)
            text, used, dur = text_of(segs), info.language, info.duration or 0
            if a.lang == "auto" and info.language not in ("ar", "en"):
                segs, _ = model.transcribe(path, language="ar", beam_size=5, vad_filter=True)
                text, used = text_of(segs), "ar*"
        except Exception as e:
            text, used = f"[failed: {e}]", "?"
        out[name] = {"lang": used, "text": text}
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print(f"[{k}/{len(todo)}] {name} ({dur:.0f}s audio, {time.time() - started:.0f}s) [{used}] {text}", flush=True)
    print(f"saved {out_path}")


if __name__ == "__main__":
    main()
