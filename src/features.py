"""Stage 3: measurements from frames, audio and transcript. Everything runs locally.

Run from the repo root:  python -m src.features <path>
`compute_features(video_path, work_dir, progress)` is the entry point the app uses.
It reads only the recording: no platform transcript, no network.
Visual and audio measurements are cached per recording; transcript measurements
are cheap and recomputed each time.

Screen layout assumed (found from face positions and persistent edges across all
samples, at 1280 px width): while a screen is shared the active speaker's video
is a 214x120 tile in the top-right corner; otherwise the speaker fills the frame.
"""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from pathlib import Path

import cv2
import numpy as np

from src.common import cache_dir, hms
from src.extract import FRAMES_DIR, extract_audio, extract_frames
from src.transcribe import read_wav, transcribe

FACE_MODEL = Path(__file__).parent / "assets" / "face_detection_yunet_2023mar.onnx"
TILE = (1066, 0, 1280, 120)  # x0, y0, x1, y1 at 1280 px frame width
MIN_FACE = 20  # px; smaller detections are artwork on the shared screen
BIG_FACE = 90  # px; a face this wide means full-frame speaker view

# The academy backdrop, as described by a person who looked at a contact sheet:
# near-black, large white figures and a black-and-white checkerboard, almost no
# colour, with the tutor sitting bottom centre. It is recognised from colour and
# contrast shares over the upper part of the speaker view; no image from any
# recording is stored. Only tutors use it, so it also marks "this is the tutor".
BACKDROP_TOP = 0.55          # look at the upper 55%, above the tutor's head and shoulders
BACKDROP_MIN_DARK = 0.45     # share of pixels that are near-black
BACKDROP_WHITE = (0.02, 0.35)  # share that is bright and unsaturated (the figures)
BACKDROP_MAX_COLOUR = 0.05   # share that is saturated; virtual scenery fails here
BACKDROP_MIN_EDGES = 0.02    # share on a sharp edge; a blank dark tile fails here
SKIP_START_S = 60.0          # recordings open on blank frames before anyone is on screen


# ---------------------------------------------------------------- visual

def backdrop_stats(region: np.ndarray) -> dict:
    """Colour and contrast shares over the upper part of a speaker view, at tile size."""
    x0, y0, x1, y1 = TILE
    small = cv2.resize(region, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA)
    top = small[: int(small.shape[0] * BACKDROP_TOP)]
    hsv = cv2.cvtColor(top, cv2.COLOR_BGR2HSV)
    sat, val = hsv[:, :, 1].astype(int), hsv[:, :, 2].astype(int)
    edges = cv2.Canny(cv2.cvtColor(top, cv2.COLOR_BGR2GRAY), 80, 160) > 0
    return {"dark": float((val < 60).mean()), "white": float(((val > 170) & (sat < 50)).mean()),
            "colour": float(((sat > 90) & (val > 60)).mean()), "edges": float(edges.mean())}


def is_backdrop(st: dict) -> bool:
    return (st["dark"] >= BACKDROP_MIN_DARK and BACKDROP_WHITE[0] <= st["white"] <= BACKDROP_WHITE[1]
            and st["colour"] <= BACKDROP_MAX_COLOUR and st["edges"] >= BACKDROP_MIN_EDGES)


def _stretches(times: list[float], flags: list[bool], min_len: float) -> list[dict]:
    """Runs of consecutive flagged samples lasting at least min_len seconds."""
    out, start = [], None
    for i, (t, f) in enumerate(zip(times, flags)):
        if f and start is None:
            start = t
        if start is not None and (not f or i == len(times) - 1):
            end = t
            if end - start >= min_len:
                out.append({"from": hms(start), "to": hms(end), "seconds": round(end - start)})
            start = None
    return out


