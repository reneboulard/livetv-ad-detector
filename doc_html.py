"""Markdown -> HTML, le sous-ensemble utilisé par GUIDE.md et API.md : titres
(avec ancres), paragraphes, listes, tableaux, blocs de code, citations, gras,
italique, code et liens. Sert au site de test (outils/publication/publier.py) et
au guide affiché par l'outil web (/guide), pour la version installée.

Le guide est découpé en pages (onglets) par des lignes
`<!-- page: <id> | <Onglet> / <Sous-onglet> -->` : voir `pages()`. Une ligne
`<!-- bloc: <nom> -->` reçoit un morceau de HTML fourni par l'appelant (liste
des versions du site) ; toute autre ligne de commentaire HTML est ignorée."""
import html
import re


def _en_ligne(t, liens):
    codes = []

    def garder(x):                                      # le code est mis de côté : **`x`** reste possible
        codes.append("<code>" + html.escape(x.group(1)) + "</code>")
        return f"\x00{len(codes) - 1}\x00"
    m = html.escape(re.sub(r"`([^`]+)`", garder, t), quote=False)
    m = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", m)
    m = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", m)

    def lien(x):
        texte, cible = x.group(1), x.group(2)
        if callable(liens):                         # pages() : liens résolus d'une page à l'autre
            href = liens(cible)
            if href:
                return f'<a href="{html.escape(href)}">{texte}</a>'
            if re.match(r"^https?://", cible):
                return f'<a href="{html.escape(cible)}">{texte}</a>'
            return texte
        base = cible.split("#")[0]
        if base in liens:
            return f'<a href="{liens[base]}{cible[len(base):]}">{texte}</a>'
        if cible.startswith("#") or re.match(r"^https?://", cible):
            return f'<a href="{html.escape(cible)}">{texte}</a>'
        return texte  # fichier du dépôt : pas de lien sur le site
    m = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", lien, m)
    return re.sub("\x00(\\d+)\x00", lambda x: codes[int(x.group(1))], m)


def _ancre(titre, vus):
    a = re.sub(r"[^\w\s-]", "", titre.lower()).strip()
    a = re.sub(r"\s+", "-", a) or "section"
    base, n = a, 1
    while a in vus:
        n += 1
        a = f"{base}-{n}"
    vus.add(a)
    return a


