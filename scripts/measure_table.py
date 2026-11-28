"""Print the cached visual and audio measurements for every sample, one row each.

Run from the repo root:  python -m scripts.measure_table
"""
from __future__ import annotations

from src.common import cache_dir, find_recordings
from src.features import audio_track, summarise_audio, summarise_visual, visual_features

VIS = ["frames", "face_share", "screen_share_share", "full_view_share", "face_luma_median", "face_dim_share",
       "bg_template_share", "bg_dist_median", "dark_tile_share", "no_face_longest_s"]
AUD = ["speech_share", "long_silences", "long_silence_s", "longest_silence_s", "speech_level_db", "noise_floor_db",
       "snr_db", "clip_share", "all_pitch_median_hz", "all_pitch_sd_semitones", "all_pitch_range_semitones",
       "all_energy_sd_db"]


def main() -> None:
    rows = []
    for r in find_recordings():
        c = cache_dir(r.path)
        rows.append((r, summarise_visual(visual_features(c)), summarise_audio(audio_track(c))))
    print("id folder | " + " ".join(VIS) + " | dark stretches | no-face stretches")
    for r, v, _ in rows:
        dark = [(s["from"], s["seconds"]) for s in v["dark_tile_stretches"]][:4]
        print(r.rid, r.folder, "|", " ".join(str(v.get(k)) for k in VIS), "|", dark, "|", len(v["no_face_stretches"]))
    print("\nid folder | " + " ".join(AUD))
    for r, _, a in rows:
        print(r.rid, r.folder, "|", " ".join(str(a.get(k)) for k in AUD))


if __name__ == "__main__":
    main()
