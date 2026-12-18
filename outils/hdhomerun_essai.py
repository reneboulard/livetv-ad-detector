"""Essai des chaînes d'un HDHomeRun (rien n'est intégré à l'outil).

    python outils/hdhomerun_essai.py <ip> [dossier] [--duree 30] [--canaux 2.1,10.1]

Pour chaque chaîne : extrait de N s enregistré dans <dossier>, signal lu dans
status.json pendant la réception, puis analyse de l'extrait : format (ffprobe),
sous-titres codés, XDS (classes reçues, noms diffusés), images perdues et
erreurs de décodage. Saute une chaîne si aucun syntoniseur n'est libre.
Tableau final + <dossier>/rapport.json.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [RACINE, os.path.join(RACINE, "lib")]
import reglages  # noqa: E402
import xds  # noqa: E402

CLASSES = {1: "actuel", 2: "suivant", 3: "chaîne", 4: "divers", 5: "public",
           6: "réservé", 7: "privé"}
TYPES = {(1, 3): "nom du programme", (1, 5): "classement", (1, 8): "protection copie",
         (1, 1): "début/ID", (1, 2): "durée", (1, 4): "type", (5, 1): "nom de la chaîne",
         (5, 2): "indicatif", (3, 1): "nom de la chaîne", (3, 2): "indicatif",
         (4, 1): "heure", (1, 0x0C): "audio/composite"}


def lire(url, timeout=5):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def libres(ip):
    try:
        return sum(1 for s in lire(f"http://{ip}/status.json")
                   if s.get("Resource", "").startswith("tuner") and len(s) == 1)
    except Exception:
        return None


def enregistrer(ip, canal, duree, sortie, signal):
    """Extrait de `duree` s ; pendant ce temps, relève le signal du syntoniseur."""
    fin = threading.Event()

    def relever():
        while not fin.is_set():
            try:
                for s in lire(f"http://{ip}/status.json"):
                    if str(s.get("VctNumber")) == canal:
                        signal.append(s)
            except Exception:
                pass
            fin.wait(2)
    th = threading.Thread(target=relever, daemon=True)
    th.start()
    try:
        url = f"http://{ip}:5004/auto/v{canal}?duration={duree}"
        with urllib.request.urlopen(url, timeout=duree + 20) as r, open(sortie, "wb") as f:
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                f.write(b)
    finally:
        fin.set()
        th.join()


def sonder(ts):
    r = subprocess.run([reglages.ffprobe(), "-v", "error", "-show_streams", "-show_format",
                        "-of", "json", ts], capture_output=True, text=True, errors="replace")
    j = json.loads(r.stdout or "{}")
    v = next((s for s in j.get("streams", []) if s.get("codec_type") == "video"), {})
    aud = [s for s in j.get("streams", []) if s.get("codec_type") == "audio"]
    num, _, den = (v.get("avg_frame_rate") or "0/1").rstrip(",").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 0
    return {
        "video": f"{v.get('codec_name')} {v.get('width')}x{v.get('height')} "
                 f"{fps:.2f} i/s {v.get('field_order', '')}".strip(),
        "cc": bool(v.get("closed_captions")),
        "audio": [f"{s.get('codec_name')} {s.get('channels')}c "
                  f"{(s.get('tags') or {}).get('language', '?')}" for s in aud],
        "debit_mbps": round(int(j.get("format", {}).get("bit_rate", 0) or 0) / 1e6, 1),
        "fps": fps,
    }


def trous(ts, fps):
    """Trous d'horodatage vidéo (images perdues) et erreurs de décodage."""
    r = subprocess.run([reglages.ffprobe(), "-v", "error", "-select_streams", "v:0",
                        "-show_entries", "packet=dts", "-of", "csv=p=0", ts],
                       capture_output=True, text=True, errors="replace")
    d = [float(x) for x in re.findall(r"^\d+", r.stdout, re.M)]
    ecarts = [(b - a) / 90000.0 for a, b in zip(d, d[1:])]
    pas = 1.0 / fps if fps else 1 / 29.97
    perdu = sum(e - pas for e in ecarts if e > 1.5 * pas)
    nb = sum(1 for e in ecarts if e > 1.5 * pas)
    dec = subprocess.run([reglages.ffmpeg(), "-v", "error", "-i", ts, "-map", "0:v:0",
                          "-f", "null", "-"], capture_output=True, text=True, errors="replace")
    return {"trous": nb, "perdu_s": round(perdu, 2),
            "erreurs_decodage": len([l for l in dec.stderr.splitlines() if l.strip()])}


