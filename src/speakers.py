"""Rough tutor-versus-children speaker separation from audio alone.

No diarisation model: speech (from voice-activity detection) is cut into short
windows, each described by pitch and spectral shape, and the windows are split
into "the tutor" and "everyone else". The tutor's voice is seeded from the longest
unbroken stretches of speech. Non-tutor windows are then grouped again to estimate
how many different children spoke.

Measured against the speaker labels in the platform transcripts (reference only):
window accuracy is 80-95% when the tutor's voice is clearly lower than the
children's, and near chance when it is not. `reliability` reports which case
applies so the rubric can down-weight the children's panel.

Everything here is an estimate. `reliability` says how far to trust it.
"""
from __future__ import annotations

import numpy as np

SR = 16000
WIN = 0.8  # seconds per window
N_FFT = 512
N_MELS = 24
RELIABLE_GAP = 7.0  # semitones the children's group must sit above the tutor's


def _mel_bank() -> np.ndarray:
    def mel(f: float) -> float:
        return 2595 * np.log10(1 + f / 700)
    pts = 700 * (10 ** (np.linspace(mel(100), mel(6000), N_MELS + 2) / 2595) - 1)
    bins = np.floor((N_FFT + 1) * pts / SR).astype(int)
    bank = np.zeros((N_MELS, N_FFT // 2 + 1), dtype=np.float32)
    for m in range(1, N_MELS + 1):
        a, b, c = bins[m - 1], bins[m], bins[m + 1]
        if b > a:
            bank[m - 1, a:b] = (np.arange(a, b) - a) / (b - a)
        if c > b:
            bank[m - 1, b:c] = (c - np.arange(b, c)) / (c - b)
    return bank


_BANK = _mel_bank()


def _spectral_shape(chunk: np.ndarray) -> np.ndarray:
    """Mean log-mel spectrum with its own mean removed, so loudness drops out."""
    hop = N_FFT // 2
    n = max(1, (len(chunk) - N_FFT) // hop)
    frames = np.stack([chunk[i * hop: i * hop + N_FFT] for i in range(n)])
    spec = np.abs(np.fft.rfft(frames * np.hanning(N_FFT), axis=1)) ** 2
    logmel = np.log(spec @ _BANK.T + 1e-8).mean(axis=0)
    return logmel - logmel.mean()


def window_features(audio: np.ndarray, track: dict) -> tuple[np.ndarray, np.ndarray]:
    """Returns (windows [n, 2] start/end seconds, features [n, N_MELS + 1])."""
    t, f0 = track["t"], track["f0"]
    wins, feats = [], []
    for s, e in track["speech"]:
        k = max(1, int(round((e - s) / WIN)))
        edges = np.linspace(s, e, k + 1)
        for a, b in zip(edges[:-1], edges[1:]):
            chunk = audio[int(a * SR): int(b * SR)]
            if b - a < 0.3 or len(chunk) < N_FFT:
                continue
            v = f0[(t >= a) & (t < b)]
            v = v[v > 0]
            pitch = np.log2(np.median(v)) if len(v) else np.nan
            wins.append((a, b))
            feats.append(np.append(_spectral_shape(chunk), pitch))
    w = np.array(wins, dtype=np.float32).reshape(-1, 2)
    x = np.array(feats, dtype=np.float32).reshape(-1, N_MELS + 1)
    if len(x):
        col = x[:, -1]
        col[np.isnan(col)] = np.nanmedian(col) if np.isfinite(col).any() else 7.5
    return w, x


def _split_point(d: np.ndarray) -> float:
    """Threshold that best splits 1-D scores into two tight groups (Otsu)."""
    best, best_v = float(np.median(d)), np.inf
    for th in np.percentile(d, np.arange(10, 91, 2)):
        lo, hi = d[d <= th], d[d > th]
        v = len(lo) * lo.var() + len(hi) * hi.var()
        if v < best_v:
            best, best_v = float(th), v
    return best


def _tutor_vs_rest(z: np.ndarray, wins: np.ndarray, speech: np.ndarray) -> np.ndarray:
    """True where a window is NOT the tutor.

    Seed the tutor's voice from the longest unbroken stretches of speech, score
    every window by distance from that voice, then sharpen the split three times
    with a linear discriminant trained on its own labels.
    """
    length = speech[:, 1] - speech[:, 0]
    long = speech[length >= 6.0]
    if len(long) < 5:
        long = speech[np.argsort(-length)[: max(5, len(speech) // 10)]]
    seed = np.zeros(len(wins), dtype=bool)
    for a, b in long:
        seed |= (wins[:, 0] >= a - 1e-3) & (wins[:, 1] <= b + 1e-3)
    if seed.sum() < 10:
        return np.zeros(len(wins), dtype=bool)
    mu = z[seed].mean(axis=0)
    icov = np.linalg.inv(np.cov(z[seed].T) + 0.1 * np.eye(z.shape[1]))
    d = np.sqrt(np.einsum("ij,jk,ik->i", z - mu, icov, z - mu))
    other = d > _split_point(d)
    for _ in range(3):
        if other.sum() < 10 or (~other).sum() < 10:
            break
        w = np.linalg.pinv(np.cov(z.T) + 1e-2 * np.eye(z.shape[1])) @ (z[other].mean(axis=0) - z[~other].mean(axis=0))
        score = z @ w
        other = score > _split_point(score)
    return ~other if other[seed].mean() > 0.5 else other


def _standardise(x: np.ndarray, pitch_weight: float) -> np.ndarray:
    z = (x - x.mean(axis=0)) / (x.std(axis=0) + 1e-6)
    z[:, -1] *= pitch_weight
    return z


def _smooth(labels: np.ndarray, wins: np.ndarray) -> np.ndarray:
    """Flip single windows that disagree with both neighbours in the same breath."""
    out = labels.copy()
    for i in range(1, len(labels) - 1):
        close = wins[i, 0] - wins[i - 1, 1] < 0.3 and wins[i + 1, 0] - wins[i, 1] < 0.3
        if close and labels[i - 1] == labels[i + 1] != labels[i]:
            out[i] = labels[i - 1]
    return out


def _turns(wins: np.ndarray, mask: np.ndarray, gap: float = 1.0) -> list[list[int]]:
    """Group consecutive selected windows into turns."""
    turns: list[list[int]] = []
    prev = None
    for i in np.flatnonzero(mask):
        if prev is not None and i == prev + 1 and wins[i, 0] - wins[prev, 1] < gap:
            turns[-1].append(int(i))
        else:
            turns.append([int(i)])
        prev = i
    return turns


def _cluster_children(vecs: np.ndarray, threshold: float, max_k: int = 8) -> np.ndarray:
    """Greedy centroid merge of turn vectors until clusters are `threshold` apart."""
    n = len(vecs)
    if n == 0:
        return np.zeros(0, dtype=int)
    if n > 400:  # keep the pairwise step cheap on very chatty classes
        step = n / 400
        keep = np.unique((np.arange(400) * step).astype(int))
        sub = _cluster_children(vecs[keep], threshold, max_k)
        cents = np.array([vecs[keep][sub == g].mean(axis=0) for g in range(sub.max() + 1)])
        return ((vecs[:, None] - cents[None]) ** 2).sum(axis=2).argmin(axis=1)
    groups = [[i] for i in range(n)]
    cent = [vecs[i].copy() for i in range(n)]
    while len(groups) > 1:
        c = np.array(cent)
        d = np.sqrt(((c[:, None] - c[None]) ** 2).sum(axis=2))
        np.fill_diagonal(d, np.inf)
        i, j = np.unravel_index(d.argmin(), d.shape)
        if d[i, j] > threshold and len(groups) <= max_k:
            break
        groups[i] += groups[j]
        cent[i] = vecs[groups[i]].mean(axis=0)
        del groups[j], cent[j]
    labels = np.zeros(n, dtype=int)
    for g, members in enumerate(sorted(groups, key=len, reverse=True)):
        labels[members] = g
    return labels


def separate(audio: np.ndarray, track: dict, pitch_weight: float = 1.0, child_threshold: float = 5.0) -> dict:
    """Label speech windows as tutor or CHILD_k and summarise who talked."""
    wins, x = window_features(audio, track)
    empty = {"windows": [], "tutor_spans": [], "child_spans": [], "talk_share": 0.0, "distinct_speakers": 0,
             "turn_distribution": [], "child_turns": 0, "reliability": "low", "separation": 0.0,
             "pitch_gap_semitones": 0.0}
    if len(x) < 20:
        return empty
    z = _standardise(x, pitch_weight)
    is_child = _smooth(_tutor_vs_rest(z, wins, track["speech"]).astype(int), wins).astype(bool)
    dur = wins[:, 1] - wins[:, 0]
    if not is_child.any():
        return {**empty, "tutor_spans": [(float(a), float(b)) for a, b in wins]}

    # How far apart are the two groups? Distance between centres over spread within.
    ct, cc = z[~is_child].mean(axis=0), z[is_child].mean(axis=0)
    within = (np.sqrt(((z[~is_child] - ct) ** 2).sum(axis=1)).mean()
              + np.sqrt(((z[is_child] - cc) ** 2).sum(axis=1)).mean()) / 2
    separation = float(np.sqrt(((ct - cc) ** 2).sum()) / (within + 1e-6))
    gap = float(12 * (x[is_child, -1].mean() - x[~is_child, -1].mean()))

    turns = _turns(wins, is_child)
    groups = _cluster_children(np.array([z[t].mean(axis=0) for t in turns]), child_threshold)
    dist: list[dict] = []
    spans: list[tuple[float, float, int]] = []
    for g in range(int(groups.max()) + 1):
        mine = [turns[i] for i in np.flatnonzero(groups == g)]
        dist.append({"turns": len(mine), "seconds": round(float(sum(dur[t].sum() for t in mine)))})
        spans += [(float(wins[t[0], 0]), float(wins[t[-1], 1]), g) for t in mine]
    # A voice heard only once or twice is as likely noise as a separate child.
    keep = [g for g, d in enumerate(dist) if d["turns"] >= 3] or [0]
    rename = {g: f"CHILD_{n + 1}" for n, g in enumerate(keep)}
    total, child_s = float(dur.sum()), float(dur[is_child].sum())
    return {
        "windows": [(float(a), float(b), bool(c)) for (a, b), c in zip(wins, is_child)],
        "tutor_spans": [(float(wins[t[0], 0]), float(wins[t[-1], 1])) for t in _turns(wins, ~is_child)],
        "child_spans": [(a, b, rename.get(g, "CHILD_?")) for a, b, g in sorted(spans)],
        "talk_share": round(child_s / total, 3),
        "distinct_speakers": len(keep),
        "turn_distribution": [{"speaker": rename[g], **dist[g]} for g in keep],
        "child_turns": len(turns),
        # Trust the split only when the "children" group really is higher-pitched.
        "reliability": "estimate" if gap >= RELIABLE_GAP else "low",
        "separation": round(separation, 2),
        "pitch_gap_semitones": round(gap, 1),
    }
