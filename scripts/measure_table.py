"""Print the cached visual and audio measurements for every sample, one row each.

Run from the repo root:  python -m scripts.measure_table
"""
from __future__ import annotations

import json

from src.common import cache_dir, find_recordings
from src.features import audio_track, summarise_audio, summarise_visual, visual_features

VIS = ["frames", "face_share", "tutor_frame_share", "tutor_face_share", "tutor_face_frames", "tutor_face_luma_median",
       "tutor_face_dim_share", "tutor_gap_longest_s", "tutor_gap_from", "tutor_gaps_over_5min", "first_tutor_frame",
       "blank_tile_share", "tutor_voice_frames", "tutor_seen_while_speaking"]
AUD = ["speech_share", "long_silences", "long_silence_s", "longest_silence_s", "speech_level_db", "noise_floor_db",
       "snr_db", "clip_share", "all_pitch_median_hz", "all_pitch_sd_semitones", "all_pitch_range_semitones",
       "all_energy_sd_db"]


def _tutor_spans(cdir) -> list | None:
    """Tutor speech spans, if speaker separation has been cached for this recording."""
    p = cdir / "speakers.json"
    return json.loads(p.read_text()).get("tutor_spans") if p.exists() else None


def main() -> None:
    rows = []
    for r in find_recordings():
        c = cache_dir(r.path)
        rows.append((r, summarise_visual(visual_features(c), _tutor_spans(c)), summarise_audio(audio_track(c))))
    print("id folder | " + " ".join(VIS))
    for r, v, _ in rows:
        print(r.rid, r.folder, "|", " ".join(str(v.get(k)) for k in VIS))
    print("\nid folder | " + " ".join(AUD))
    for r, _, a in rows:
        print(r.rid, r.folder, "|", " ".join(str(a.get(k)) for k in AUD))


if __name__ == "__main__":
    main()
