"""XDS des sous-titres CEA-608 (champ 2), lu directement dans un .ts.

TVA (CFTM) y inscrit, dans les paquets « nom du programme » (classe 01,
type 03), le nom de chaque élément joué par son automate de diffusion :
segments du film (« CRISE P1 30NOV26 »), annonceurs, promos (AP...),
habillage (TR...). Un nouveau nom apparaît de -1 à +5,5 s après le vrai
changement d'image : c'est une CARTE des pauses, pas une limite exacte.

Lecture : SEI H.264 « GA94 » (cc_data) des paquets TS de la vidéo, sans
décodage (environ 15 s pour un film de 2 h).
Usage autonome : python xds.py <video.ts>
"""
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "lib"))
import numpy as np  # noqa: E402

CHUNK = 188 * 100000


def _video_pid(a):
    """PID dont un PES commence par 00 00 01 E0 (vidéo)."""
    pusi = (a[:, 1] & 0x40) != 0
    afc = (a[:, 3] >> 4) & 3
    for row, f in zip(a[pusi], afc[pusi]):
        st = 5 + int(row[4]) if f & 2 else 4
        if st + 4 <= 188 and bytes(row[st:st + 4]) == b"\x00\x00\x01\xe0":
            return ((int(row[1]) & 0x1F) << 8) | int(row[2])
    return None


def read_cc(src):
    """Renvoie (t, f2) : temps (s, depuis le 1er PTS vidéo) et octets du
    champ 2 (parité retirée) de chaque image, dans l'ordre d'affichage."""
    pes_off, pes_pts, frames = [], [], []
    es_off, tail, tail_off, pid = 0, b"", 0, None
    with open(src, "rb") as f:
        while True:
            buf = f.read(CHUNK)
            if len(buf) < 188:
                break
            n = len(buf) // 188
            a = np.frombuffer(buf[:n * 188], np.uint8).reshape(n, 188)
            a = a[a[:, 0] == 0x47]
            if pid is None:
                pid = _video_pid(a)
                if pid is None:
                    continue
            p = ((a[:, 1].astype(np.int32) & 0x1F) << 8) | a[:, 2]
            a = a[p == pid]
            if not len(a):
                continue
            afc = (a[:, 3] >> 4) & 3
            st = np.where(afc & 2, 5 + a[:, 4].astype(np.int32), 4)
            st = np.minimum(np.where(afc & 1, st, 188), 188)
            pusi = (a[:, 1] & 0x40) != 0
            lens = 188 - st
            starts = es_off + np.concatenate(([0], np.cumsum(lens)[:-1]))
            es = a[np.arange(188)[None, :] >= st[:, None]].tobytes()
            for o in starts[pusi]:
                k = int(o - es_off)
                h = es[k:k + 14]
                if len(h) >= 14 and h[:3] == b"\x00\x00\x01" and h[7] & 0x80:
                    pes_off.append(int(o))
                    pes_pts.append((((h[9] >> 1) & 7) << 30) | (h[10] << 22)
                                   | ((h[11] >> 1) << 15) | (h[12] << 7)
                                   | (h[13] >> 1))
            data = tail + es
            base = es_off - len(tail)
            i = data.find(b"GA94\x03")
            while i >= 0:
                g = base + i
                if g >= tail_off and i + 7 <= len(data):
                    cnt = data[i + 5] & 0x1F
                    blk = data[i + 7:i + 7 + 3 * cnt]
                    if len(blk) == 3 * cnt:
                        f2 = bytearray()
                        for j in range(cnt):
                            b0, d1, d2 = blk[3 * j:3 * j + 3]
                            if b0 & 4 and b0 & 3 == 1:
                                f2 += bytes((d1 & 0x7F, d2 & 0x7F))
                        frames.append((g, bytes(f2)))
                i = data.find(b"GA94\x03", i + 1)
            es_off += len(es)
            tail, tail_off = data[-64:], es_off
    if not frames or not pes_pts:
        return np.zeros(0), []
    po = np.array(pes_off, np.int64)
    pp = np.array(pes_pts, np.int64)
    # PTS sur 33 bits : on déroule un éventuel passage par zéro
    d = np.diff(pp)
    pp = pp + np.concatenate(([0], np.cumsum(np.where(d < -(1 << 32), 1 << 33, 0))))
    pos = np.array([g for g, _ in frames], np.int64)
    idx = np.maximum(np.searchsorted(po, pos, side="right") - 1, 0)
    t = (pp[idx] - pp.min()) / 90000.0
    order = np.argsort(t, kind="stable")
    return t[order], [frames[k][1] for k in order]


def names(t, f2):
    """Messages XDS « nom du programme » : liste (temps, nom)."""
    out, cur = [], None
    for k in range(len(t)):
        b = f2[k]
        for j in range(0, len(b) - 1, 2):
            a0, a1 = b[j], b[j + 1]
            if a0 == 0 and a1 == 0:
                continue
            if 0x01 <= a0 <= 0x0E and a0 % 2 == 1:
                cur = [float(t[k]), a0, a1, bytearray()]
            elif a0 == 0x0F:
                if cur and cur[1] == 1 and cur[2] == 3:
                    out.append((cur[0], cur[3].replace(b"\0", b"")
                                .decode("latin-1").strip()))
                cur = None
            elif cur is not None and a0 >= 0x20:
                cur[3] += bytes((a0, a1))
    return out


def changes(msgs):
    """Premier envoi de chaque nouveau nom."""
    out, prev = [], None
    for a, s in msgs:
        if s != prev:
            out.append((a, s))
            prev = s
    return out


def norm(s):
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def title_of(path):
    """Titre de l'émission d'après le nom du fichier : sans l'année, le
    numéro d'épisode et ce qui suit."""
    b = os.path.splitext(os.path.basename(path))[0]
    b = re.split(r"\s+S\d+E\d+|\s+\(\d{4}\)|\s+\d{4}_\d\d_\d\d", b)[0]
    return b.strip()


def measure(src):
    """Dictionnaire à ajouter au .npz des mesures."""
    t, f2 = read_cc(src)
    ch = changes(names(t, f2))
    return {"xds_t": np.array([a for a, _ in ch], np.float64),
            "xds_nom": np.array([s for _, s in ch], dtype="U64"),
            "xds_titre": np.array(title_of(src))}


if __name__ == "__main__":
    r = measure(sys.argv[1])
    print(f"Titre : {r['xds_titre']}")
    for a, s in zip(r["xds_t"], r["xds_nom"]):
        print(f"{a:9.2f}  {s}")
