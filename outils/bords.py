"""Bords des enregistrements : vérité vs détecteur, sur toutes les révisions."""
import glob, io, json, os, sys, contextlib
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
import detect, matin
import numpy as np

pre, post = matin.paddings()
print(f"marges : avant {pre:.0f} s, après {post:.0f} s")
for v in sorted(glob.glob(os.path.join(matin.VER, "*.VPrj"))):
    name = os.path.splitext(os.path.basename(v))[0]
    meta = matin.load_json(os.path.join(matin.MES, name + ".json"), {})
    if not os.path.exists(os.path.join(matin.MES, name + ".npz")):
        continue
    d = matin.load_npz(name, meta)
    tag = meta.get("channel", "")
    prof = None
    for p in detect.profile_names(tag, meta.get("video", "")):
        prof = matin.load_profile(p)
        if prof:
            break
    ref = detect.read_vprj(v)
    br, raw, cuts, total = matin.quiet(detect.run_detection, d, None, prof,
                                       None, None, pre, post)
    rs = ref[0][1] if ref and ref[0][0] < 1 else 0.0
    re_ = ref[-1][0] if ref and ref[-1][1] > total - 1 else total
    ds = br[0][1] if br and br[0][0] < 1 else 0.0
    de = br[-1][0] if br and br[-1][1] > total - 1 else total
    print(f"\n{name[:55]} [{tag}] total {total:.1f}")
    print(f"  début : vérité {rs:8.2f} (prévu {pre:.0f}, écart {rs - pre:+7.1f})"
          f" | détecteur {ds:8.2f} ({ds - rs:+.1f})")
    print(f"  fin   : vérité {re_:8.2f} (prévu {total - post:.0f}, écart "
          f"{re_ - (total - post):+7.1f}) | détecteur {de:8.2f} ({de - re_:+.1f})")
    print("  bruts (sans logo) près des bords :",
          [(round(a, 1), round(b, 1)) for a, b in raw if a < pre + 300 or b > total - post - 400])
