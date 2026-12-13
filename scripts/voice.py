"""Voice replies: audio made with the user's own cloned voice -> a WhatsApp voice note.

    python -X utf8 voice.py tighten FILE [FILE ...] [--pause 0.08]
    python -X utf8 voice.py hear FILE [FILE ...] [--lang ar]

tighten  shortens every pause to --pause seconds and writes FILE's tight copy next to it
         (r0_1.mp3 -> r0_1_tight.mp3). Generated speech stops for about half a second between phrases;
         a real voice note runs straight on.
hear     prints each file's length, its pauses, and what local Whisper hears in it. You can't listen to
         audio, so this is how you catch a misread or clipped word before the user hears it.
Both need ffmpeg on PATH. Nothing leaves the machine.

send.py imports to_voice_note(): WhatsApp voice notes are OGG/Opus mono, sent together with their
length in seconds and a waveform of 64 bars (0-100), which the app draws next to the play button.
"""
import argparse
import array
import hashlib
import os
import subprocess
import sys

BARS = 64
SR = 44100
HOP = SR // 200  # 5 ms steps for finding pauses
MAX_PAUSE = 0.08  # s; about the length of a stop consonant, so it isn't heard as a pause
MIME = "audio/ogg; codecs=opus"


def _run(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True)
    except FileNotFoundError:
        sys.exit(f"{cmd[0]} isn't installed: voice replies need ffmpeg (with ffprobe) on PATH")
    if r.returncode:
        raise RuntimeError(f"{cmd[0]} failed: {r.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return r.stdout


def seconds(path):
    """Length of an audio file, or None when it can't be read as audio."""
    try:
        return float(_run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                           "format=duration", "-of", "default=nw=1:nk=1", path]).strip())
    except (RuntimeError, ValueError, OSError):
        return None


def fingerprint(path):
    """Short hash of the file's bytes: an approval covers this exact recording, not just its name."""
    try:
        with open(path, "rb") as f:
            return hashlib.sha1(f.read()).hexdigest()[:12]
    except OSError:
        return "missing"


def waveform(path):
    """64 bars, 0-100, from the mean level of each slice of the audio."""
    pcm = array.array("h")
    pcm.frombytes(_run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", "8000", "-f", "s16le", "-"]))
    n = max(1, len(pcm) // BARS)
    bars = [sum(abs(v) for v in pcm[i * n:(i + 1) * n]) / n for i in range(BARS)]
    top = max(bars) or 1
    return [round(100 * b / top) for b in bars]


def to_voice_note(path):
    """{'bytes': OGG/Opus, 'seconds': int, 'waveform': [64 ints]} for a file in any format ffmpeg reads."""
    ogg = _run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:a:0", "-map_metadata", "-1", "-ac", "1",
                "-ar", "48000", "-c:a", "libopus", "-b:a", "32k", "-application", "voip", "-f", "ogg", "-"])
    return {"bytes": ogg, "seconds": max(1, round(seconds(path) or 0)), "waveform": waveform(path)}


def _samples(path):
    import numpy as np
    raw = _run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:a:0", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"])
    return np.frombuffer(raw, np.float32)


def _sound_end(level, i, j, gap):
    """The step after the last soft sound that runs on from step i, with silences shorter than gap."""
    end = t = i
    while t < j and t - end < gap:
        if level[t] > -42:
            end = t + 1
        t += 1
    return end