def markdown(texte, liens=None, vus=None, blocs=None, h1=1):
    """HTML du texte ; `liens` : {fichier du dépôt (GUIDE.md…): adresse de sa page},
    ou une fonction cible -> adresse (None : pas de lien). `vus` : ancres déjà
    données (partagé entre les pages d'un même guide). `blocs` : {nom: HTML} des
    lignes `<!-- bloc: nom -->`. `h1` : niveau donné aux titres `#`."""
    liens = liens or {}
    blocs = blocs or {}
    vus = set() if vus is None else vus
    lignes = texte.replace("\r\n", "\n").split("\n")
    out, para, liste, item = [], [], [], []   # liste : pile de (type, indentation)
    i = 0

    def fermer_para():
        if para:
            out.append("<p>" + _en_ligne(" ".join(para), liens) + "</p>")
            para.clear()

    def fermer_item():  # texte d'un élément de liste, rendu d'un coup (gras sur plusieurs lignes)
        if item:
            out.append(_en_ligne(" ".join(item), liens))
            item.clear()

    def fermer_listes(jusqua=-1):
        fermer_item()
        while liste and liste[-1][1] > jusqua:
            out.append("</li></" + liste.pop()[0] + ">")

    def dans_liste(l):
        """Une ligne en retrait appartient à l'élément de liste qui la contient : ferme
        seulement les listes au moins aussi en retrait qu'elle (toutes, sans retrait)."""
        fermer_listes(len(l) - len(l.lstrip()) - 1)
        fermer_item()

    coupe = False                                       # ligne vide vue dans l'élément de liste en cours
    while i < len(lignes):
        l = lignes[i]
        if l.strip().startswith("```"):
            fermer_para(); dans_liste(l)
            coupe = False
            retrait = len(l) - len(l.lstrip())
            bloc, i = [], i + 1
            while i < len(lignes) and not lignes[i].strip().startswith("```"):
                x = lignes[i]
                bloc.append(x[min(retrait, len(x) - len(x.lstrip())):]); i += 1
            out.append("<pre><code>" + html.escape("\n".join(bloc)) + "</code></pre>")
            i += 1
            continue
        m = re.match(r"^\s*<!--(.*?)-->\s*$", l)
        if m:                                           # commentaire : bloc fourni, sinon rien
            fermer_para(); fermer_listes()
            b = re.match(r"^\s*bloc:\s*([\w-]+)\s*$", m.group(1))
            if b and blocs.get(b.group(1)):
                out.append(blocs[b.group(1)])
            i += 1
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", l)
        if m:
            fermer_para(); fermer_listes()
            n, titre = max(len(m.group(1)), h1), m.group(2).strip()
            out.append(f'<h{n} id="{_ancre(titre, vus)}">{_en_ligne(titre, liens)}</h{n}>')
            i += 1
            continue
        if l.lstrip().startswith("|") and i + 1 < len(lignes) and re.match(r"^\s*\|[\s:|-]+\|\s*$", lignes[i + 1]):
            fermer_para(); dans_liste(l)
            coupe = False

            def cellules(x):
                return [c.strip() for c in x.strip().strip("|").split("|")]
            out.append("<table><thead><tr>" + "".join(f"<th>{_en_ligne(c, liens)}</th>" for c in cellules(l)) + "</tr></thead><tbody>")
            i += 2
            while i < len(lignes) and lignes[i].lstrip().startswith("|"):
                out.append("<tr>" + "".join(f"<td>{_en_ligne(c, liens)}</td>" for c in cellules(lignes[i])) + "</tr>")
                i += 1
            out.append("</tbody></table>")
            continue
        if l.startswith(">"):
            fermer_para(); fermer_listes()
            bloc = []
            while i < len(lignes) and lignes[i].startswith(">"):
                bloc.append(lignes[i][1:].strip()); i += 1
            out.append("<blockquote><p>" + _en_ligne(" ".join(bloc), liens) + "</p></blockquote>")
            continue
        m = re.match(r"^(\s*)([-*]|\d+[.)])\s+(.*)$", l)
        if m:
            fermer_para()
            ind, genre = len(m.group(1)), ("ul" if m.group(2) in "-*" else "ol")
            fermer_item()
            debut = m.group(2)[:-1] if genre == "ol" else "1"     # une liste peut commencer à 8
            ouvrir = f"<{genre}><li>" if debut == "1" else f'<{genre} start="{int(debut)}"><li>'
            if liste and ind > liste[-1][1]:
                out.append(ouvrir)
                liste.append((genre, ind))
            else:
                fermer_listes(ind)
                if liste and liste[-1][1] == ind:
                    out.append("</li><li>")
                else:
                    out.append(ouvrir)
                    liste.append((genre, ind))
            item.append(m.group(3))
            coupe = False
            i += 1
            continue
        if not l.strip():
            fermer_para()
            # une liste continue si la ligne suivante non vide est indentée ou un autre élément
            j = i + 1
            while j < len(lignes) and not lignes[j].strip():
                j += 1
            if liste and not (j < len(lignes) and (lignes[j].startswith(" ") or re.match(r"^([-*]|\d+[.)])\s", lignes[j]))):
                fermer_listes()
            elif item:                                  # ligne vide dans un élément : paragraphe suivant
                fermer_item()
                coupe = True
            i += 1
            continue
        if liste and l.startswith(" "):
            if liste[-1][1] >= len(l) - len(l.lstrip()):
                dans_liste(l)
            if coupe and not item:
                out.append("<br><br>")
            coupe = False
            item.append(l.strip())
            i += 1
            continue
        fermer_listes()
        para.append(l.strip())
        i += 1
    fermer_para(); fermer_listes()
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Guide en pages (onglets)
# ---------------------------------------------------------------------------
PAGE = re.compile(r"^\s*<!--\s*page:\s*([a-z0-9/-]+)\s*\|\s*(.+?)\s*-->\s*$")


