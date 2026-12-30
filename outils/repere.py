"""Cherche un clip repère (ex. annonce de vidéodescription) dans les
enregistrements validés d'une chaîne, par l'image (luminance image par image)
et par le son (empreinte audio, si présente), et compare sa position aux
limites validées.
Usage : python repere.py <clip.npz> <INDICATIF> [seuil_r=0.9]"""
import glob, os, sys
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
import detect, matin
import numpy as np

clip = dict(np.load(sys.argv[1]))
tag = sys.argv[2]
TH = float(sys.argv[3]) if len(sys.argv) > 3 else 0.9


def zn(x):
    x = x.astype(np.float32)
    return (x - x.mean()) / (x.std() + 1e-6)


def slide(sig, q):
    """corrélation normalisée de q glissé sur sig (1-D)."""
    n = len(q)
    if len(sig) < n:
        return np.zeros(0)
    w = np.lib.stride_tricks.sliding_window_view(sig.astype(np.float32), n)
    mu = w.mean(axis=1)
    sd = w.std(axis=1) + 1e-6
    return ((w @ q) / n - mu * q.mean()) / sd


def fpnorm(fp):
    f = fp.astype(np.float32)
    return f - f.mean(axis=1, keepdims=True)


def peaks(r, k, sep):
    out = []
    r = r.copy()
    for _ in range(k):
        i = int(np.argmax(r))
        if r[i] < TH:
            break
        out.append((i, float(r[i])))
        r[max(0, i - sep):i + sep] = -1
    return out


qv = zn(clip["mean"])
qa = fpnorm(clip["audio_fp"]) if "audio_fp" in clip else None
for v in sorted(glob.glob(os.path.join(matin.VER, "*.VPrj"))):
    name = os.path.splitext(os.path.basename(v))[0]
    meta = matin.load_json(os.path.join(matin.MES, name + ".json"), {})
    if meta.get("channel") != tag:
        continue
    d = matin.load_npz(name, meta)
    fps = detect.fps_of(d)
    if not detect.meme_cadence(clip, fps):
        print(f"\n== {name[:60]}  autre cadence ({detect.cadence(fps):.2f}) : le repère n'y sert pas")
        continue
    total = len(d["mean"]) / fps
    ref = detect.read_vprj(v)
    print(f"\n== {name[:60]}  (durée {total:.0f} s)")
    print("   limites validées : " + ", ".join(
        f"{s:.2f}→{e:.2f}" for s, e in ref))
    # Image : luminance seule (banale : beaucoup de faux candidats à 0,98+ ;
    # sert seulement à caler à l'image près autour d'une détection par le son).
    rv = slide(d["mean"], qv)
    for i, r in peaks(rv, 6, int(5 * fps)):
        t0, t1 = i / fps, (i + len(qv)) / fps
        print(f"   image : clip {t0:8.2f} → {t1:8.2f} s  r={r:.3f}")
    if qa is not None and "audio_fp" in d:
        hop = float(d["audio_fp_hop_s"]); win = float(d["audio_fp_win_s"])
        F = fpnorm(d["audio_fp"])
        q = qa.ravel(); q = (q - q.mean()) / (q.std() + 1e-6)
        L = len(qa)
        W = np.lib.stride_tricks.sliding_window_view(F, (L, F.shape[1]))[:, 0]
        W = W.reshape(W.shape[0], -1)
        r = ((W @ q) / len(q) - W.mean(1) * q.mean()) / (W.std(1) + 1e-6)
        for i, rr in peaks(r, 6, int(5 / hop)):
            # temps vidéo du début du clip dans l'enregistrement
            t = i * hop - float(d["audio_offset"]) + float(clip["audio_offset"])
            print(f"   son   : clip {t:8.2f} s  r={rr:.3f}")