def visual_features(cdir: Path) -> dict:
    """Per-frame face, brightness and backdrop numbers for the frames cached in cdir."""
    out_path = cdir / "visual_v3.json"
    if out_path.exists():
        return json.loads(out_path.read_text())
    fdir = cdir / FRAMES_DIR
    index = json.loads((fdir / "index.json").read_text())
    det = cv2.FaceDetectorYN.create(str(FACE_MODEL), "", (1280, 720), 0.6, 0.3, 50)
    rows: list[dict] = []
    for f in index["frames"]:
        img = cv2.imdecode(np.frombuffer((fdir / f["file"]).read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        h, w = img.shape[:2]
        det.setInputSize((w, h))
        _, faces = det.detect(img)
        faces = [] if faces is None else [x for x in faces if x[2] >= MIN_FACE]
        x0, y0, x1, y1 = TILE
        tile = img[y0:y1, x0:x1]
        tile_gray = cv2.cvtColor(tile, cv2.COLOR_BGR2GRAY)
        in_tile = [x for x in faces if x[0] + x[2] / 2 > x0 and x[1] + x[3] / 2 < y1 + 5]
        big = [x for x in faces if x[2] >= BIG_FACE]
        row = {"t": f["t"], "mode": "none", "face_luma": None, "backdrop": None,
               "tile_dark": bool(tile_gray.mean() < 60 and tile_gray.std() < 25)}
        pick = None
        if in_tile:
            pick, row["mode"] = max(in_tile, key=lambda x: x[2]), "tile"
        elif big:
            pick, row["mode"] = max(big, key=lambda x: x[2]), "full"
        if pick is not None:
            fx, fy, fw, fh = (int(max(0, v)) for v in pick[:4])
            face = cv2.cvtColor(img[fy:fy + fh, fx:fx + fw], cv2.COLOR_BGR2GRAY)
            row["face_luma"] = float(face.mean()) if face.size else None
            row["face_w"] = float(pick[2])
        # Where is the backdrop: in the corner tile (screen shared) or filling the frame?
        if is_backdrop(backdrop_stats(tile)):
            row["backdrop"] = "tile"
        elif row["mode"] != "tile" and is_backdrop(backdrop_stats(img)):
            row["backdrop"] = "full"
        rows.append(row)
    out = {"rows": rows}
    out_path.write_text(json.dumps(out))
    return out


def summarise_visual(vis: dict, tutor_spans: list[tuple[float, float]] | None = None) -> dict:
    """Shares over sampled frames after the first minute. A "tutor frame" shows the backdrop."""
    rows = [r for r in vis["rows"] if r["t"] >= SKIP_START_S] or vis["rows"]
    n = len(rows)
    if not n:
        return {}
    times = [r["t"] for r in rows]
    face = [r["mode"] != "none" for r in rows]
    tutor = [r["backdrop"] is not None for r in rows]
    # The tutor's face counts only when it is found in the same view as the backdrop.
    tutor_face = [r["backdrop"] is not None and r["mode"] == r["backdrop"] for r in rows]
    lum = [r["face_luma"] for r, tf in zip(rows, tutor_face) if tf and r["face_luma"] is not None]
    any_lum = [r["face_luma"] for r in rows if r["face_luma"] is not None]
    k = sum(tutor)
    first_where = lambda flags: next((hms(t) for t, f in zip(times, flags) if f), None)  # noqa: E731
    tt = [t for t, f in zip(times, tutor) if f]
    gaps = [(b - a, a, b) for a, b in zip([times[0]] + tt, tt + [times[-1]])]
    longest = max(gaps) if gaps else (0.0, 0.0, 0.0)
    out = {
        "frames": n,
        "face_share": round(sum(face) / n, 3),
        "face_luma_median": round(float(np.median(any_lum)), 1) if any_lum else None,
        "tutor_frames": k,
        "tutor_frame_share": round(k / n, 3),
        "tutor_face_share": round(sum(tutor_face) / k, 3) if k else None,
        "tutor_face_frames": sum(tutor_face),
        "tutor_face_luma_median": round(float(np.median(lum)), 1) if lum else None,
        "tutor_face_dim_share": round(float(np.mean(np.array(lum) < 70)), 3) if lum else None,
        "tutor_gap_longest_s": round(longest[0]),
        "tutor_gap_from": hms(longest[1]), "tutor_gap_to": hms(longest[2]),
        "tutor_gaps_over_5min": sum(g[0] >= 300 for g in gaps),
        "first_tutor_frame": hms(tt[0]) if tt else None,
        # Example moments for the evidence lines.
        "first_frame": hms(times[0]),
        "other_background_at": first_where([f and not t for f, t in zip(face, tutor)]),
        "tutor_no_face_at": first_where([t and not tf for t, tf in zip(tutor, tutor_face)]),
        "tutor_dim_face_at": first_where([tf and (r["face_luma"] or 255) < 70 for tf, r in zip(tutor_face, rows)]),
        "full_view_share": round(sum(r["mode"] == "full" for r in rows) / n, 3),
        "blank_tile_share": round(sum(r["tile_dark"] and r["mode"] == "none" and r["backdrop"] is None for r in rows) / n, 3),
    }
    if tutor_spans:
        # Frames taken while the tutor's voice was active (estimate from speakers.py).
        starts = np.array([s for s, _ in tutor_spans])
        ends = np.array([e for _, e in tutor_spans])
        sel = [bool(((starts - 1 <= r["t"]) & (r["t"] <= ends + 1)).any()) for r in rows]
        if sum(sel):
            out["tutor_voice_frames"] = sum(sel)
            out["tutor_seen_while_speaking"] = round(sum(f for f, s in zip(tutor, sel) if s) / sum(sel), 3)
    return out


# ---------------------------------------------------------------- audio

SR = 16000
PITCH_WIN = 1024
PITCH_HOP = 1600  # one pitch estimate per 100 ms


def _pitch_track(audio: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Autocorrelation pitch per 100 ms. Returns times, f0 (0 = unvoiced), rms dB."""
    n = (len(audio) - PITCH_WIN) // PITCH_HOP
    if n <= 0:
        return np.zeros(0), np.zeros(0), np.zeros(0)
    lo, hi = SR // 500, SR // 75
    win = np.hanning(PITCH_WIN).astype(np.float32)
    f0 = np.zeros(n, dtype=np.float32)
    db = np.zeros(n, dtype=np.float32)
    for b in range(0, n, 4096):
        idx = np.arange(b, min(n, b + 4096))
        frames = np.stack([audio[i * PITCH_HOP: i * PITCH_HOP + PITCH_WIN] for i in idx])
        db[idx] = 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-6)
        frames = (frames - frames.mean(axis=1, keepdims=True)) * win
        spec = np.fft.rfft(frames, 2 * PITCH_WIN, axis=1)
        ac = np.fft.irfft(spec * np.conj(spec), axis=1)[:, :hi + 1]
        peak = ac[:, lo:hi + 1].argmax(axis=1) + lo
        strength = ac[np.arange(len(idx)), peak] / (ac[:, 0] + 1e-9)
        f0[idx] = np.where(strength > 0.45, SR / peak, 0.0)
    return np.arange(n) * PITCH_HOP / SR, f0, db


def audio_track(cdir: Path) -> dict:
    """Speech regions (Silero VAD) and a 100 ms pitch/energy track, cached as .npz."""
    out_path = cdir / "audio_track.npz"
    if out_path.exists():
        z = np.load(out_path)
        return {k: z[k] for k in z.files}
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    audio = read_wav(cdir / "audio16k.wav")
    spans = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=500))
    speech = np.array([[s["start"] / SR, s["end"] / SR] for s in spans], dtype=np.float32).reshape(-1, 2)
    t, f0, db = _pitch_track(audio)
    out = {"speech": speech, "t": t.astype(np.float32), "f0": f0, "db": db,
           "duration": np.array(len(audio) / SR), "clip_share": np.array(float((np.abs(audio) > 0.99).mean()))}
    np.savez_compressed(out_path, **out)
    return out


def _in_spans(t: np.ndarray, spans: np.ndarray) -> np.ndarray:
    if len(spans) == 0:
        return np.zeros(len(t), dtype=bool)
    i = np.searchsorted(spans[:, 0], t, side="right") - 1
    return (i >= 0) & (t <= spans[np.clip(i, 0, len(spans) - 1), 1])


def _voice_stats(f0: np.ndarray, db: np.ndarray, prefix: str) -> dict:
    voiced = f0[f0 > 0]
    if len(voiced) < 50:
        return {}
    semis = 12 * np.log2(voiced / np.median(voiced))
    return {
        f"{prefix}pitch_median_hz": round(float(np.median(voiced)), 1),
        f"{prefix}pitch_sd_semitones": round(float(semis.std()), 2),
        f"{prefix}pitch_range_semitones": round(float(np.percentile(semis, 95) - np.percentile(semis, 5)), 2),
        f"{prefix}energy_sd_db": round(float(db.std()), 2),
    }


def summarise_audio(track: dict, tutor_spans: list[tuple[float, float]] | None = None) -> dict:
    dur = float(track["duration"])
    speech, t, f0, db = track["speech"], track["t"], track["f0"], track["db"]
    speech_s = float((speech[:, 1] - speech[:, 0]).sum()) if len(speech) else 0.0
    gaps = speech[1:, 0] - speech[:-1, 1] if len(speech) > 1 else np.zeros(0)
    in_speech = _in_spans(t, speech)
    noise = float(np.percentile(db[~in_speech], 50)) if (~in_speech).sum() > 20 else float(db.min())
    level = float(np.percentile(db[in_speech], 50)) if in_speech.sum() > 20 else noise
    out = {
        "speech_share": round(speech_s / dur, 3),
        "silence_share": round(1 - speech_s / dur, 3),
        "long_silences": int((gaps >= 10).sum()),
        "long_silence_s": round(float(gaps[gaps >= 10].sum())),
        "longest_silence_s": round(float(gaps.max())) if len(gaps) else 0,
        "longest_silence_from": hms(float(speech[int(gaps.argmax()), 1])) if len(gaps) else None,
        "speech_level_db": round(level, 1),
        "noise_floor_db": round(noise, 1),
        "snr_db": round(level - noise, 1),
        "clip_share": round(float(track["clip_share"]), 5),
    }
    out.update(_voice_stats(f0[in_speech], db[in_speech], "all_"))
    if tutor_spans:
        sel = _in_spans(t, np.array(tutor_spans, dtype=np.float32)) & in_speech
        out.update(_voice_stats(f0[sel], db[sel], "tutor_"))
        tutor_s = sum(e - s for s, e in tutor_spans)
        out["tutor_talk_share_of_class"] = round(tutor_s / dur, 3)
    return out


# ---------------------------------------------------------------- transcript

RX = {
    "greeting": r"\b(good (morning|afternoon|evening)|hello|hi (everyone|all|guys|kids|dear)|welcome)\b",
    "rapport": r"\b(how are you|how was (your|the) (day|school|week|weekend|holiday|vacation|exam)|how is (your|the) (day|school)"
               r"|had your (food|dinner|lunch|breakfast)|what did you (do|eat|have)|did you (eat|have (your )?(food|dinner|lunch|breakfast))"
               r"|how('s| is) (everyone|everybody)|are you (all )?(fine|good|ready|excited|happy)|what('s| is) (special|new)"
               r"|nice to (meet|see) you|introduce (yourself|yourselves)|which (class|grade|school|standard)|where are you from"
               r"|what('s| is) your name|tell me your name|your hobb)",
    "teach_start": r"\b(last class|previous class|last session|previous session|last week|revis|recap|today('s| we| i| our)"
                   r"|topic|let's (start|begin)|let us (start|begin)|share (my|the) screen|see (my|the) screen|screen (is )?visible)",
    "praise": r"\b(very good|good job|great job|well done|excellent|superb?|brilliant|awesome|fantastic|wonderful|perfect"
              r"|good (try|attempt|answer|thinking|move|boy|girl|one)|nice (try|move|one|answer)|correct|exactly|that's right"
              r"|clap|amazing|great|proud of you)\b",
    "homework": r"\b(home ?work|assignment|worksheet|practice (it|this|these|at home|puzzles)|puzzles? to solve"
                r"|sen[dt] (it |you |that )?(in|to|on) (the )?(group|whatsapp)|in the group)\b",
    "goodbye": r"\b(bye|good ?night|see you|take care|thank you (all|everyone|so much|children|kids))",
    "recap": r"\b(next class|next session|that's (all|it) for today|any (doubts?|questions?)"
             r"|what (did|have) (we|you) learn|today we (learn|saw|studied|discussed))",
    "new_joiner": r"\b(new (student|joiner|joinee|friend|member|kid|child|admission)|joined (new|today)|first (class|day|session)"
                  r"|introduce (yourself|yourselves|your ?self)|self[- ]intro)",
    "encourage_try": r"\b(try|think|take your time|no problem|don't worry|it's okay|you can do)\b",
    "activity": r"\b(puzzles?|quiz|game|activity|video|let's play|your turn|who (can|will) (solve|tell|find)|story)\b",
}
RX["wrapup"] = RX["goodbye"] + "|" + RX["recap"]  # any closing wording

# ---- Malayalam and Hindi phrase tables -------------------------------------------------
# One table per language: category -> (native-script phrases, romanised spellings).
# Categories are the keys of RX above, plus "question" for question words.
# A native-script phrase matches at the start of a word; a trailing * lets the word carry
# on (Malayalam joins endings to the stem). Romanised spellings match whole words only.
# To add a phrase, add it to the right row. Keep to phrases you are sure of.

PHRASES_ML = {
    "greeting": (["നമസ്കാരം*", "നമസ്തേ", "സ്വാഗതം*", "ഹലോ", "ഗുഡ് മോർണിംഗ്", "ഗുഡ് മോർണിങ്", "ഗുഡ് ഈവനിംഗ്", "ഗുഡ് ഈവനിങ്"],
                 ["namaskaram", "namaskaaram", "swagatham"]),
    "rapport": (["സുഖമാണോ", "സുഖമല്ലേ", "സുഖം തന്നെ*", "എന്തൊക്കെയുണ്ട്", "വിശേഷം*", "വിശേഷങ്ങൾ*", "ഭക്ഷണം കഴിച്ചോ", "ചോറ് ഉണ്ടോ",
                 "പേര് എന്താ*", "പേരെന്താ*"],
                ["sukhamano", "sukhamaano", "sugamano", "sukhamalle", "enthokke undu", "enthokkeyundu", "vishesham",
                 "bhakshanam kazhicho"]),
    "teach_start": (["കഴിഞ്ഞ ക്ലാസ*", "ഇന്ന് നമ്മൾ", "ഇന്ന് നമുക്ക്", "തുടങ്ങാം"],
                    ["kazhinja class", "innu nammal", "thudangam"]),
    "praise": (["നന്നായി*", "കൊള്ളാം", "മിടുക്കൻ", "മിടുക്കി", "അടിപൊളി*", "ശരിയാണ്", "വളരെ നല്ല*", "സൂപ്പർ", "വെരി ഗുഡ്", "ഗുഡ് ജോബ്",
                "കറക്റ്റ്*"],
               ["nannayi", "nannayittundu", "kollam", "midukkan", "midukki", "adipoli", "sheriyanu", "shariyanu"]),
    "homework": (["ഗൃഹപാഠ*", "ഹോംവർക്ക്*", "ഹോം വർക്ക്*"], ["grihapadam", "gruhapadam"]),
    "goodbye": (["പിന്നെ കാണാം", "നാളെ കാണാം", "വീണ്ടും കാണാം", "ബൈ", "ടാറ്റാ", "ഗുഡ് നൈറ്റ്", "ശുഭരാത്രി"],
                ["pinne kaanam", "pinne kanam", "nale kaanam", "nale kanam", "veendum kaanam", "veendum kanam"]),
    "recap": (["അടുത്ത ക്ലാസ*", "ഇന്ന് നമ്മൾ പഠിച്ച*", "എന്താണ് പഠിച്ചത്", "സംശയ*"],
              ["adutha class", "samshayam", "samsayam"]),
    "new_joiner": (["പുതിയ കുട്ടി*", "പുതിയ ആൾ*", "പുതിയ ഫ്രണ്ട്*", "പരിചയപ്പെടുത്ത*", "പരിചയപ്പെടാം"],
                   ["puthiya kutti", "parichayappedam"]),
    "encourage_try": (["ശ്രമിക്ക*", "ആലോചിക്ക*", "സാരമില്ല", "കുഴപ്പമില്ല", "പേടിക്കേണ്ട", "പേടിക്കണ്ട"],
                      ["saramilla", "saaramilla", "kuzhappamilla", "shramikku"]),
    "activity": (["കളിക്ക*", "കളി", "പസിൽ*", "ക്വിസ്*", "വീഡിയോ*", "ഗെയിം*", "കഥ*"], ["kalikkam", "katha"]),
    "question": (["ആണോ", "അല്ലേ", "എന്താണ്", "എന്താ", "എന്ത്", "എങ്ങനെ*", "എവിടെ*", "ആരാണ്", "ആര്", "എപ്പോൾ", "എപ്പോഴാ*", "എത്ര*",
                  "ഏത്", "ഏതാണ്", "എന്തുകൊണ്ട്*", "എന്തിനാ*"],
                 ["aano", "enthanu", "enthaanu", "entha", "engane", "evide", "aaranu", "eppol", "ethra"]),
}

PHRASES_HI = {
    "greeting": (["नमस्ते", "नमस्कार", "स्वागत", "हेलो", "हैलो", "सुप्रभात", "गुड मॉर्निंग", "गुड इवनिंग"],
                 ["namaste", "namaskar", "swagat"]),
    "rapport": (["कैसे हो", "कैसे हैं", "कैसी हो", "कैसी हैं", "क्या हाल", "कैसा रहा", "खाना खाया", "खाना खा लिया", "आपका नाम", "तुम्हारा नाम"],
                ["kaise ho", "kaise hain", "kaise hai", "kaisi ho", "kya haal", "kaisa raha", "khana khaya"]),
    "teach_start": (["पिछली क्लास", "पिछली कक्षा", "आज हम", "शुरू करते", "शुरू करें"],
                    ["pichli class", "pichhli class", "aaj hum", "aaj ham", "shuru karte", "shuru karein"]),
    "praise": (["बहुत अच्छा", "बहुत अच्छे", "बहुत अच्छी", "बहुत बढ़िया", "बढ़िया", "शाबाश", "बिल्कुल सही", "सही जवाब", "सही है", "वेरी गुड",
                "गुड जॉब"],
               ["bahut accha", "bahut acha", "bahut achha", "bahut acche", "bahut badhiya", "shabash", "shabaash",
                "bilkul sahi", "sahi jawab", "sahi hai"]),
    "homework": (["गृहकार्य", "होमवर्क", "होम वर्क"], ["grihkarya", "grihakarya", "grihkary"]),
    "goodbye": (["फिर मिलेंगे", "फिर मिलते हैं", "कल मिलेंगे", "कल मिलते हैं", "अलविदा", "बाय", "टाटा", "शुभ रात्रि", "गुड नाइट"],
                ["phir milenge", "fir milenge", "phir milte hain", "fir milte hain", "kal milenge", "kal milte hain",
                 "alvida", "shubh ratri"]),
    "recap": (["अगली क्लास", "अगली कक्षा", "आज हमने", "क्या सीखा", "कोई सवाल", "कोई डाउट"],
              ["agli class", "aaj humne", "aaj hamne", "kya seekha", "kya sikha", "koi sawal", "koi doubt"]),
    "new_joiner": (["नया बच्चा", "नई बच्ची", "नया स्टूडेंट", "नई स्टूडेंट", "नया दोस्त", "नए दोस्त", "परिचय"],
                   ["naya baccha", "naya bachcha", "nayi bacchi", "naya student", "naya dost", "naye dost", "parichay"]),
    "encourage_try": (["कोशिश", "सोचो", "सोचिए", "कोई बात नहीं", "चिंता मत", "डरो मत"],
                      ["koshish", "socho", "sochiye", "koi baat nahi", "koi baat nahin", "chinta mat"]),
    "activity": (["खेल*", "पहेली*", "कहानी*", "वीडियो", "क्विज़", "क्विज", "गेम", "पज़ल", "पजल"], ["khel", "paheli", "kahani"]),
    "question": (["क्या", "क्यों", "क्यूँ", "क्यूं", "कैसे", "कैसा", "कैसी", "कौन", "कौनसा", "कहाँ", "कहां", "कब", "कितना", "कितने", "कितनी",
                  "किसने", "किसका"],
                 ["kya", "kyun", "kyon", "kyu", "kaise", "kaun", "kahan", "kitna", "kitne"]),
}

# (table, Unicode block of the script) per language.
PHRASE_TABLES = {"Malayalam": (PHRASES_ML, "\u0D00-\u0D7F"), "Hindi": (PHRASES_HI, "\u0900-\u097F")}
_NATIVE_WORD = re.compile("[\u0D00-\u0D7F]+|[\u0900-\u097F]+")
# Older Malayalam text writes the chillu letters as consonant + virama + joiner.
_CHILLU = {"ന്\u200d": "ൻ", "ര്\u200d": "ർ", "ല്\u200d": "ൽ", "ള്\u200d": "ൾ", "ണ്\u200d": "ൺ"}


def normalise(text: str) -> str:
    """One spelling per letter, so the tables match however the text was encoded."""
    for old, new in _CHILLU.items():
        text = text.replace(old, new)
    return unicodedata.normalize("NFC", text.replace("\u200c", "").replace("\u200d", ""))


def _native_rx(phrase: str, block: str) -> str:
    """Word edges written out as "no letter of this script next to it": \\b does not work
    inside these scripts, because vowel signs are not word characters."""
    body = r"\s+".join(re.escape(w) for w in normalise(phrase.rstrip("*")).split())
    return f"(?<![{block}]){body}" + ("" if phrase.endswith("*") else f"(?![{block}])")


def _language_rx(key: str) -> list[str]:
    parts = []
    for table, block in PHRASE_TABLES.values():
        native, roman = table.get(key, ([], []))
        parts += [_native_rx(p, block) for p in native]
        if roman:
            parts.append(r"\b(?:" + "|".join(r"\s+".join(map(re.escape, p.split())) for p in roman) + r")\b")
    return parts


RX = {k: re.compile("|".join([v] + _language_rx(k)), re.I) for k, v in RX.items()}
# Malayalam also asks by ending a word in -ആണോ or -അല്ലേ (സുഖമാണോ, ശരിയല്ലേ).
_ML_QUESTION_ENDING = "[ഀ-ൿ](?:ാണോ|ല്ലേ)(?![ഀ-ൿ])"
_QUESTION_WORD = re.compile("|".join(_language_rx("question") + [_ML_QUESTION_ENDING]), re.I)
_WORD = re.compile(r"[A-Za-z][A-Za-z']+")

# "I will give / send / share / post" is a promise of anything. It counts as homework only
# with a homework word in the same line or one next to it.
_PROMISE = re.compile(r"\bi('ll| will) (send|share|post|give)\b", re.I)
_HOMEWORK_WORD = re.compile("|".join([r"\b(home ?work|practi[cs]e|worksheets?|assignments?|puzzles? to solve)\b"]
                                     + _language_rx("homework")), re.I)
PROMISE_NEAR_S = 20            # a neighbouring line counts when it is this close in time

# A statement with a tag on the end ("..., okay?", "right?") checks that the children are
# following. It is counted as a check-in, not as a question put to a child.
_TAG = re.compile(r"(?:^|[\s,;:\-])(okay|ok|right|alright|all right|understood|understand|clear|got it|isn't it|is it"
                  r"|yes|yeah|no|correct|fine|sure|see|na|haan?)\W*$", re.I)
_SENTENCE_END = re.compile(r"[.!?…]+")
PARENT_TALK = re.compile(r"\b(parents?|mother|father|mom|mum|mummy|dad|daddy|amma|achan|timings?|schedule|reschedul\w*"
                         r"|slot|batch|fees?|payment|holiday|leave|next week)\b", re.I)


def count_words(text: str) -> int:
    """English words as before, plus each run of Malayalam or Devanagari letters as one word."""
    return len(_WORD.findall(text)) + len(_NATIVE_WORD.findall(text))


# Capitalised words that are ordinary class vocabulary, not a child's name.
KEEP = set("""
i i'm i'll i've i'd ok okay yes no yeah hello hi hey bye thank thanks please sorry good very nice great
excellent super superb correct right wrong well done now so and but then next today tomorrow yesterday
monday tuesday wednesday thursday friday saturday sunday english hindi malayalam tamil kannada telugu
chess king queen rook bishop knight pawn pawns check checkmate mate stalemate castle castling board
white black square squares file rank diagonal capture move moves piece pieces opening endgame puzzle
puzzles homework class teacher sir ma'am mam madam miss everyone all children kids guys dear
what where when why who which how can could do does did is are was were will would shall should
the a an this that these those it he she we you they my your our his her their me us him them
let let's see look tell say wait come go one two three four five six seven eight nine ten
if in on at to from for of with as by or not also here there up down out because just only
google zoom whatsapp youtube india indian god
""".split())


def name_tokens(display_name: str) -> list[str]:
    """Alphabetic tokens of a display name that are long enough to be a name."""
    return [t.lower() for t in _WORD.findall(display_name) if len(t) >= 3 and t.lower() not in KEEP]


_WH = re.compile(r"^(what|where|when|why|who|which|how|can|could|do|does|did|is|are|will|shall|should|have|has)\b", re.I)


def _hits(segs: list[dict], key: str, t0: float = 0.0, t1: float = 1e9) -> list[dict]:
    return [s for s in segs if t0 <= s["start"] < t1 and RX[key].search(normalise(s["text"]))]


def question_kind(text: str) -> str:
    """"question", "check_in" or "". A question has a question mark, or a Malayalam or Hindi
    question word (speech-to-text often drops the mark). A line whose only question marks close
    a tag ("..., okay?", "right?") is a check-in."""
    text = normalise(text)
    if _QUESTION_WORD.search(text):
        return "question"
    if "?" not in text:
        return ""
    start = 0
    for m in _SENTENCE_END.finditer(text):
        sentence, start = text[start:m.start()].strip(), m.end()
        if "?" in m.group(0) and (_WH.match(sentence) or not _TAG.search(sentence)):
            return "question"
    return "check_in"


def _is_question(text: str) -> bool:
    return question_kind(text) == "question"


def homework_hits(segs: list[dict], t0: float = 0.0, bare: list | None = None) -> list[tuple[dict, str]]:
    """(line, matched wording) for each homework mention from t0 on. A bare "I will give" does
    not count; with a homework word in the same line or one next to it, it does. The bare ones
    are added to `bare` when a list is passed."""
    out = []
    for i, s in enumerate(segs):
        if s["start"] < t0:
            continue
        text = normalise(s["text"])
        m = RX["homework"].search(text)
        if m:
            out.append((s, m.group(0).lower()))
            continue
        promise = _PROMISE.search(text)
        if not promise:
            continue
        near = [n for n in segs[max(0, i - 1): i + 2]
                if n["start"] - s["end"] < PROMISE_NEAR_S and s["start"] - n["end"] < PROMISE_NEAR_S]
        word = next((w for w in (_HOMEWORK_WORD.search(normalise(n["text"])) for n in near) if w), None)
        if word:
            out.append((s, f"{promise.group(0).lower()} ... {word.group(0).lower()}"))
        elif bare is not None:
            bare.append((s, promise.group(0).lower()))
    return out


def _capitalised_names(segs: list[dict], min_count: int = 3) -> dict[str, int]:
    """Fallback when no speaker list exists: repeated capitalised mid-sentence words."""
    counts: dict[str, int] = {}
    for s in segs:
        text = s["text"]
        for m in _WORD.finditer(text):
            w = m.group(0)
            if not w[0].isupper() or w.lower() in KEEP or len(w) < 3:
                continue
            prev = text[:m.start()].rstrip()
            if prev and prev[-1] not in ".?!…":
                counts[w.lower()] = counts.get(w.lower(), 0) + 1
    return {k: v for k, v in counts.items() if v >= min_count}


def tutor_of(segs: list[dict]) -> str:
    """The speaker with the most talk time is taken to be the tutor."""
    total: dict[str, float] = {}
    for s in segs:
        if s.get("speaker"):
            total[s["speaker"]] = total.get(s["speaker"], 0.0) + s["end"] - s["start"]
    return max(total, key=total.get) if total else ""


def transcript_features(segs: list[dict], duration: float) -> dict:
    segs = [s for s in segs if s["text"].strip()]
    if not segs:
        return {"segments": 0}
    has_speakers = any(s.get("speaker") for s in segs)
    tutor = tutor_of(segs) if has_speakers else ""
    tsegs = [s for s in segs if s.get("speaker") == tutor] if has_speakers else segs
    csegs = [s for s in segs if s.get("speaker") not in ("", tutor)] if has_speakers else []
    first, last = segs[0]["start"], segs[-1]["end"]
    minutes = max(1e-6, (last - first) / 60)

    teach = next((s for s in tsegs if RX["teach_start"].search(normalise(s["text"]))), None)
    teach_t = teach["start"] if teach else first
    open_end = min(teach_t, first + 600)
    last5 = last - 300
    rapport_open = _hits(tsegs, "rapport", first, max(open_end, first + 1))
    questions = [s for s in tsegs if _is_question(s["text"])]
    praise = _hits(tsegs, "praise")
    wrap_last5 = _hits(tsegs, "wrapup", last5)
    hw_any = [s for s, _ in homework_hits(tsegs)]
    hw_last5 = [s for s in hw_any if s["start"] >= last5]
    check_ins = [s for s in tsegs if question_kind(s["text"]) == "check_in"]
    words = lambda ss: sum(count_words(s["text"]) for s in ss)  # noqa: E731

    out = {
        "segments": len(segs),
        "has_speakers": has_speakers,
        "first_speech": hms(first),
        "last_speech": hms(last),
        "start_delay_s": round(first),
        "teach_start": hms(teach_t),
        "opening_s": round(teach_t - first),
        "greetings_first5": len(_hits(tsegs, "greeting", first, first + 300)),
        "rapport_in_opening": len(rapport_open),
        "rapport_first5": len(_hits(tsegs, "rapport", first, first + 300)),
        "rapport_total": len(_hits(tsegs, "rapport")),
        "rapport_times": [hms(s["start"]) for s in _hits(tsegs, "rapport")[:8]],
        "questions": len(questions),
        "questions_per_min": round(len(questions) / minutes, 2),
        "check_ins": len(check_ins),
        "praise": len(praise),
        "praise_per_10min": round(len(praise) / minutes * 10, 1),
        "encourage_per_10min": round(len(_hits(tsegs, "encourage_try")) / minutes * 10, 1),
        "homework_last5": len(hw_last5),
        "homework_any": len(hw_any),
        "homework_times": [hms(s["start"]) for s in hw_any[-5:]],
        "wrapup_last5": len(wrap_last5),
        "wrapup_times": [hms(s["start"]) for s in wrap_last5[-5:]],
        "new_joiner_mentions": len(_hits(tsegs, "new_joiner")),
        "new_joiner_times": [hms(s["start"]) for s in _hits(tsegs, "new_joiner")[:5]],
        "words": words(segs),
        "words_per_min": round(words(segs) / minutes, 1),
    }
    cap = _capitalised_names(tsegs)
    out["names_capitalised"] = len(cap)
    out["name_calls_capitalised"] = sum(cap.values())

    if has_speakers:
        total = sum(s["end"] - s["start"] for s in segs)
        t_dur = sum(s["end"] - s["start"] for s in tsegs)
        c_dur = total - t_dur
        child_tokens: dict[str, str] = {}
        turns: dict[str, int] = {}
        for s in csegs:
            turns[s["speaker"]] = turns.get(s["speaker"], 0) + 1
            for tok in name_tokens(s["speaker"]):
                child_tokens.setdefault(tok, s["speaker"])
        addressed: dict[str, int] = {}
        named_q = 0
        for i, s in enumerate(tsegs):
            toks = {w.lower() for w in _WORD.findall(s["text"])}
            hit = {child_tokens[t] for t in toks & child_tokens.keys()}
            for sp in hit:
                addressed[sp] = addressed.get(sp, 0) + 1
            if hit:
                nxt = tsegs[i + 1] if i + 1 < len(tsegs) else None
                if _is_question(s["text"]) or (nxt and nxt["start"] - s["end"] < 5 and _is_question(nxt["text"])):
                    named_q += 1
        active = {k: v for k, v in turns.items() if v >= 3}
        counts = sorted(turns.values(), reverse=True)
        mid = (first + last) / 2
        c1 = [s for s in csegs if s["start"] < mid]
        c2 = [s for s in csegs if s["start"] >= mid]
        out.update({
            "speakers": len(turns) + 1,
            "tutor_talk_share": round(t_dur / total, 3),
            "child_talk_share": round(c_dur / total, 3),
            "tutor_talk_share_of_class": round(t_dur / duration, 3),
            "tutor_words_per_min": round(words(tsegs) / max(1e-6, t_dur / 60), 1),
            "child_speakers": len(turns),
            "child_speakers_active": len(active),
            "child_turns": len(csegs),
            "child_turns_per_min": round(len(csegs) / minutes, 2),
            "top_child_turn_share": round(counts[0] / len(csegs), 3) if csegs else None,
            "top2_child_turn_share": round(sum(counts[:2]) / len(csegs), 3) if csegs else None,
            "min_active_child_turns": min(active.values()) if active else 0,
            "child_words_per_turn": round(words(csegs) / len(csegs), 2) if csegs else None,
            "child_words_per_turn_h1": round(words(c1) / len(c1), 2) if c1 else None,
            "child_words_per_turn_h2": round(words(c2) / len(c2), 2) if c2 else None,
            "child_turns_h1": len(c1),
            "child_turns_h2": len(c2),
            "children_named_by_tutor": len(addressed),
            "name_calls": sum(addressed.values()),
            "named_questions": named_q,
            "children_never_named": len([k for k in active if k not in addressed]),
        })
    return out


# ---------------------------------------------------------------- entry point

def tutor_spans_from(segs: list[dict]) -> list[tuple[float, float]]:
    tutor = tutor_of(segs)
    return [(s["start"], s["end"]) for s in segs if tutor and s.get("speaker") == tutor]


def _evidence(segs: list[dict]) -> dict:
    """Timestamps and the matched generic phrase (never free transcript text) per signal."""
    out: dict[str, list[dict]] = {}
    for key, rx in RX.items():
        hits = []
        for s in segs:
            m = rx.search(normalise(s["text"]))
            if m:
                hits.append({"t": hms(s["start"]), "s": round(s["start"]), "phrase": m.group(0).lower()})
        out[key] = hits
    bare: list = []
    out["homework"] = [{"t": hms(s["start"]), "s": round(s["start"]), "phrase": phrase}
                       for s, phrase in homework_hits(segs, bare=bare)]
    out["promise"] = [{"t": hms(s["start"]), "s": round(s["start"]), "phrase": phrase} for s, phrase in bare]
    kinds = [(s, question_kind(s["text"])) for s in segs]
    out["question"] = [{"t": hms(s["start"]), "s": round(s["start"])} for s, k in kinds if k == "question"]
    out["check_in"] = [{"t": hms(s["start"]), "s": round(s["start"])} for s, k in kinds if k == "check_in"]
    out["parent_talk"] = [{"t": hms(s["start"]), "s": round(s["start"])} for s in segs if PARENT_TALK.search(s["text"])]
    out["last_speech_s"] = round(segs[-1]["end"]) if segs else 0
    return out


def _label_segments(segs: list[dict], windows: list) -> list[dict]:
    """Tag each transcript segment TUTOR or CHILD by which kind of window fills more of it."""
    if not windows:
        return [{**s, "who": "TUTOR"} for s in segs]
    w = np.array([(a, b, c) for a, b, c in windows], dtype=np.float32)
    out = []
    for s in segs:
        ov = np.clip(np.minimum(w[:, 1], s["end"]) - np.maximum(w[:, 0], s["start"]), 0, None)
        child = float((ov * w[:, 2]).sum())
        out.append({**s, "who": "CHILD" if child > ov.sum() - child else "TUTOR"})
    return out


def _child_trend(labelled: list[dict]) -> dict:
    """Do the children say as much in the second half as in the first?"""
    kids = [s for s in labelled if s["who"] == "CHILD"]
    if len(kids) < 6:
        return {}
    mid = (labelled[0]["start"] + labelled[-1]["end"]) / 2
    h1 = [s for s in kids if s["start"] < mid]
    h2 = [s for s in kids if s["start"] >= mid]
    return {"child_segments_h1": len(h1), "child_segments_h2": len(h2),
            "child_seconds_h1": round(sum(s["end"] - s["start"] for s in h1)),
            "child_seconds_h2": round(sum(s["end"] - s["start"] for s in h2))}


def _child_evidence(spans: list) -> dict:
    """Moments to point at: the first and longest child turn, and the longest stretch with no child."""
    spans = sorted((float(x[0]), float(x[1])) for x in spans)
    if not spans:
        return {}
    longest = max(spans, key=lambda x: x[1] - x[0])
    out = {"first_t": hms(spans[0][0]), "longest_turn_t": hms(longest[0]), "longest_turn_s": round(longest[1] - longest[0])}
    quiet = max(((b[0] - a[1], a[1], b[0]) for a, b in zip(spans, spans[1:])), default=None)
    if quiet:
        out.update(quiet_s=round(quiet[0]), quiet_from=hms(quiet[1]), quiet_to=hms(quiet[2]))
    return out


def compute_features(video_path: str, work_dir: str, progress=None, vtt_path: str | None = None) -> dict:
    """Recording -> measurements. progress(step, state, detail) with steps audio/transcript/video.

    With vtt_path (an optional platform transcript) only the children's panel changes: it uses
    the transcript's speaker labels, replaced by Tutor / Child n. The word checks always use our
    own speech-to-text, and the audio and video measurements are the same either way.
    """
    from src.speakers import separate

    say = progress or (lambda *a, **k: None)
    video = Path(video_path)
    cdir = cache_dir(video, work_dir)

    say("audio", "running", "")
    wav = extract_audio(video, cdir)
    track = audio_track(cdir)
    duration = float(track["duration"])
    say("audio", "done", f"{hms(duration)} of audio")

    say("transcript", "running", "")
    # The detail of a "running" update is the share of the audio transcribed so far, as "42%".
    stt = transcribe(video, work_dir=work_dir,
                     on_progress=lambda f: say("transcript", "running", f"{f:.0%}"))
    segs = [s for s in stt["segments"] if s["text"].strip()]
    say("transcript", "done", f"{len(segs)} segments, language {stt['language']}")

    say("video", "running", "")
    extract_frames(video, out_dir=cdir)
    vis = visual_features(cdir)
    say("video", "done", f"{len(vis['rows'])} frames checked")

    sp_path = cdir / "speakers.json"
    if sp_path.exists():
        sp = json.loads(sp_path.read_text())
    else:
        sp = separate(read_wav(wav), track)
        sp_path.write_text(json.dumps(sp))
    # Tutor spans for the audio and video measurements always come from the sound, so those
    # measurements do not depend on whether a platform transcript was added.
    tutor_spans = [tuple(x) for x in sp["tutor_spans"]] if sp["reliability"] == "estimate" else None
    visual = summarise_visual(vis, tutor_spans)
    if vtt_path:  # the children's panel alone uses the platform transcript's speaker labels
        from src.vtt import parse_vtt, relabel, speaker_summary
        sp = speaker_summary(relabel(parse_vtt(Path(vtt_path))))
    labelled = _label_segments(segs, sp["windows"])
    children = {k: sp[k] for k in ("talk_share", "distinct_speakers", "turn_distribution", "child_turns",
                                    "reliability", "separation", "pitch_gap_semitones")}
    children.update(_child_trend(labelled))
    children["evidence"] = _child_evidence(sp.get("child_spans") or [])
    turns = sorted((d["turns"] for d in sp["turn_distribution"]), reverse=True)
    children["top_two_turn_share"] = round(sum(turns[:2]) / sum(turns), 2) if sum(turns) else None

    # Wording signals are counted over all speech: speaker labels are too rough to
    # filter by, and greetings, praise and homework phrases are the tutor's anyway.
    transcript = transcript_features([{**s, "speaker": ""} for s in segs], duration)
    transcript["evidence"] = _evidence(segs)
    return {
        "meta": {"duration_s": round(duration), "language": stt["language"],
                 "language_share": stt["language_share"],
                 "language_votes": stt.get("language_votes") or {}, "stt_model": stt["model"], "segments": len(segs),
                 "transcript_source": "speech-to-text",
                 "speaker_source": "platform transcript" if vtt_path else "audio"},
        "visual": visual,
        "audio": summarise_audio(track, tutor_spans),
        "transcript": transcript,
        "children": children,
    }


if __name__ == "__main__":
    from src.common import WORK_DIR
    print(json.dumps(compute_features(sys.argv[1], str(WORK_DIR)), indent=1))