def decouper(documents):
    """`documents` : [(nom du fichier, texte)], dans l'ordre des pages. Rend
    (titre, pages) ; titre : le `#` qui précède la 1re page ; chaque page :
    {id, onglet, sous, libelle, fichier, md}. Le texte d'avant la 1re marque d'un
    document (hors titre) est ignoré."""
    titre, pages = None, []
    for nom, texte in documents:
        courante = None
        for l in texte.replace("\r\n", "\n").split("\n"):
            m = PAGE.match(l)
            if m:
                libelle = m.group(2)
                onglet, _, sous = (x.strip() for x in libelle.partition(" / "))
                courante = {"id": m.group(1), "onglet": onglet, "sous": sous or None,
                            "libelle": libelle, "fichier": nom, "md": []}
                pages.append(courante)
            elif courante is not None:
                courante["md"].append(l)
            elif titre is None and l.startswith("# "):
                titre = l[2:].strip()
    for p in pages:
        p["md"] = "\n".join(p["md"])
    ids = [p["id"] for p in pages]
    if len(set(ids)) != len(ids):
        raise ValueError("page en double : " + ", ".join(sorted({i for i in ids if ids.count(i) > 1})))
    return titre, pages


def pages(documents, url, blocs=None):
    """Découpe et convertit un guide en pages. `url(id)` : adresse d'une page.
    Les ancres sont uniques sur tout le guide ; un lien `#ancre`, `GUIDE.md#ancre`
    ou `API.md` mène à la page qui la contient. Rend (titre, pages), chaque page
    avec `html` en plus."""
    titre, liste = decouper(documents)
    vus, ou = set(), {}
    for p in liste:                                     # 1re passe : où est chaque ancre
        for a in re.findall(r'<h\d id="([^"]+)"', markdown(p["md"], {}, vus, blocs, 2)):
            ou[a] = p["id"]
    premiere = {}
    for p in liste:
        premiere.setdefault(p["fichier"], p["id"])
    fichiers = {n: premiere[n] for n, _ in documents if n in premiere}
    vus = set()
    for p in liste:
        def resoudre(cible, ici=p["id"]):
            base, _, frag = cible.partition("#")
            if base and base not in fichiers:
                return None                             # autre fichier du dépôt : pas de lien
            if not frag:
                return url(fichiers[base]) if base else None
            page = ou.get(frag)
            if page is None:
                return url(fichiers[base]) if base else None
            return ("" if page == ici else url(page)) + "#" + frag
        p["html"] = markdown(p["md"], resoudre, vus, blocs, 2)
    return titre, liste


def onglets(liste, ici, url):
    """Barre d'onglets (et de sous-onglets de l'onglet ouvert) pour la page `ici`."""
    groupes = []
    for p in liste:
        g = p["id"].split("/")[0]
        if not groupes or groupes[-1][0] != g:
            groupes.append((g, []))
        groupes[-1][1].append(p)
    courant = ici.split("/")[0]
    haut = []
    for g, ps in groupes:
        actif = ' aria-current="page"' if g == courant else ""
        haut.append(f'<a href="{html.escape(url(ps[0]["id"]))}"{actif}>{html.escape(ps[0]["onglet"])}</a>')
    out = '<nav class="onglets">' + "".join(haut) + "</nav>"
    sous = next(ps for g, ps in groupes if g == courant)
    if len(sous) > 1 or sous[0]["sous"]:
        out += '<nav class="sous-onglets">' + "".join(
            f'<a href="{html.escape(url(p["id"]))}"' + (' aria-current="page"' if p["id"] == ici else "")
            + f'>{html.escape(p["sous"] or p["onglet"])}</a>' for p in sous) + "</nav>"
    return out


def suite(liste, ici, url, precedent="←", suivant=""):
    """Liens vers la page précédente et la suivante, au bas d'une page."""
    i = next(k for k, p in enumerate(liste) if p["id"] == ici)
    morceaux = []
    if i > 0:
        p = liste[i - 1]
        morceaux.append(f'<a class="precedent" href="{html.escape(url(p["id"]))}">{precedent} {html.escape(p["libelle"])}</a>')
    if i + 1 < len(liste):
        p = liste[i + 1]
        morceaux.append(f'<a class="suivant" href="{html.escape(url(p["id"]))}">{(suivant + " ") if suivant else ""}{html.escape(p["libelle"])} →</a>')
    return '<nav class="suite">' + "".join(morceaux) + "</nav>"