def analyse_xds(ts):
    t, f2 = xds.read_cc(ts)
    vus = {}
    for b in f2:
        for j in range(0, len(b) - 1, 2):
            a0, a1 = b[j], b[j + 1]
            if 0x01 <= a0 <= 0x0E and a0 % 2 == 1:
                k = ((a0 + 1) // 2, a1)
                vus[k] = vus.get(k, 0) + 1
    paquets = {f"{CLASSES.get(c, c)}/{TYPES.get((c, ty), hex(ty))}": n
               for (c, ty), n in sorted(vus.items())}
    noms = xds.changes(xds.names(t, f2))
    return {"images_avec_cc": sum(1 for b in f2 if b), "paquets": paquets,
            "noms": [(round(a, 1), s) for a, s in noms]}


def main(argv):
    ip = argv[0]
    dossier = argv[1] if len(argv) > 1 and not argv[1].startswith("--") else \
        os.path.join(os.getcwd(), "hdhomerun_essai")
    duree = int(argv[argv.index("--duree") + 1]) if "--duree" in argv else 30
    os.makedirs(dossier, exist_ok=True)
    dev = lire(f"http://{ip}/discover.json")
    print(f"{dev.get('FriendlyName')} {dev.get('ModelNumber')}, micrologiciel "
          f"{dev.get('FirmwareVersion')}, {dev.get('TunerCount')} syntoniseurs")
    lineup = lire(f"http://{ip}/lineup.json")
    if "--canaux" in argv:
        voulus = argv[argv.index("--canaux") + 1].split(",")
        lineup = [c for c in lineup if c["GuideNumber"] in voulus]
    rapport = []
    for c in lineup:
        canal, nom = c["GuideNumber"], c["GuideName"]
        print(f"\n== {canal} {nom} ==", flush=True)
        if libres(ip) == 0:
            print("   aucun syntoniseur libre : sautée")
            rapport.append({"canal": canal, "nom": nom, "saute": True})
            continue
        ts = os.path.join(dossier, f"{canal} {re.sub(r'[^A-Za-z0-9-]', '_', nom)}.ts")
        sig = []
        try:
            enregistrer(ip, canal, duree, ts, sig)
        except Exception as ex:                    # noqa: BLE001
            print(f"   réception impossible : {ex}")
            rapport.append({"canal": canal, "nom": nom, "erreur": str(ex)})
            continue
        r = {"canal": canal, "nom": nom, "taille_mo": round(os.path.getsize(ts) / 1e6, 1)}
        if sig:
            for k, cle in (("SignalStrengthPercent", "force"), ("SignalQualityPercent", "qualite"),
                           ("SymbolQualityPercent", "symboles")):
                # les premiers relevés précèdent l'accrochage (0 %) : écartés
                v = [s[k] for s in sig[1:] or sig if k in s]
                if v:
                    r[cle] = min(v)
                    r[cle + "_moy"] = round(sum(v) / len(v))
            r["syntoniseur"] = sig[-1].get("Resource")
        try:
            r.update(sonder(ts))
            r.update(trous(ts, r.get("fps")))
            r["xds"] = analyse_xds(ts)
        except Exception as ex:                    # noqa: BLE001
            r["erreur"] = str(ex)
        rapport.append(r)
        print(json.dumps(r, ensure_ascii=False, indent=1)[:1500], flush=True)
    with open(os.path.join(dossier, "rapport.json"), "w", encoding="utf-8") as f:
        json.dump(rapport, f, ensure_ascii=False, indent=1)

    print("\nCanal  Nom        Force Qual Symb  Vidéo                              CC  "
          "Trous Perdu Err  XDS")
    for r in rapport:
        if r.get("saute") or "video" not in r:
            print(f"{r['canal']:<6} {r['nom']:<10} {'sautée' if r.get('saute') else r.get('erreur')}")
            continue
        x = r.get("xds", {})
        noms = len(x.get("noms", []))
        genre = ("noms: " + ", ".join(s for _, s in x["noms"][:4])) if noms else \
            (", ".join(x.get("paquets", {})) or "aucun")
        print(f"{r['canal']:<6} {r['nom']:<10} {r.get('force', '?'):>4}% {r.get('qualite', '?'):>3}% "
              f"{r.get('symboles', '?'):>3}%  {r['video']:<34} {'oui' if r['cc'] else 'non':<3} "
              f"{r['trous']:>5} {r['perdu_s']:>5} {r['erreurs_decodage']:>4}  {genre[:70]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