def pauses(x, min_s=0.12):
    """[(start, end)] in samples: the stops between words that last min_s or more, breaths included.

    A stop is anything over 26 dB quieter than the speech, except the soft end of the word before it.
    Real silence is 55 dB or more down, and a soft ending 27-40 dB, so the start moves past:
    - sound that runs on from the word with no 60 ms of silence: the whispered «ها» of «نظبطها», or a
      vowel that a calm voice lets die away;
    - then one last syllable after a closed mouth: the «بي» of «صاحبي», the «ك» of «عونك». It comes
      within 0.13 s; a breath comes later than that."""
    import numpy as np
    k = len(x) // HOP
    level = 20 * np.log10(np.sqrt((x[:k * HOP].reshape(k, HOP) ** 2).mean(1)) + 1e-9)
    level -= np.percentile(level, 80)
    steps = SR / HOP  # per second
    out, i = [], 0
    while i < k:
        j = i
        while j < k and level[j] < -26:
            j += 1
        if j > i:
            end = i
            if i > 0:
                end = min(_sound_end(level, i, j, 0.06 * steps), i + int(0.6 * steps))
                last = next((t for t in range(end, min(j, end + int(0.13 * steps))) if level[t] > -42), None)
                if last is not None:
                    end = min(_sound_end(level, last, j, 0.03 * steps), last + int(0.3 * steps))
            if (j - end) * HOP >= min_s * SR:
                out.append((end * HOP, j * HOP))
        i = max(j, i + 1)
    return out


def tighten(src, dst, pause=MAX_PAUSE):
    """Cut the middle out of every pause, leaving `pause` seconds, with a short crossfade at each join.
    Quiet audio at the very start and end is trimmed too. Returns (seconds before, seconds after)."""
    import numpy as np
    x = _samples(src)
    fade = int(0.008 * SR)
    side = max(fade, int(pause * SR / 2))
    ramp = np.linspace(0, 1, fade, dtype=np.float32)
    keep, at = [], 0
    for a, b in pauses(x, min_s=max(0.12, pause + 0.03)):
        if a < 0.02 * SR:            # silence before the first word
            at = max(0, b - side)
        elif b > len(x) - 0.03 * SR:  # silence after the last word
            keep.append((at, min(len(x), a + int(0.12 * SR))))
            at = None
            break
        else:
            keep.append((at, a + side + fade // 2))
            at = b - side - fade // 2
    if at is not None:
        keep.append((at, len(x)))
    y = x[keep[0][0]:keep[0][1]].copy()
    for a, b in keep[1:]:
        z = x[a:b].copy()
        y[-fade:] = y[-fade:] * (1 - ramp) + z[:fade] * ramp
        y = np.concatenate([y, z[fade:]])
    y[:fade] *= ramp
    y[-fade:] *= ramp[::-1]
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                        "-b:a", "192k", dst], input=y.astype(np.float32).tobytes(), capture_output=True)
    if r.returncode:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[:300])
    return len(x) / SR, len(y) / SR


def main():
    p = argparse.ArgumentParser(description="Tighten or check recordings made with the user's cloned voice.")
    p.add_argument("mode", choices=["tighten", "hear"])
    p.add_argument("files", nargs="+")
    p.add_argument("--pause", type=float, default=MAX_PAUSE, help="tighten: longest pause to leave, in seconds")
    p.add_argument("--lang", default="ar", help="hear: the language spoken (ar, en, ...)")
    a = p.parse_args()
    if a.mode == "tighten":
        for f in a.files:
            stem, ext = os.path.splitext(f)
            if stem.endswith("_tight"):
                continue
            before, after = tighten(f, f"{stem}_tight{ext}", a.pause)
            print(f"{os.path.basename(stem)}_tight{ext}: {before:.1f}s -> {after:.1f}s")
        return
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from faster_whisper import WhisperModel

    from transcribe import MODEL, text_of
    model = WhisperModel(MODEL, device="cpu", compute_type="int8", local_files_only=True)
    for f in a.files:
        s = seconds(f)
        if s is None:
            print(f"{os.path.basename(f)}: not readable audio")
            continue
        segs, _ = model.transcribe(f, language=a.lang, beam_size=5, vad_filter=True)
        gaps = [(end - start) / SR for start, end in pauses(_samples(f))]
        print(f"{os.path.basename(f)} ({s:.1f}s, {len(gaps)} pauses, {sum(gaps):.1f}s in all) heard: "
              f"{text_of(segs)}", flush=True)


if __name__ == "__main__":
    main()
