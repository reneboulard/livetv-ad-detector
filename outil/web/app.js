"use strict";
// Outil de validation — étapes 2 à 5 : liste, lecture, édition des pauses,
// marques. Convention : une pause est une plage d'images [a, b] INCLUSES
// (a = 1re image de la pause, b = dernière). Dans le .VPrj : [a/fps, (b+1)/fps[.

const $ = (s) => document.querySelector(s);
const etat = {
  liste: [], r: null, centre: 0, nb: 9, jeton: 0, choisie: null,
  det: [], ed: [], orig: "[]", histo: [], sel: -1,
  mode: null,          // {type: "nouvelle", a} | {type: "plage", genre, a}
  marques: [], cadrage: false, fr: [],
  vue: "pauses",       // "pauses" (étape 1) | "marques" (étape 2)
};
const GENRES = { bumper: "bumper", generique: "générique", identifiant: "identifiant de chaîne" };
const DEBUT = { bumper: "Début de bumper", generique: "Début de générique", identifiant: "Début d'identifiant de chaîne" };
const FIN = { bumper: "Fin du bumper", generique: "Fin du générique", identifiant: "Fin de l'identifiant" };
const DU = { bumper: "du bumper", generique: "du générique", identifiant: "de l'identifiant" };
const LIB = { bumper: "Bumper", generique: "Générique", identifiant: "Identifiant", logo: "Logo", note: "Note" };

function fmt(t) {
  t = Math.max(0, t);
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = t % 60;
  return `${h}:${String(m).padStart(2, "0")}:${s.toFixed(2).padStart(5, "0")}`;
}
const n_de = (t) => Math.round(t * etat.r.fps);
const t_de = (n) => n / etat.r.fps;
// Une fin au-delà de la dernière image décodée (VideoReDo compte jusqu'à la
// toute fin du fichier, où les dernières images sont incomplètes) est
// ramenée à la dernière image : la pause va « jusqu'à la fin ».
const enImages = (l) => l.map(([s, e]) => [n_de(s), Math.min(n_de(e) - 1, etat.r.n_images - 1)]);
async function api(url, corps) {
  const opt = corps === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corps) };
  const r = await fetch(url, opt);
  if (r.status === 401) { location.href = "/connexion"; throw new Error(T("erreur.session")); }
  const j = await r.json();
  if (!r.ok) { const e = new Error(j.erreur || r.statusText); e.statut = r.status; e.donnees = j; throw e; }
  return j;
}
function message(txt, erreur) {
  const m = $("#message");
  m.hidden = !txt; m.className = erreur ? "erreur" : ""; m.innerHTML = txt || "";
  if (txt && !erreur) setTimeout(() => { if (m.innerHTML === txt) m.hidden = true; }, 12000);
}
const sale = () => JSON.stringify(etat.ed) !== etat.orig;

// ------------------------------------------------------------ liste
async function afficherListe() {
  if (etat.r && sale() && !confirm(T("confirmer.abandon"))) return;
  etat.r = null;
  $("#vue-liste").hidden = false; $("#vue-enreg").hidden = true; $("#edition").hidden = true;
  $("#auto-marques").hidden = true; $("#vue-gestion").hidden = true;
  $("#titre").textContent = T("app.titre"); $("#info").textContent = "";
  history.replaceState(null, "", "#");
  $("#compte").textContent = T("commun.chargement");
  etat.liste = await api("/api/liste");
  remplirListe();
}
// État d'un enregistrement (valeur du serveur, en français : c'est aussi la
// clé du filtre) -> classe, icône et clé de traduction (glossaire, § 9)
const ETATS = {
  "intégré": ["integre", "✓", "etat.integre"],
  "validé, à intégrer": ["aintegrer", "◐", "etat.a_integrer"],
  "à valider": ["avalider", "○", "etat.a_valider"],
  "modifié depuis l'intégration": ["aintegrer", "✎", "etat.modifie"],
  "vidéo absente": ["", "⊘", "etat.absente"],
};
function remplirListe() {
  const f = $("#filtre").value.toLowerCase(), fe = $("#filtre-etat").value;
  const rows = etat.liste.filter((r) =>
    (!fe || r.etat === fe) &&
    (!f || (r.nom + " " + r.chaine + " " + r.groupe).toLowerCase().includes(f)));
  $("#compte").textContent = T("liste.compte", { n: rows.length });
  const tb = $("#table-liste tbody"); tb.innerHTML = "";
  for (const r of rows) {
    const tr = document.createElement("tr");
    if (!r.video) tr.className = "absente";
    const [cl, ic, cle] = ETATS[r.etat] || ["", "?", ""];
    tr.innerHTML = `<td>${r.date}</td><td>${r.chaine}</td><td></td>
      <td><span class="etiquette icone ${cl}"></span></td>
      <td class="muted"></td>`;
    tr.children[2].textContent = r.nom;
    const et = tr.children[3].firstChild;
    et.textContent = ic; et.title = cle ? T(cle) : r.etat;
    tr.children[4].textContent = r.video ? T(r.archive ? "liste.video.archive" : "liste.video.bibliotheque") : "—";
    if (r.video) tr.onclick = () => ouvrir(r.nom);
    tb.appendChild(tr);
  }
}

// ------------------------------------------------------------ enregistrement
async function ouvrir(nom, n) {
  $("#vue-liste").hidden = true; $("#vue-enreg").hidden = false; $("#vue-gestion").hidden = true;
  $("#titre").textContent = nom;
  $("#info").textContent = T("enreg.chargement");
  $("#bande").innerHTML = ""; message("");
  if (etat.r && etat.r.nom !== nom) $("#panneau-export").hidden = true;
  let r;
  try { r = await api("/api/enreg?nom=" + encodeURIComponent(nom)); }
  catch (e) {
    $("#info").textContent = e.message;
    if (e.donnees && e.donnees.reparation) suivreReparation(nom);
    return;
  }
  etat.r = r;
  // En-tête en trois lignes « libellé : valeur » (glossaire : pas de pluriel à accorder)
  const e = r.emission && r.emission.groupe && r.emission.groupe !== "films" ? r.emission : null;
  const fiche = [r.chaine, `${T.nombre(r.fps, 2)} ${T("unite.ips")}`, T("info.duree", { d: fmt(r.duree) }),
    T("info.profil", { p: T("profil." + r.profil, null, r.profil) }), T("info.logo", { l: r.logo === "logo de chaîne" ? T("info.logo_chaine") : r.logo.replace(/^logo-/, "") })];
  if (e) fiche.push(T("info.emission", { f: T(e.format === "reguliere" ? "emission.reguliere" : "emission.unique") }) +
    (e.special ? " " + T("info.special") : "") +
    (e.gabarit ? " " + T("info.gabarit", { n: e.gabarit.episodes }) : ""));
  fiche.push(T("info.etat", { e: r.valides.length
    ? T("info.valide", { s: T("source." + r.source_valides, null, r.source_valides) }) : T("info.non_valide") }));
  if (r.repare) fiche.push(T(r.repare.auto ? "info.repare_auto" : "info.repare", { d: r.repare.date }));
  const lignes = [fiche.join(" · ")];
  const rt = texteRegle(e);
  if (rt) lignes.push(rt);
  etat.det = enImages(r.detecteur);
  etat.conf = r.confiance || [];
  const nc = { "sûre": 0, probable: 0, douteuse: 0 };
  for (const p of etat.conf) for (const c of p) if (c.niveau in nc) nc[c.niveau]++;
  const l2 = [];
  if (etat.conf.length) l2.push(T("info.limites", { s: nc["sûre"], p: nc.probable, d: nc.douteuse }));
  // Pauses suspectes : le détecteur les laisse hors du .edl tant que vous n'avez pas validé
  etat.sus = r.suspectes || [];
  const nsus = etat.sus.filter((x) => x.suspecte).length;
  if (nsus) l2.push(T("info.suspectes", { n: nsus }));
  if (l2.length) lignes.push(l2.join(" · "));
  // Pubs déjà entendues : bibliothèque, pauses du détecteur où rien n'est reconnu, passages reconnus hors pause
  const pi = r.pubs_info || { n: 0 };
  if (pi.n) {
    const sans = etat.det.filter(([a, b]) => a > 0 && b < r.n_images - 2 && pubSec(a, b) < 1).length;
    const l3 = [T("info.pubs", { n: pi.n, h: T.nombre(pi.heures) })];
    if (sans) l3.push(T("info.pubs_sans", { n: sans }));
    if ((r.pubs_hors || []).length) l3.push(T("info.pubs_hors", { n: r.pubs_hors.length }));
    lignes.push(l3.join(" · "));
  }
  $("#info").textContent = lignes.join("\n");
  etat.ed = enImages(r.valides.length ? r.valides : r.detecteur);
  etat.orig = r.valides.length ? JSON.stringify(etat.ed) : "[]";
  etat.histo = []; etat.mode = null; etat.choisie = null; etat.sel = -1;
  etat.marques = r.marques || [];
  agrandir(null);
  appliquerVue();
  majTout();
  aller(n !== undefined ? n : (etat.fr[0] ? etat.fr[0].n : 0));
}

// Règle de validation de l'émission (bumpers, générique) : rappelée dans
// l'en-tête et sur la ligne de décision du mode Pauses, pour valider chaque
// épisode comme les précédents. "" si rien n'est choisi ou émission unique.
function texteRegle(e, court) {
  const rg = e && e.format === "reguliere" ? e.regle || {} : {};
  if (!rg.bumpers && !rg.generique) return "";
  const p = [];
  if (rg.bumpers) p.push(T("regle.bumpers") + " : " + T("regle.bumpers." + rg.bumpers));
  if (rg.generique) p.push(T("regle.generique") + " : " + T("regle.generique." + rg.generique));
  return court ? p.join(" · ") : T("info.regle", { r: p.join(" · "), d: rg.regle_date || "?" });
}

// ------------------------------------------------------------ modes
function appliquerVue() {
  const p = etat.vue === "pauses";
  document.querySelectorAll(".onglets [data-mode]").forEach((b) => b.classList.toggle("actif", b.dataset.mode === etat.vue));
  $("#carte-pauses").hidden = !p; $("#carte-marques").hidden = p;
  $("#edition").hidden = !p || !etat.r;
  $("#auto-marques").hidden = p || !etat.r;
}
async function changerVue(v) {
  if (v === etat.vue || !etat.r) return;
  if (v === "marques" && sale()) {
    if (!confirm(T("confirmer.avant_marques"))) return;
    if (!(await enregistrer(true))) return;
  }
  etat.vue = v; etat.mode = null; finCadrage();
  appliquerVue(); majTout(); afficherBande();
}
document.querySelectorAll(".onglets [data-mode]").forEach((b) => b.onclick = () => changerVue(b.dataset.mode));
function majTout() {
  etat.ed.sort((x, y) => x[0] - y[0]);
  etat.fr = frontieres();
  const s = sale();
  $("#sale").textContent = s ? T(etat.r.valides.length ? "sale.modifiees" : "sale.pas_encore") : "";
  $("#annuler").disabled = !etat.histo.length;
  dessinerLigne(); remplirPauses(); remplirMarques(); afficherTest(); afficherDecision();
}
function frontieres() {
  const out = [];
  for (const [src, liste] of [["det", etat.det], ["val", etat.ed]]) {
    for (const [a, b] of liste) {
      if (a > 0) out.push({ n: a, type: "debut", src });
      if (b < etat.r.n_images - 2) out.push({ n: b, type: "fin", src });
    }
  }
  return out.sort((x, y) => x.n - y.n);
}
const dans = (n, l) => l.some(([a, b]) => n >= a && n <= b);

// ------------------------------------------------------------ confiance
// Confiance d'une limite du détecteur ({origine, niveau, exactes, total}),
// ou null (limite au bord du fichier, ou serveur sans cette information).
function confDe(n, type) {
  const k = type === "debut" ? 0 : 1;
  const i = etat.det.findIndex((p) => p[k] === n);
  const c = i >= 0 && etat.conf && etat.conf[i] ? etat.conf[i][k] : null;
  return c && c.niveau !== "bord" ? c : null;
}
const CL_CONF = { "sûre": "sure", probable: "probable", douteuse: "douteuse" };
// Forme de chaque niveau : lisible même sans distinguer les couleurs
const FORME_CONF = { "sûre": "●", probable: "◆", douteuse: "▲" };
// Le niveau vient du serveur (français) ; sa traduction existe aussi (conf.sure…)
const nomOrigine = (o) => T("origine." + String(o || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9]+/gi, "_"), null, o);
const texteConf = (c) => T("conf.infobulle", { n: T("conf." + CL_CONF[c.niveau], null, c.niveau), o: nomOrigine(c.origine) })
  + (c.total ? " " + T("conf.infobulle_stat", { x: c.exactes, y: c.total }) : "");
const pastilleConf = (n, type) => {
  const c = confDe(n, type);
  return c ? ` <span class="conf ${CL_CONF[c.niveau] || ""}" title="${texteConf(c)}">${FORME_CONF[c.niveau] || "●"}</span>` : "";
};
// Pause du détecteur [a, b] suspecte ? Renvoie ses raisons (texte), ou null
function susDe(d) {
  if (!d) return null;
  const i = etat.det.findIndex((p) => p[0] === d[0] && p[1] === d[1]);
  const x = i >= 0 && etat.sus ? etat.sus[i] : null;
  return x && x.suspecte ? x.raisons.join(" ; ") : null;
}
// Secondes déjà entendues comme pub entre les images a et b (incluses)
function pubSec(a, b) {
  const s = t_de(a), e = t_de(b + 1);
  let tot = 0;
  for (const [x, y] of (etat.r.pubs || [])) tot += Math.max(0, Math.min(e, y) - Math.max(s, x));
  return tot;
}
// Limite du détecteur suivante qui n'est pas « sûre », ou passage reconnu
// comme pub hors des pauses du détecteur (pause manquée possible)
function aVerifier() {
  const ns = etat.fr.filter((f) => f.src === "det" && (confDe(f.n, f.type) || { niveau: "sûre" }).niveau !== "sûre")
    .map((f) => f.n).concat((etat.r.pubs_hors || []).map(([s]) => n_de(s))).sort((a, b) => a - b);
  const n = ns.find((x) => x > etat.centre);
  if (ns.length) aller(n !== undefined ? n : ns[0]);
  else message(TH("verifier.aucune"));
}

// ------------------------------------------------------------ ligne
function dessinerLigne() {
  const c = $("#ligne"), r = etat.r, dpr = window.devicePixelRatio || 1;
  const W = c.clientWidth, H = 130;
  c.width = W * dpr; c.height = H * dpr; c.style.height = H + "px";
  const g = c.getContext("2d"); g.scale(dpr, dpr);
  const css = getComputedStyle(document.documentElement), col = (v) => css.getPropertyValue(v).trim();
  const x = (t) => (t / r.duree) * W, xn = (n) => x(t_de(n));
  g.clearRect(0, 0, W, H);
  // marges d'Emby : voile gris avant l'heure prévue du début et après celle de la fin
  const mg = r.marges, traits = [];
  g.fillStyle = col("--muted"); g.globalAlpha = 0.22;
  if (mg && mg.debut > 0) { const px = x(Math.min(mg.debut, r.duree)); g.fillRect(0, 0, px, H); traits.push(px); }
  if (mg && mg.fin !== null && mg.fin < r.duree) { const px = x(Math.max(mg.fin, 0)); g.fillRect(px, 0, W - px, H); traits.push(px); }
  g.globalAlpha = 1;
  g.fillStyle = col("--bord"); g.fillRect(0, 2, W, 16); g.fillRect(0, 22, W, 16);
  g.fillStyle = col("--det");
  for (const [a, b] of etat.det) g.fillRect(xn(a), 2, Math.max(1.5, xn(b + 1) - xn(a)), 16);
  // pauses suspectes (hors du .edl avant validation) : éclaircies, soulignées en rouge
  etat.det.forEach((p, i) => {
    if (!(etat.sus && etat.sus[i] && etat.sus[i].suspecte)) return;
    const x0 = xn(p[0]), w = Math.max(1.5, xn(p[1] + 1) - x0);
    g.fillStyle = col("--carte"); g.globalAlpha = 0.6; g.fillRect(x0, 2, w, 16); g.globalAlpha = 1;
    g.fillStyle = col("--doute"); g.fillRect(x0, 16, w, 2);
  });
  // confiance de chaque limite du détecteur : ● vert, ◆ jaune ou ▲ rouge
  const cc = { "sûre": col("--val"), probable: col("--conf-probable"), douteuse: col("--conf-douteuse") };
  for (const [a, b] of etat.det) for (const [n, type, px] of [[a, "debut", xn(a)], [b, "fin", xn(b + 1)]]) {
    const c = confDe(n, type);
    if (!c) continue;
    g.beginPath();
    if (c.niveau === "probable") { g.moveTo(px, 5); g.lineTo(px + 5, 10); g.lineTo(px, 15); g.lineTo(px - 5, 10); g.closePath(); }
    else if (c.niveau === "douteuse") { g.moveTo(px, 4.5); g.lineTo(px + 5, 14); g.lineTo(px - 5, 14); g.closePath(); }
    else g.arc(px, 10, 4, 0, 2 * Math.PI);
    g.fillStyle = cc[c.niveau] || col("--muted"); g.fill();
    g.lineWidth = 1.5; g.strokeStyle = col("--carte") || "#fff"; g.stroke();
  }
  etat.ed.forEach(([a, b], i) => {
    g.fillStyle = col("--val");
    g.fillRect(xn(a), 22, Math.max(1.5, xn(b + 1) - xn(a)), 16);
    if (i === etat.sel) { g.strokeStyle = col("--accent"); g.lineWidth = 2; g.strokeRect(xn(a) - 1, 21, Math.max(3, xn(b + 1) - xn(a)) + 2, 18); }
  });
  // passages déjà entendus comme pub (bibliothèque des pauses validées, 30 jours)
  g.fillStyle = col("--pub");
  for (const [s, e] of (r.pubs || [])) g.fillRect(x(s), 40, Math.max(1, x(e) - x(s)), 4);
  g.font = "11px Segoe UI, sans-serif"; g.fillStyle = col("--muted");
  const L = r.signaux.logo, y0 = 100, hh = 54;
  g.strokeStyle = col("--logo"); g.lineWidth = 1; g.beginPath();
  const pas = Math.max(1, Math.floor(L.length / W));
  for (let i = 0; i < L.length; i += pas) {
    let v = 0; for (let j = i; j < Math.min(L.length, i + pas); j++) v = Math.max(v, L[j]);
    const px = x(i), py = y0 - Math.min(1, v) * hh;
    i === 0 ? g.moveTo(px, py) : g.lineTo(px, py);
  }
  g.stroke();
  g.fillStyle = col("--noir");
  for (const t of r.signaux.noirs) g.fillRect(x(t), 104, 1, 8);
  g.fillStyle = col("--alerte");
  if (etat.vue === "marques") for (const m of etat.marques) g.fillRect(xn(m.debut) - 1.5, 114, 3, 10);
  if (etat.mode) g.fillRect(xn(etat.mode.a) - 1.5, 38, 3, 8);
  g.fillStyle = col("--muted");
  for (let t = 600; t < r.duree; t += 600) g.fillRect(x(t), 124, 1, 6);
  g.globalAlpha = 0.8;
  for (const px of traits) g.fillRect(px - 0.5, 0, 1, H);      // heures prévues
  g.globalAlpha = 1;
  g.fillStyle = col("--accent");
  g.fillRect(x(t_de(etat.centre)) - 1, 0, 2, H);
  $("#legende-marges").hidden = !mg;
  if (mg) $("#legende-marges-texte").textContent = T("legende.marges", { a: dureeMarge(mg.pre), b: dureeMarge(mg.post) });
}
// Marge en minutes, ou en secondes si elle ne tombe pas juste (« 3 min », « 90 s », « −2 min »)
const dureeMarge = (s) => (s < 0 ? "−" : "") + (s % 60 ? Math.abs(s) + " s" : Math.abs(s) / 60 + " min");
$("#ligne").addEventListener("click", (ev) => {
  if (!etat.r) return;
  const rect = ev.currentTarget.getBoundingClientRect();
  const px = ev.clientX - rect.left, t = (px / rect.width) * etat.r.duree;
  const proche = etat.fr.map((f) => [Math.abs((t_de(f.n) / etat.r.duree) * rect.width - px), f])
    .sort((a, b) => a[0] - b[0])[0];
  aller(proche && proche[0] <= 6 ? proche[1].n : n_de(t));
});
window.addEventListener("resize", () => etat.r && dessinerLigne());

// ------------------------------------------------------------ tableau des pauses
function remplirPauses() {
  const tb = $("#table-pauses tbody"); tb.innerHTML = "";
  const D = etat.det, V = etat.ed, pris = new Set(), lignes = [];
  V.forEach((v, iv) => {
    let best = -1, ov = -1;
    D.forEach((d, i) => {
      const o = Math.min(v[1], d[1]) - Math.max(v[0], d[0]);
      if (o > ov && o >= 0 && !pris.has(i)) { ov = o; best = i; }
    });
    if (best >= 0) pris.add(best);
    lignes.push({ v, iv, d: best >= 0 ? D[best] : null });
  });
  D.forEach((d, i) => { if (!pris.has(i)) lignes.push({ v: null, iv: -1, d }); });
  lignes.sort((a, b) => (a.v || a.d)[0] - (b.v || b.d)[0]);
  const cel = (n) => n === null ? "<td class='muted'>—</td>" : `<td class="t" data-n="${n}">${fmt(t_de(n))}</td>`;
  const ecart = (v, d, type) => {
    if (d === null) return "<td class='muted'>—</td>";
    if (v === null) return `<td class="t" data-n="${d}">${fmt(t_de(d))}${pastilleConf(d, type)}</td>`;
    const e = d - v;
    return `<td class="t ${e === 0 ? "ok" : "ko"}" data-n="${d}">${e === 0 ? "= 0" : TH("pauses.ecart_images", { e: (e > 0 ? "+" : "") + e })}${pastilleConf(d, type)}</td>`;
  };
  for (const L of lignes) {
    const tr = document.createElement("tr");
    if (L.iv === etat.sel && L.iv >= 0) tr.className = "sel";
    const rs = susDe(L.d);
    const bs = rs ? ` <span class="suspecte" title="${TH("pauses.suspecte_aide", { r: rs })}">${TH("pauses.suspecte")}</span>` : "";
    const num = L.v ? `<td class="num" data-i="${L.iv}">${L.iv + 1}${L.d ? "" : ` <span class='ko'>${TH("pauses.ajoutee")}</span>`}${bs}</td>`
                    : `<td class="muted">${TH("pauses.detecteur_seul")}${bs}</td>`;
    // pub déjà entendue dans la pause (votre version, sinon celle du détecteur)
    const p = L.v || L.d, interieure = p[0] > 0 && p[1] < etat.r.n_images - 2;
    const sec = pubSec(p[0], p[1]), dur = t_de(p[1] + 1) - t_de(p[0]);
    const pub = !(etat.r.pubs_info || {}).n ? "<td class='muted'>—</td>"
      : `<td class="${interieure && sec < 1 ? "ko" : "muted"}" title="${TH("pauses.pub_aide")}${interieure && sec < 1 ? " " + TH("pauses.pub_rien") : ""}">${interieure && sec < 1 ? "⚠ " : ""}${TH("pauses.pub_sur", { s: Math.round(sec), d: Math.round(dur) })}</td>`;
    tr.innerHTML = num + cel(L.v ? L.v[0] : null) + ecart(L.v ? L.v[0] : null, L.d ? L.d[0] : null, "debut") +
                         cel(L.v ? L.v[1] : null) + ecart(L.v ? L.v[1] : null, L.d ? L.d[1] : null, "fin") + pub;
    tb.appendChild(tr);
  }
  tb.querySelectorAll("td.t").forEach((td) => td.onclick = () => aller(+td.dataset.n));
  tb.querySelectorAll("td.num").forEach((td) => td.onclick = () => aller(etat.ed[+td.dataset.i][0]));
}

// ------------------------------------------------------------ bande
function aller(n) {
  const r = etat.r;
  etat.centre = Math.max(0, Math.min(r.n_images - 1, Math.round(n)));
  history.replaceState(null, "", `#nom=${encodeURIComponent(r.nom)}&n=${etat.centre}`);
  etat.choisie = null;
  selAuto();
  dessinerLigne(); remplirPauses();
  afficherBande();
  afficherDecision();
}
// Image visée par la ligne de décision : l'image cliquée, sinon le centre
const cible = () => (etat.choisie !== null ? etat.choisie : etat.centre);
// Pause concernée : celle qui contient l'image visée, sinon la plus proche
function selAuto() {
  if (etat.mode && etat.mode.type === "nouvelle") return;
  const n = cible();
  let i = etat.ed.findIndex(([a, b]) => n >= a && n <= b);
  if (i < 0 && etat.ed.length) {
    let best = Infinity;
    etat.ed.forEach(([a, b], k) => { const dd = Math.min(Math.abs(n - a), Math.abs(n - b)); if (dd < best) { best = dd; i = k; } });
  }
  etat.sel = i;
}
function etiquettes(n) {
  const out = [];
  // Glossaire § 6 : un mot et une flèche vers l'intérieur de la pause ; la
  // couleur dit qui a posé la limite (légende au-dessus de la bande)
  const deb = (x) => "▶ " + x, fin = (x) => x + " ◀";
  for (const f of etat.fr) if (f.n === n) {
    const mot = echap(T(f.type === "debut" ? "bande.debut" : "bande.fin"));
    out.push(`<b class="${f.src === "val" ? "v" : "d"}">${f.type === "debut" ? deb(mot) : fin(mot)}${f.src === "det" ? pastilleConf(f.n, f.type) : ""}</b>`);
  }
  for (const m of (etat.vue === "marques" ? etat.marques : [])) {
    const nom = echap(T("marque." + m.type, null, LIB[m.type]).toLowerCase());
    if (m.debut === n) out.push(`<b class="m">${m.fin !== undefined && m.fin !== m.debut ? deb(nom) : nom}</b>`);
    if (m.fin === n && m.fin !== m.debut) out.push(`<b class="m">${fin(nom)}</b>`);
  }
  if (etat.mode && etat.mode.a === n) out.push(`<b class="m">${deb(echap(T("bande.en_attente")))}</b>`);
  return out.join("");
}
async function afficherBande() {
  const r = etat.r, nb = etat.nb, jeton = ++etat.jeton;
  const debut = Math.max(0, etat.centre - Math.floor(nb / 2));
  const fin = Math.min(r.n_images - 1, debut + nb - 1);
  $("#position").textContent = T("bande.position", { n: etat.centre, t: fmt(t_de(etat.centre)) });
  const bd = $("#bande"); bd.style.setProperty("--n", nb);
  const anciens = {};
  bd.querySelectorAll(".img").forEach((d) => { const s = d.querySelector("img").getAttribute("src"); if (s) anciens[d.dataset.n] = s; });
  bd.innerHTML = "";
  for (let n = debut; n <= fin; n++) {
    const d = document.createElement("div");
    d.className = "img" + (anciens[n] ? "" : " chargement") + (n === etat.centre ? " centre" : "") + (n === etat.choisie ? " choisie" : "");
    d.dataset.n = n;
    d.innerHTML = `<img alt=""${anciens[n] ? ` src="${anciens[n]}"` : ""}>
      <div class="bandes"><span class="${dans(n, etat.det) ? "d" : ""}" title="${echap(T("bande.detecteur"))}"></span>
      <span class="${dans(n, etat.ed) ? "v" : ""}" title="${echap(T("bande.votre_version"))}"></span></div>
      <div class="num">${n}</div><div class="muted">${fmt(t_de(n))}</div>
      <div class="marque">${etiquettes(n)}</div>`;
    d.onclick = () => choisirImage(n, d.querySelector("img").src);
    bd.appendChild(d);
  }
  $("#etat-bande").textContent = T("bande.extraction");
  $("#etat-bande").classList.remove("erreur");
  try {
    const imgs = await api(`/api/bande?nom=${encodeURIComponent(r.nom)}&debut=${debut}&fin=${fin}`);
    if (jeton !== etat.jeton) return;
    for (const im of imgs) {
      const d = bd.querySelector(`[data-n="${im.n}"]`);
      if (!d) continue;
      d.querySelector("img").src = im.url;
      d.classList.remove("chargement");
      if (im.n === etat.choisie) $("#grand").src = im.url;
    }
    $("#etat-bande").textContent = "";
    precharger(jeton);
  } catch (ex) {
    if (jeton !== etat.jeton) return;
    $("#etat-bande").textContent = T("bande.indisponible", { e: ex.message }) + " ";
    $("#etat-bande").classList.add("erreur");
    const b = document.createElement("button");
    b.className = "btn-reparer"; b.textContent = T("bande.reparer"); b.onclick = () => reparerUI(r.nom);
    $("#etat-bande").appendChild(b);
  }
}
async function precharger(jeton) {
  const r = etat.r, nb = etat.nb;
  for (const s of [1, -1, 3, -3, 10, -10]) {
    await new Promise((ok) => setTimeout(ok, 150));
    if (jeton !== etat.jeton) return;
    const c = etat.centre + Math.round(s * r.fps), debut = Math.max(0, c - Math.floor(nb / 2));
    if (c < 0 || c >= r.n_images) continue;
    try { await api(`/api/bande?nom=${encodeURIComponent(r.nom)}&debut=${debut}&fin=${debut + nb - 1}`); } catch (e) { /* sans gravité */ }
  }
}

// ------------------------------------------------------------ image choisie et actions
function choisirImage(n, src) {
  etat.choisie = n;
  selAuto();
  document.querySelectorAll("#bande .img").forEach((d) => d.classList.toggle("choisie", +d.dataset.n === n));
  agrandir(n, src);
  dessinerLigne(); remplirPauses(); afficherDecision();
}
function agrandir(n, src) {
  finCadrage();
  if (n === null) {
    $("#grand").removeAttribute("src"); $("#titre-grand").textContent = T("image.titre");
    $("#legende-grand").textContent = T("image.aide");
    return;
  }
  if (src) $("#grand").src = src;
  $("#titre-grand").textContent = T("image.numero", { n, t: fmt(t_de(n)) });
  $("#legende-grand").textContent = [T(dans(n, etat.det) ? "agrandir.det_pause" : "agrandir.det_prog"),
    T(dans(n, etat.ed) ? "agrandir.vous_pause" : "agrandir.vous_prog")].join(" · ");
}
function bouton(txt, fn, actif = true, touche = "") {
  const b = document.createElement("button"); b.textContent = txt; b.disabled = !actif;
  if (touche) b.insertAdjacentHTML("beforeend", `<kbd>${touche}</kbd>`);
  b.onclick = () => { try { const r = fn(); if (r && r.catch) r.catch((e) => message(e.message, true)); } catch (e) { message(e.message, true); } };
  return b;
}
const html = (s) => { const d = document.createElement("span"); d.innerHTML = s; return d; };
function annulerMode() { etat.mode = null; finCadrage(); majTout(); afficherBande(); }
// Ligne de décision sous la navigation : elle agit sur l'image visée
// (cliquée, sinon le centre de la bande) ; son contenu dépend du mode.
function afficherDecision() {
  const D = $("#decision"); D.innerHTML = "";
  if (!etat.r) return;
  const n = cible();
  const centre = etat.choisie === null ? ` <span class='muted'>${TH("decision.centre")}</span>` : "";
  const ici = `<span class="quoi">${TH("decision.image")} <b>${n}</b> · ${fmt(t_de(n))}${centre}</span>`;
  if (etat.vue === "pauses") {
    if (etat.mode && etat.mode.type === "nouvelle") {
      D.append(html(`<span class="attente">${TH("decision.nouvelle", { n: etat.mode.a })}</span>`), html(ici),
        bouton(T("decision.nouvelle_fin"), () => finNouvelle(n), n >= etat.mode.a, "]"),
        bouton(T("decision.annuler_ajout"), annulerMode, true, T("touche.echap")));
      return;
    }
    const p = etat.ed[etat.sel], dedans = dans(n, etat.ed);
    D.append(html(ici), html(p ? `<span class="quoi">${dedans ? TH("decision.dans") : TH("decision.proche")} <b>${T("decision.pause_numero", { n: etat.sel + 1 })}</b></span>`
                               : `<span class="quoi muted">${TH("decision.aucune")}</span>`),
      bouton(T("decision.debut_bouton"), () => modifier("debut", n), !!p, "["),
      bouton(T("decision.fin_bouton"), () => modifier("fin", n), !!p, "]"),
      bouton(T("decision.nouvelle_bouton"), () => { etat.mode = { type: "nouvelle", a: n }; majTout(); afficherBande(); }, !dedans),
      bouton(T("decision.supprimer_bouton"), supprimerPause, !!p));
    const rc = texteRegle(etat.r.emission, true);
    if (rc) D.append(html(`<span class="regle" title="${TH("decision.regle_titre")}">📏 ${echap(rc)}</span>`));
    return;
  }
  // Mode marques
  if (etat.cadrage) {
    D.append(html(`<span class="attente">${TH("decision.cadrage_aide")}</span>`),
      bouton(T("decision.enregistrer_logo"), enregistrerLogo), bouton(T("commun.annuler"), annulerMode, true, T("touche.echap")));
    return;
  }
  if (etat.mode && etat.mode.type === "plage") {
    const g = etat.mode.genre;
    D.append(html(`<span class="attente">${TH("decision.plage_debut", { g: T("marque.du_" + g), n: etat.mode.a })}</span>`), html(ici),
      bouton(T("marque.fin_" + g) + " " + T("decision.derniere_image"), () => finPlage(n), n >= etat.mode.a, "]"),
      bouton(T("commun.annuler"), annulerMode, true, T("touche.echap")));
    return;
  }
  D.append(html(ici));
  for (const g of Object.keys(GENRES))
    D.append(bouton(T("marque.debut_" + g), () => { etat.mode = { type: "plage", genre: g, a: n }; majTout(); afficherBande(); }));
  D.append(bouton(T("decision.encadrer_logo"), () => debutCadrage(n)), bouton(T("decision.note"), () => ajouterNote(n)));
}

// ------------------------------------------------------------ édition des pauses
function memo() { etat.histo.push(JSON.stringify(etat.ed)); if (etat.histo.length > 200) etat.histo.shift(); }
function modifier(cote, n) {
  const i = etat.sel, p = etat.ed[i], prec = etat.ed[i - 1], suiv = etat.ed[i + 1];
  if (cote === "debut") {
    if (n > p[1]) throw new Error(T("erreur.debut_apres_fin"));
    if (prec && n <= prec[1]) throw new Error(T("erreur.chevauchement_numero", { n: i }));
  } else {
    if (n < p[0]) throw new Error(T("erreur.fin_avant_debut"));
    if (suiv && n >= suiv[0]) throw new Error(T("erreur.chevauchement_numero", { n: i + 2 }));
  }
  memo(); p[cote === "debut" ? 0 : 1] = n; message("");
  majTout(); afficherBande(); afficherDecision();
}
function finNouvelle(n) {
  const a = etat.mode.a, b = n;
  if (etat.ed.some(([x, y]) => Math.min(b, y) >= Math.max(a, x))) throw new Error(T("erreur.chevauchement"));
  memo(); etat.ed.push([a, b]); etat.ed.sort((x, y) => x[0] - y[0]);
  etat.sel = etat.ed.findIndex((p) => p[0] === a); etat.mode = null;
  if ((b - a + 1) / etat.r.fps < 5) message(TH("pause.courte"), true); else message("");
  majTout(); afficherBande(); afficherDecision();
}
function supprimerPause() {
  const p = etat.ed[etat.sel];
  if (!confirm(T("confirmer.supprimer_pause", { n: etat.sel + 1, a: fmt(t_de(p[0])), b: fmt(t_de(p[1])) }))) return;
  memo(); etat.ed.splice(etat.sel, 1); etat.sel = Math.min(etat.sel, etat.ed.length - 1);
  majTout(); afficherBande(); afficherDecision();
}
function annuler() {
  if (!etat.histo.length) return;
  etat.ed = JSON.parse(etat.histo.pop()); etat.sel = Math.min(etat.sel, etat.ed.length - 1);
  majTout(); afficherBande(); afficherDecision();
}
async function enregistrer(sansQuestion) {
  if (!etat.r || etat.vue !== "pauses") return false;
  const courtes = etat.ed.filter(([a, b]) => (b - a + 1) / etat.r.fps < 5).length;
  let q = T("confirmer.enregistrer") + "\n\n" + T("confirmer.nb_pauses", { n: etat.ed.length });
  if (courtes) q += "\n\n" + T("confirmer.pauses_courtes", { n: courtes });
  if (etat.r.valides.length && etat.r.source_valides === "VideoReDo")
    q += "\n\n" + T("confirmer.remplace_videoredo");
  if (sansQuestion !== true && !confirm(q)) return false;
  try {
    const res = await api("/api/enregistrer", { nom: etat.r.nom, pauses: etat.ed });
    const n = etat.centre;
    await ouvrir(etat.r.nom, n);
    message(T("enregistrer.ok", { n: res.pauses }) +
      (res.sauvegardes.length ? "<br>" + T("enregistrer.sauvegardes", { l: res.sauvegardes.map((s) => `<code>${echap(s)}</code>`).join(", ") }) : "") +
      (res.archive ? "<br>" + T("enregistrer.archive") : ""));
    return true;
  } catch (e) { message(TH("enregistrer.refuse", { e: e.message }), true); return false; }
}

// ------------------------------------------------------------ valider
const fmtScore = (s) => (s && s.limites) ? `${s.exactes}/${s.limites} (${Math.round(100 * s.exactes / s.limites)} %)` : "—";
// Fenêtre de validation : ce qui va se passer, et le format de l'émission
// (régulière : même format à chaque épisode, gabarit appris ; unique : film,
// émission spéciale, format variable). Rend {format, special, copie} ou null.
// Copie faite par le détecteur avant la validation (coupure.py), sans pubs ou
// à chapitres : refaire avec les pauses validées, effacer ou garder ; le
// dernier choix est retenu par le navigateur, à part pour chaque sorte de copie.
const COPIE_CHOIX = { refaire: "Refaire", effacer: "Effacer", garder: "Garder" };
const cleChoixCopie = (chap) => chap ? "chapitresChoix" : "copieChoix";
function choixCopieRetenu(chap) {
  try { const v = localStorage.getItem(cleChoixCopie(chap)); return COPIE_CHOIX[v] ? v : "refaire"; } catch (e) { return "refaire"; }
}
async function demanderValidation() {
  let copie = null;
  try { copie = (await api("/api/copie?nom=" + encodeURIComponent(etat.r.nom))).copie; } catch (e) { /* ancien serveur */ }
  // déjà faite avec les pauses enregistrées et rien de modifié : pas de question
  const chap = copie && copie.mode === "chapitre";
  const aJour = copie && copie.a_jour && !sale();
  const demanderCopie = copie && !copie.en_file && !aJour;
  const pc = chap ? "chapitres.choix." : "copie.choix.";   // aides propres à chaque sorte de copie
  return new Promise((ok) => {
    const em = etat.r.emission || {};
    const serie = em.groupe && em.groupe !== "films";
    // règle de validation d'une émission régulière : où vont ses bumpers et son
    // générique d'ouverture (demandée seulement si un générique a été marqué)
    const rg = em.regle || {};
    const avecGen = !!(em.generique_identifie || rg.generique);
    const fond = document.createElement("div");
    fond.className = "fenetre-fond";
    fond.innerHTML = `<div class="fenetre" role="dialog" aria-modal="true">
      <h2>${T("valider.titre", { n: echap(etat.r.nom) })}</h2>
      <ol class="petit">${sale() ? `<li>${TH("valider.etape_enregistrer")}</li>` : ""}
        <li>${T("valider.etape_integrer", { c: echap(etat.r.chaine) })}</li></ol>
      ${serie ? `<fieldset><legend>${T("valider.legend_emission", { e: echap(em.groupe) })}</legend>
        <label><input type="radio" name="vf-format" value="reguliere"${em.format === "reguliere" ? " checked" : ""}>
          <b>${TH("valider.reguliere_titre")}</b>${TH("valider.reguliere_aide")}</label>
        <label><input type="radio" name="vf-format" value="unique"${em.format !== "reguliere" ? " checked" : ""}>
          <b>${TH("valider.unique_titre")}</b>${TH("valider.unique_aide")}</label>
        <p class="muted petit">${TH(em.origine === "vous" ? "valider.origine_vous" : "valider.origine_emby")}
          ${em.gabarit ? " " + T("valider.gabarit", { n: em.gabarit.episodes, a: Math.round(em.gabarit.pause_min), b: Math.round(em.gabarit.pause_max) }) : ""}</p>
        <label id="vf-special-l"><input type="checkbox" id="vf-special"${em.special ? " checked" : ""}>
          ${TH("valider.special_1")} <b>${TH("valider.special")}</b>${TH("valider.special_2")}</label>
      </fieldset>
      <fieldset id="vf-regle"><legend>${TH("valider.regle_legend")}</legend>
        <p class="muted petit">${rg.bumpers ? T("valider.regle_deja", { d: echap(rg.regle_date || "?") }) : TH("valider.regle_aide")}</p>
        <p class="petit"><b>${TH("regle.bumpers")}</b> :
          ${["pause", "emission", "aucun"].map((v) => `<label class="enligne"><input type="radio" name="vf-bumpers" value="${v}"${rg.bumpers === v ? " checked" : ""}> ${TH("regle.bumpers." + v)}</label>`).join(" ")}</p>
        ${avecGen ? `<p class="petit"><b>${TH("regle.generique")}</b> :
          ${["emission", "pause"].map((v) => `<label class="enligne"><input type="radio" name="vf-generique" value="${v}"${rg.generique === v ? " checked" : ""}> ${TH("regle.generique." + v)}</label>`).join(" ")}</p>` : ""}
        <p id="vf-regle-manque" class="ko petit" hidden>${TH("valider.regle_manque")}</p>
      </fieldset>` : `<p class="muted petit">${TH(em.groupe === "films" ? "valider.film_unique" : "valider.non_serie")}</p>`}
      ${demanderCopie ? `<fieldset><legend>${TH(chap ? "valider.chapitres_legend" : "valider.copie_legend")}</legend>
        <p class="muted petit">${T("valider.copie_faite", { f: echap(copie.fichier.split(/[\\/]/).pop()), d: echap(copie.date || "?") })}
          ${TH(copie.source && copie.source.startsWith("projet") ? "valider.copie_projet" : "valider.copie_edl")}${copie.pauses != null ? " " + T("valider.copie_coupees", { n: copie.pauses }) : ""}.
          ${TH("valider.copie_differente")}</p>
        <label><input type="radio" name="vf-copie" value="refaire"> <b>${TH("copie.choix.refaire")}</b>${TH(pc + "refaire_aide")}</label>
        <label><input type="radio" name="vf-copie" value="effacer"> <b>${TH("copie.choix.effacer")}</b>${TH("copie.choix.effacer_aide")}</label>
        <label><input type="radio" name="vf-copie" value="garder"> <b>${TH("copie.choix.garder")}</b>${TH(pc + "garder_aide")}</label>
      </fieldset>` : copie && copie.en_file ? `<p class="muted petit">${chap
          ? T("valider.chapitres_en_file", { f: echap(copie.fichier.split(/[\\/]/).pop()) })
          : TH("valider.copie_en_file")}</p>` : ""}
      <p class="muted petit">${TH("valider.apres")}</p>
      <div class="boutons"><button id="vf-ok" class="principal">${TH("bouton.valider")}</button><button id="vf-non">${TH("commun.annuler")}</button></div>
    </div>`;
    document.body.appendChild(fond);
    const sp = fond.querySelector("#vf-special-l");
    const rgf = fond.querySelector("#vf-regle");
    const majSpecial = () => { const reg = fond.querySelector('input[name="vf-format"]:checked')?.value === "reguliere";
      if (sp) sp.hidden = !reg; if (rgf) rgf.hidden = !reg; };
    fond.querySelectorAll('input[name="vf-format"]').forEach((x) => { x.onchange = majSpecial; });
    majSpecial();
    if (demanderCopie) fond.querySelector(`input[name="vf-copie"][value="${choixCopieRetenu(chap)}"]`).checked = true;
    const fin = (v) => { fond.remove(); document.removeEventListener("keydown", touche, true); ok(v); };
    // les raccourcis de la page (flèches, [, ]…) ne doivent pas agir sous la fenêtre
    const touche = (e) => { e.stopPropagation(); if (e.key === "Escape") fin(null); };
    document.addEventListener("keydown", touche, true);
    fond.querySelector("#vf-non").onclick = () => fin(null);
    fond.querySelector("#vf-ok").onclick = () => {
      const f = fond.querySelector('input[name="vf-format"]:checked');
      const reg = f && f.value === "reguliere";
      const rb = fond.querySelector('input[name="vf-bumpers"]:checked');
      const rgen = fond.querySelector('input[name="vf-generique"]:checked');
      // émission régulière : la règle doit être choisie (une fois pour toutes)
      if (serie && reg && (!rb || (avecGen && !rgen))) {
        const m = fond.querySelector("#vf-regle-manque"); m.hidden = false; m.scrollIntoView({ block: "center" }); return; }
      const c = fond.querySelector('input[name="vf-copie"]:checked');
      if (c) { try { localStorage.setItem(cleChoixCopie(chap), c.value); } catch (e) { /* stockage indisponible */ } }
      fin({ format: serie && f ? f.value : null, special: serie ? (reg && fond.querySelector("#vf-special").checked) : null,
            copie: c ? c.value : null,
            bumpers: serie && reg && rb ? rb.value : null, generique: serie && reg && rgen ? rgen.value : null });
    };
    fond.querySelector("#vf-ok").focus({ preventScroll: true });
  });
}
async function valider() {
  if (!etat.r || etat.vue !== "pauses") return;
  const choix = await demanderValidation();
  if (!choix) return;
  if (sale() && !(await enregistrer(true))) return;
  const nom = etat.r.nom, n = etat.centre;
  document.body.classList.add("occupe");
  message(TH("valider.integration"));
  try {
    const r = await api("/api/valider", { nom, format: choix.format, special: choix.special, copie: choix.copie,
                                          bumpers: choix.bumpers, generique: choix.generique });
    await ouvrir(nom, n);
    message(`<b>${TH("valider.integre")}</b> ${T("valider.fait_detecteur", { x: r.detecteur.exactes, y: r.detecteur.limites })}` +
      (r.detecteur.manquees || r.detecteur.en_trop ? " " + T("valider.fait_manquees", { m: r.detecteur.manquees, t: r.detecteur.en_trop }) : "") +
      (r.comskip ? ` ; Comskip ${r.comskip.exactes}/${r.comskip.limites}` : "") +
      "." + (r.corrections ? `<br>${TH("valider.corrections", { a: r.corrections.avec, s: r.corrections.sans })}` : "") +
      `<br>${texteRecalcul(r)}` + texteCopie(r.copie) +
      `<br>${T("valider.fait_apres")}` +
      (r.detecteur.exactes < r.detecteur.limites || r.detecteur.manquees || r.detecteur.en_trop
        ? ` <button class="pc-expliquer">${TH("bouton.expliquer")}</button>` : ""));
    const bx = document.querySelector("#message .pc-expliquer");
    if (bx) bx.onclick = () => pcLancer("expliquer", nom);
  } catch (e) { message(TH("valider.refuse", { e: e.message }), true); }
  finally { document.body.classList.remove("occupe"); }
}

// ------------------------------------------------------------ recalcul différé
const heure = (t) => T.heure(t);
function texteRecalcul(r) {
  suivreRecalcul(true);
  return r.echeance ? TH("recalcul.prevu_vers", { c: r.chaine, h: heure(r.echeance) }) : TH("recalcul.prevu", { c: r.chaine });
}
function texteCopie(c) {
  if (!c) return "";
  const t = { "en file": TH("copie.en_file"),
              "effacée": c.vers ? TH("copie.effacee_vers", { v: c.vers }) : TH("copie.effacee"),
              "gardée": TH("copie.gardee"), "à jour": TH("copie.a_jour") }[c.etat]
    || TH("copie.etat." + c.etat, null, "⚠ " + c.etat);
  return "<br>" + TH(c.mode === "chapitre" ? "chapitres.resultat" : "copie.resultat", { r: "" }) + t + (c.etat === "refus" || c.etat === "rien" ? " · " + TH("copie.raison." + (c.raison || "inconnue"), null, echap(c.raison || "")) : "");
}
// Copies sans pub à refaire (coupure.py) : affichées avec le recalcul
function morceauxCopies(e) {
  const m = [];
  // préfixe des textes : copie sans pub ou copie à chapitres
  const pre = (mode) => mode === "chapitre" ? "chapitres.bandeau." : "copie.bandeau.";
  if (e.en_cours) m.push(T(pre(e.mode_en_cours) + "en_cours", { n: e.en_cours }));
  const att = (e.attente || []).filter((a) => a.nom !== e.en_cours);
  const nChap = att.filter((a) => a.mode === "chapitre").length;
  if (att.length - nChap) m.push(T("copie.bandeau.attente", { n: att.length - nChap }));
  if (nChap) m.push(T("chapitres.bandeau.attente", { n: nChap }));
  if (!m.length) {
    for (const x of e.resultats) {
      const p = pre(x.mode);
      m.push(x.etat === "fait" ? T(p + "faite", { n: x.nom, h: heure(x.fin) })
        : x.etat === "rien" ? T(p + "rien", { n: x.nom, r: x.raison })
        : T(p + "probleme", { n: x.nom, e: T("copie.etat." + x.etat, null, x.etat) }) + (x.fichier ? " (" + x.fichier + ")" : x.raison ? " (" + x.raison + ")" : ""));
    }
  }
  return m;
}
let minuterieRecalcul = null;
async function suivreRecalcul(tout_de_suite) {
  clearTimeout(minuterieRecalcul);
  let prochain = 30000;
  try {
    const e = await api("/api/recalcul");
    const s = $("#recalcul"), morceaux = [];
    if (e.en_cours) { morceaux.push(T("recalcul.en_cours", { c: e.en_cours })); prochain = 5000; }
    const attend = e.attente.filter((a) => a.chaine !== e.en_cours);
    if (attend.length) morceaux.push("⏳ " + attend.map((a) => T("recalcul.attente", { c: a.chaine, h: heure(a.echeance) })).join(", "));
    if (!morceaux.length) {
      for (const x of e.resultats) morceaux.push(x.erreur ? T("recalcul.impossible", { c: x.chaine })
        : T("recalcul.fait", { c: x.chaine, a: fmtScore(x.avant), p: fmtScore(x.apres), h: heure(x.fin) }));
    }
    try {
      const c = await api("/api/copies");
      const mc = morceauxCopies(c);
      if (c.en_cours || c.attente.length) prochain = Math.min(prochain, 15000);
      morceaux.push(...mc);
    } catch (err) { /* ancien serveur */ }
    if (testEnCours()) { morceaux.push(T("test.banniere", { e: testCand.nom || "", x: T("test.etape." + (testCand.etape || "attente"), null, testCand.etape || "") })); prochain = Math.min(prochain, 10000); }
    s.hidden = !morceaux.length;
    s.textContent = morceaux.join(" · ");
    if (attend.length && !e.en_cours) {
      s.append(bouton(T("recalcul.maintenant"), async () => { await api("/api/recalcul/maintenant", {}); suivreRecalcul(true); }));
      prochain = 15000;
    }
    if (tout_de_suite) prochain = Math.min(prochain, 3000);
  } catch (e) { /* ancien serveur ou arrêté */ }
  minuterieRecalcul = setTimeout(suivreRecalcul, prochain);
}
setTimeout(suivreRecalcul, 500);

// ------------------------------------------------------------ options
// Fonctions désactivées par la configuration : leurs boutons sont masqués.
let options = { a_effacer: "" };
api("/api/options").then((o) => {
  options = o;
  document.body.classList.toggle("sans-videoredo", !o.videoredo);
  document.body.classList.toggle("sans-assistant", !o.assistant);
  if (o.auth) {
    const b = $("#deconnexion");
    b.hidden = false;
    b.title = T("entete.connecte", { u: o.utilisateur });
    b.onclick = async () => { try { await fetch("/deconnexion", { method: "POST", body: "{}" }); } catch (e) {} location.href = "/connexion"; };
  }
}).catch(() => {});

// ------------------------------------------------------------ exporter
const echap = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
// Texte traduit, échappé pour être inséré dans du HTML
const TH = (cle, params, secours) => echap(T(cle, params, secours));
// Nom d'un point de jonction (le serveur l'écrit en français : « début », « coupe N », « fin »)
const nomPoint = (p) => p === "début" ? T("export.point.debut")
  : p === "fin" ? T("export.point.fin")
  : /^coupe \d+$/.test(p) ? T("export.point.coupe", { n: p.slice(6) }) : p;
const mo = (o) => `${(o / 1048576).toLocaleString(T.locale, { maximumFractionDigits: 0 })} ${T("unite.mo")}`;
const estFfmpeg = (x) => x === "ffmpeg" || String(x).startsWith("ffmpeg:");
const optionProfil = (x, choisi, defaut) => `<option value="${echap(x)}"${x === choisi ? " selected" : ""}>` +
  `${x === "ffmpeg" ? TH("export.profil_convertir") : estFfmpeg(x) ? "ffmpeg : " + echap(x.slice(7)) + " " + TH("export.profil_h264") +
    (x === defaut ? " — " + TH("export.profil_defaut") : "") : echap(x)}</option>`;
async function exporterUI() {
  if (!etat.r || etat.vue !== "pauses") return;
  if (sale()) {
    if (!confirm(T("export.enregistrer_d_abord"))) return;
    if (!(await enregistrer(true))) return;
  }
  const P = $("#panneau-export"), nom = etat.r.nom;
  P.hidden = false; P.innerHTML = `<p class='muted'>${TH("commun.preparation")}</p>`;
  try {
    const t = await api("/api/export/etat?nom=" + encodeURIComponent(nom));
    if (t.etat === "en cours") return suivreExport(nom);
    const p = await api("/api/export/proposition?nom=" + encodeURIComponent(nom));
    const avis = [];
    if (!p.valide) avis.push(["", TH("export.avis.non_valide")]);
    if (p.videoredo_ouvert) avis.push(["", TH("export.avis.videoredo_ouvert")]);
    if (!p.integre) avis.push(["", T("export.avis.non_integre", { bouton: T("bouton.valider") })]);
    if (p.exclue) avis.push(["info", TH("export.avis.exclue")]);
    if (p.a_verifier) avis.push(["", TH("export.avis.a_verifier") + ` <code>${echap(p.a_verifier)}</code>.
      <button id="exp-regarder-av">${TH("bouton.regarder")}</button>` + TH("export.avis.a_verifier_puis") +
      `<button id="exp-deplacer-av">${TH("bouton.deplacer")}</button>`]);
    P.innerHTML = `<h2>${TH("export.titre")} <span class="muted petit">${TH("export.sous_titre")}</span>
        <button class="x" title="${TH("commun.fermer")}">✕</button></h2>
      <div class="ligne"><label>${TH("export.bibliotheque")}</label><select id="exp-biblio">${(p.bibliotheques || []).map((b, i) =>
          `<option value="${i}"${i === p.choix ? " selected" : ""}>${echap(b.nom)} — ${echap(b.dossier)}${
            b.disponible ? "" : " (" + TH("export.introuvable") + ")"}${b.bon_type ? "" : b.type === "films" ? " (" + TH("emby.type.films") + ")" : " (" + TH("emby.type.series") + ")"}</option>`).join("")}
          <option value="autre"${(p.bibliotheques || []).length ? "" : " selected"}>${TH("export.autre_destination")}</option></select>
        <span class="muted petit">${TH(p.genre === "films" ? "export.genre_film" : "export.genre_serie")} · ${TH("export.chemin_emby")} : <code>${echap((p.relatif || []).slice(0, -1).join(" › ") || "—")}</code></span></div>
      <div class="ligne"><label>${TH("export.destination")}</label><input type="text" id="exp-dest" value="${echap(p.destination)}" spellcheck="false"></div>
      <div id="exp-verif"></div>
      <div class="ligne"><label>${TH("export.profil")}</label><select id="exp-profil">${optionProfil(p.profil, p.profil, p.profil_ffmpeg)}</select>
        <button id="exp-profils" class="ghost" title="${TH("export.profils_titre")}">${TH("export.profils_bouton")}</button>
        <span class="muted petit">${options.videoredo === false ? TH("export.aide_ffmpeg")
          : TH("export.aide_videoredo")}</span></div>
      ${avis.map(([c, a]) => `<div class="avis ${c}">${a}</div>`).join("")}
      <div class="ligne"><button id="exp-go" class="principal" ${p.valide && (!p.videoredo_ouvert || estFfmpeg(p.profil)) ? "" : "disabled"}>${TH("bouton.exporter")}</button>
        <span class="muted petit">${TH("export.original_intact")}</span></div>`;
    P.querySelector(".x").onclick = () => { P.hidden = true; };
    const bav = $("#exp-deplacer-av");
    if (bav) bav.onclick = () => deplacerUI(nom, p.a_verifier, p.destination);
    const brv = $("#exp-regarder-av");
    if (brv) brv.onclick = () => regarderUI(nom, p.a_verifier, p.destination, exporterUI);
    api("/api/export/profils").then((ls) => {
      const s = $("#exp-profil"); if (!s) return;
      s.innerHTML = ls.map((x) => optionProfil(x, p.profil, p.profil_ffmpeg)).join("");
    }).catch(() => {});
    $("#exp-profils").onclick = () => profilsUI(nom);
    // Destination revérifiée à chaque modification (disque, dossier, écriture, espace)
    let verif = p.verification, minuterie = null, tour = 0;
    const extActuelle = () => ($("#exp-dest").value.match(/\.[^.\\/]+$/) || [".mp4"])[0];
    const afficherVerif = (v) => {
      const z = $("#exp-verif"); if (!z) return;
      const l = [];
      (v.erreurs || []).forEach((e) => l.push(`<div class="avis">✗ ${echap(e)}</div>`));
      if (!v.erreurs?.length && v.dossier_existe === false)
        l.push(v.conforme ? `<div class="avis info">${TH("export.verif.nouveau_1")} <code>${echap(v.manque)}</code> ${TH("export.verif.nouveau_2")}</div>`
          : `<div class="avis">⚠ ${TH("export.verif.manque_1")} <code>${echap(v.manque)}</code> ${TH("export.verif.manque_2")}</div>`);
      if (!v.erreurs?.length && v.dans_bibliotheque === false)
        l.push(`<div class="avis info">${TH("export.verif.hors_bibliotheques")}</div>`);
      (v.avis || []).forEach((a) => l.push(`<div class="avis info">${echap(a)}</div>`));
      if (v.libre != null) l.push(`<p class="muted petit">${T("export.verif.libre", { g: T.nombre(v.libre / 1e9, 1) })}${
        v.estimation ? " · " + T("export.verif.estimation", { g: T.nombre(v.estimation / 1e9, 1) }) : ""}</p>`);
      z.innerHTML = l.join("");
    };
    const reverifier = () => {
      clearTimeout(minuterie);
      const n = ++tour;
      minuterie = setTimeout(async () => {
        try {
          const v = await api("/api/export/verifier?nom=" + encodeURIComponent(nom) + "&destination=" + encodeURIComponent($("#exp-dest").value.trim()));
          if (n === tour) { verif = v; afficherVerif(v); }
        } catch (e) { if (n === tour) $("#exp-verif").innerHTML = `<div class="avis">${echap(e.message)}</div>`; }
      }, 400);
    };
    afficherVerif(verif);
    $("#exp-dest").oninput = () => {
      const i = (p.bibliotheques || []).findIndex((b) => b.destination.replace(/\.[^.\\/]+$/, "").toLowerCase()
        === $("#exp-dest").value.trim().replace(/\.[^.\\/]+$/, "").toLowerCase());
      $("#exp-biblio").value = i >= 0 ? String(i) : "autre";
      reverifier();
    };
    $("#exp-biblio").onchange = (e) => {
      if (e.target.value === "autre") { $("#exp-dest").focus(); return; }
      const b = p.bibliotheques[+e.target.value];
      $("#exp-dest").value = b.destination.replace(/\.[^.\\/]+$/, extActuelle());
      reverifier();
    };
    $("#exp-profil").onchange = (e) => {
      const ext = estFfmpeg(e.target.value) ? null
        : { "MP4": ".mp4", "Matroska MKV": ".mkv", "Transport Stream": ".ts", "M2TS": ".m2ts" }[e.target.value];
      if (estFfmpeg(e.target.value) && !/\.(mp4|mkv)$/i.test($("#exp-dest").value)) $("#exp-dest").value = $("#exp-dest").value.replace(/\.[^.\\]+$/, ".mp4");
      $("#exp-go").disabled = !p.valide || (p.videoredo_ouvert && !estFfmpeg(e.target.value));
      if (ext) $("#exp-dest").value = $("#exp-dest").value.replace(/\.[^.\\]+$/, ext);
      reverifier();
    };
    $("#exp-go").onclick = async () => {
      const destination = $("#exp-dest").value.trim(), profil = $("#exp-profil").value;
      let v;
      try { v = await api("/api/export/verifier?nom=" + encodeURIComponent(nom) + "&destination=" + encodeURIComponent(destination)); }
      catch (e) { message(TH("export.verif.impossible", { e: e.message }), true); return; }
      afficherVerif(v);
      if (v.erreurs?.length) { message(TH("export.refuse", { e: v.erreurs.join(" ; ") }), true); return; }
      let creer_dossier = false, note = "";
      if (v.dossier_existe === false) {
        if (v.conforme) note = "\n\n" + T("export.note_nouveau_dossier", { d: v.manque });
        else {
          if (!confirm(T("confirmer.creer_dossier", { d: v.manque }))) return;
          creer_dossier = true;
        }
      }
      if (!confirm(T("confirmer.exporter", { n: nom, d: destination, p: profil, note }))) return;
      try { await api("/api/exporter", { nom, destination, profil, creer_dossier }); suivreExport(nom); }
      catch (e) { message(TH("export.refuse", { e: e.message }), true); }
    };
  } catch (e) { P.innerHTML = `<p class="erreur">${echap(e.message)}</p>`; }
}
// Profils d'encodage de ffmpeg : une modification n'est
// enregistrée (config.json) qu'après un essai réussi de ce profil tel quel.
async function profilsUI(nom) {
  const P = $("#panneau-export");
  P.hidden = false; P.innerHTML = `<p class='muted'>${TH("export.profils.lecture")}</p>`;
  let E;
  try { E = await api("/api/export/profils_ffmpeg"); }
  catch (e) { P.innerHTML = `<p class="erreur">${echap(e.message)}</p>`; return; }
  const parNom = Object.fromEntries(E.profils.map((x) => [x.nom, x]));
  P.innerHTML = `<h2>${TH("export.profils.titre")} <button class="x" title="${TH("commun.fermer")}">✕</button></h2>
    <p class="muted petit">${TH("export.profils.intro")}
      ${TH("export.profils.fichier")} <code>${echap(E.fichier)}</code></p>
    <div class="ligne"><label>${TH("export.profils.defaut")}</label><select id="pf-defaut">
      ${["auto", ...E.profils.map((x) => x.nom)].map((k) => `<option value="${echap(k)}"${k === E.defaut ? " selected" : ""}>${
        k === "auto" ? T("export.profils.auto", { r: E.retenu }) : echap(k)}</option>`).join("")}
      </select>${E.repli ? `<span class="ko petit">${echap(E.repli)}</span>` : ""}</div>
    <table class="petit"><thead><tr><th>${TH("export.profils.col.profil")}</th><th>${TH("export.profils.col.encodeur")}</th><th>${TH("export.profils.col.options")}</th><th>${TH("export.profils.col.machine")}</th><th></th></tr></thead><tbody>
      ${E.profils.map((x) => `<tr><td><b>${echap(x.nom)}</b><br><span class="muted">${echap(x.description)}</span></td>
        <td><code>${echap(x.encodeur)}</code></td><td><code>${echap(x.texte_options)}</code></td>
        <td>${x.disponible ? `<span class="ok">${TH("export.profils.demarre")}</span>` : `<span class="ko" title="${echap(x.message)}">${TH("export.profils.demarre_pas")}</span>`}
          ${x.teste ? ` · <span class="ok">${TH("export.profils.essai_reussi")}</span>` : ""}</td>
        <td><button data-modifier="${echap(x.nom)}">${TH("export.profils.modifier")}</button>
          ${x.supprimable ? `<button data-supprimer="${echap(x.nom)}" title="${TH("export.profils.supprimer")}${x.origine === "config" && ["x264", "nvenc", "qsv"].includes(x.nom) ? " " + TH("export.profils.supprimer_origine") : ""}">${TH("gestion.retirer")}</button>` : ""}</td></tr>`).join("")}
    </tbody></table>
    <h3>${TH("export.profils.nouveau")}</h3>
    <div class="ligne"><label>${TH("export.profils.champ.nom")}</label><input id="pf-nom" type="text" maxlength="30" placeholder="${echap(T("export.profils.exemple_nom"))}" spellcheck="false"></div>
    <div class="ligne"><label>${TH("export.profils.champ.encodeur")}</label><input id="pf-enc" type="text" list="pf-encs" placeholder="libx264, h264_nvenc, h264_qsv…" spellcheck="false">
      <datalist id="pf-encs"><option>libx264</option><option>h264_nvenc</option><option>h264_qsv</option><option>h264_vaapi</option><option>hevc_nvenc</option><option>h264_amf</option></datalist></div>
    <div class="ligne"><label>${TH("export.profils.champ.options")}</label><input id="pf-opts" type="text" placeholder="-preset p4 -rc constqp -qp 22" spellcheck="false"></div>
    <div class="ligne"><label>${TH("export.profils.champ.description")}</label><input id="pf-desc" type="text" maxlength="200"></div>
    <div class="ligne"><label></label><label class="petit"><input id="pf-par-defaut" type="checkbox"> ${TH("export.profils.par_defaut")}</label></div>
    <div class="ligne"><button id="pf-tester" class="principal">${TH("export.profils.tester")}</button>
      <button id="pf-enreg" disabled title="${TH("export.profils.enregistrer_titre")}">${TH("export.profils.enregistrer")}</button>
      <button id="pf-retour">${TH("export.profils.retour")}</button></div>
    <div id="pf-resultat"></div>`;
  P.querySelector(".x").onclick = () => { P.hidden = true; };
  $("#pf-retour").onclick = () => exporterUI();
  const formulaire = () => ({ encodeur: $("#pf-enc").value.trim(), options: $("#pf-opts").value.trim(), description: $("#pf-desc").value.trim() });
  const cle = (f) => JSON.stringify([f.encodeur, f.options]);
  let reussi = null;
  const majBouton = () => { $("#pf-enreg").disabled = !(reussi && reussi === cle(formulaire()) && $("#pf-nom").value.trim()); };
  ["#pf-nom", "#pf-enc", "#pf-opts", "#pf-desc"].forEach((s) => { $(s).oninput = majBouton; });
  P.querySelectorAll("[data-modifier]").forEach((b) => { b.onclick = () => {
    const x = parNom[b.dataset.modifier];
    $("#pf-nom").value = x.nom; $("#pf-enc").value = x.encodeur; $("#pf-opts").value = x.texte_options; $("#pf-desc").value = x.description;
    reussi = null; majBouton(); $("#pf-nom").focus();
  }; });
  P.querySelectorAll("[data-supprimer]").forEach((b) => { b.onclick = async () => {
    if (!confirm(T("confirmer.retirer_profil", { n: b.dataset.supprimer }))) return;
    try { await api("/api/export/profil/supprimer", { nom: b.dataset.supprimer }); profilsUI(nom); }
    catch (e) { message(TH("commun.refuse", { e: e.message }), true); }
  }; });
  $("#pf-defaut").onchange = async (e) => {
    try { await api("/api/export/profil/defaut", { nom: e.target.value }); message(TH("export.profils.defaut_fixe", { p: e.target.value })); profilsUI(nom); }
    catch (er) { message(TH("commun.refuse", { e: er.message }), true); e.target.value = E.defaut; }
  };
  $("#pf-tester").onclick = async () => {
    const f = formulaire(), R = $("#pf-resultat");
    reussi = null; majBouton();
    $("#pf-tester").disabled = true;
    R.innerHTML = `<p class="muted">${TH("export.profils.essai_1")} <code>${echap(f.encodeur)} ${echap(f.options)}</code>${TH("export.profils.essai_2")}</p>`;
    try {
      const r = await api("/api/export/profil/tester", { profil: f, nom });
      const v = r.verification || {};
      const lignes = [];
      if (r.erreur) lignes.push(`<span class="ko">${echap(r.erreur)}</span>`);
      if (r.verification) {
        lignes.push(T("export.profils.res_images", { x: v.images_exportees, y: v.images_attendues }) + " ; " +
          T("export.profils.res_jonctions", { l: (v.jonctions || []).map((j) => `${nomPoint(j.point)} ${j.ok ? "✓" : "✗"}`).join(", ") }) + " ; " +
          T("export.profils.res_differentes", { n: v.images_differentes }));
        lignes.push(T("export.profils.res_audio", { x: r.pistes_audio, y: r.pistes_audio_attendues }) + " ; " +
          T("export.profils.st_titre", { v: r.sous_titres_source ? (r.sous_titres ? T("export.profils.st_gardes") : `<b>${T("export.profils.st_perdus")}</b>`) : T("export.profils.st_aucun") }));
        lignes.push(T("export.profils.res_vitesse", { v: r.images_par_s }) + " " +
          T("export.profils.res_conversion", { n: r.images, s: r.duree_s }) + " ; " +
          T("export.profils.res_taille", { m: r.mo_par_heure }));
      }
      (r.problemes || []).forEach((x) => lignes.push(`<span class="ko">${echap(x)}</span>`));
      (r.remarques || []).forEach((x) => lignes.push(`<span class="muted">${echap(x)}</span>`));
      R.innerHTML = `<div class="avis ${r.ok ? "info" : ""}"><b>${TH(r.ok ? "export.profils.essai_ok" : "export.profils.essai_echec")}</b>
        <span class="muted petit">${TH("export.profils.essai_sur", { n: r.enregistrement || "" })}</span><br>${lignes.join("<br>")}</div>`;
      if (r.ok) { reussi = cle(f); majBouton(); }
    } catch (e) { R.innerHTML = `<p class="erreur">${echap(e.message)}</p>`; }
    $("#pf-tester").disabled = false;
  };
  $("#pf-enreg").onclick = async () => {
    const n = $("#pf-nom").value.trim();
    if (parNom[n] && !confirm(T("confirmer.remplacer_profil", { n }))) return;
    try {
      await api("/api/export/profil/enregistrer", { nom: n, profil: formulaire(), defaut: $("#pf-par-defaut").checked });
      message(TH("export.profils.enregistre", { n }));
      profilsUI(nom);
    } catch (e) { message(TH("commun.refuse", { e: e.message }), true); }
  };
}
async function suivreExport(nom) {
  const P = $("#panneau-export");
  P.hidden = false;
  for (;;) {
    let t;
    try { t = await api("/api/export/etat?nom=" + encodeURIComponent(nom)); }
    catch (e) { P.innerHTML = `<p class="erreur">${echap(e.message)}</p>`; return; }
    if (t.etat === "en cours") {
      const s = Math.round((Date.now() / 1000) - t.debut);
      P.innerHTML = `<h2>${TH("export.en_cours.titre")} <span class="muted petit">${echap(t.etape)} · ${s} s</span></h2>
        <progress max="100" value="${t.pourcent || 0}"></progress>
        <p class="muted petit">${TH("export.en_cours.vers")} <code>${echap(t.destination)}</code>. ${TH("export.en_cours.naviguer")}</p>`;
      await new Promise((ok) => setTimeout(ok, 1000));
      continue;
    }
    return afficherResultatExport(nom, t);
  }
}
function accompagnementHtml(a) {
  if (!a) return "";
  const nomF = (f) => echap(f.split(/[\\/]/).pop());
  const l = [];
  if (a.copies?.length) l.push(T("export.acc.copiees", { l: a.copies.map(nomF).join(", ") }));
  if (a.gardes?.length) l.push(T("export.acc.gardes", { l: a.gardes.map(nomF).join(", ") }));
  if (a.ecartes?.length) l.push(T("export.acc.ecartes", { l: a.ecartes.map(echap).join(", ") }));
  if (a.erreur) l.push(`<span class="ko">${TH("export.acc.erreur", { e: a.erreur })}</span>`);
  return l.length ? `<p class="muted petit">${l.join(" · ")}</p>` : "";
}
function afficherResultatExport(nom, t) {
  const P = $("#panneau-export");
  if (t.etat === "erreur") {
    P.innerHTML = `<h2>${TH("export.echoue")} <button class="x">✕</button></h2><p class="erreur">${echap(t.erreur)}</p>
      <p class="muted petit">${TH("export.original_intact_apres")}</p>`;
    P.querySelector(".x").onclick = () => { P.hidden = true; };
    return;
  }
  const v = t.verification || {};
  const lignes = (v.jonctions || []).map((j) => `<tr><td>${echap(nomPoint(j.point))}</td><td>${TH("export.jonction.image", { n: j.position })}</td>
    <td class="${j.ok ? "ok" : "ko"}">${j.ok ? (j.indecidable ? TH("export.jonction.concordant") : TH("export.jonction.identique")) : TH("export.jonction.different")}</td>
    <td class="muted">${TH("export.jonction.ecart", { e: j.ecart ?? "—" })}${j.ok && j.indecidable ? " · " + TH("export.jonction.fondu") : ""}${j.ok || j.decalage_trouve == null ? "" : " · " + TH("export.jonction.decalage", { n: (j.decalage_trouve > 0 ? "+" : "") + j.decalage_trouve })}${j.relu ? " · " + TH("export.jonction.relue", { e: j.premiere_lecture?.ecart ?? "—" }) : ""}</td></tr>`).join("");
  const ok = t.etat === "terminé";
  P.innerHTML = `<h2>${TH(ok ? (t.accepte_par_usager ? "export.accepte_par_vous" : "export.verifie") : "export.a_verifier_titre")} <button class="x">✕</button></h2>
    <p><code>${echap(t.fichier)}</code><br>
      ${mo(t.taille)} · ${fmt(t.duree_s)} · ${TH("export.res.duree", { s: t.duree_export_s })} ·
      ${TH("export.res.images", { x: v.images_exportees, y: v.images_attendues })}
      <span class="${v.images_exportees === v.images_attendues ? "ok" : "ko"}">${v.images_exportees === v.images_attendues ? "✓" : "✗"}</span></p>
    ${accompagnementHtml(t.accompagnement)}
    ${v.erreur ? `<div class="avis">${TH("export.verif.impossible_1", { e: v.erreur })} ${TH("export.verif.impossible_2", { bouton: T("bouton.regarder") })}</div>` : ""}
    ${v.ffmpeg && v.ffmpeg.profil ? `<p class="muted petit">${TH("export.res.ffmpeg", { p: v.ffmpeg.profil, e: v.ffmpeg.encodeur })}</p>` : ""}
    ${v.ffmpeg && v.ffmpeg.repli ? `<div class="avis">${echap(v.ffmpeg.repli)}</div>` : ""}
    ${v.videoredo && v.videoredo.images != null ? `<p class="muted petit">${TH("export.vrd.rapport", { n: T.nombre(v.videoredo.images) })}
      <span class="${v.videoredo.images === v.images_attendues ? "ok" : "ko"}">${v.videoredo.images === v.images_attendues ? "✓" : "✗"}</span>
      · ${TH("export.vrd.parties", { n: v.videoredo.scenes })} · ${TH("export.vrd.trames", { n: v.videoredo.trames_audio != null ? T.nombre(v.videoredo.trames_audio) : "—" })}
      · ${TH("export.vrd.debit", { n: v.videoredo.debit_mbps?.toFixed(2) })} · ${TH("export.vrd.traitement", { s: v.videoredo.traitement_s })}</p>` : ""}
    ${v.videoredo && (v.videoredo.inhabituels || []).length ? `<div class="avis"><b>${TH("export.vrd.inhabituels")}</b>
      <ul>${v.videoredo.inhabituels.map((e) => `<li>${echap(e.desc)} : ${echap(e.valeur || T("export.vrd.sans_valeur"))} <span class="muted">[${echap(e.tag)}]</span></li>`).join("")}</ul>
      ${TH("export.vrd.inhabituels_aide")}</div>` : ""}
    ${v.videoredo && (v.videoredo.elements || []).length ? `<details class="petit"><summary class="muted">${TH("export.vrd.complet")}</summary>
      <table>${v.videoredo.elements.map((e) => `<tr><td class="muted">${echap(e.desc)}</td><td>${echap(e.valeur || "—")}</td><td class="muted">${echap(e.tag)}</td></tr>`).join("")}</table></details>` : ""}
    <table>${lignes}</table>
    ${ok ? `<div class="ligne" style="margin-top:10px"><button id="exp-corbeille">${TH(options.a_effacer ? "bouton.a_effacer" : "bouton.corbeille")}</button>
      <span class="muted petit">${TH("export.corbeille.aide")}</span></div>`
      : `<p class="ko">${TH("export.av.cote")}</p>
         <div class="ligne"><button id="exp-regarder" class="principal">${TH("bouton.regarder")}</button>
           <span class="muted petit">${TH("export.regarder.aide")}</span></div>
         <div class="ligne"><button id="exp-deplacer">${TH("bouton.deplacer")}</button>
           <span class="muted petit">${TH("export.deplacer.aide")} <code>${echap(t.destination || "")}</code></span></div>
         <button class="pc-examiner">${TH("bouton.examiner")}</button>`}`;
  P.querySelector(".x").onclick = () => { P.hidden = true; };
  const bd = $("#exp-deplacer");
  if (bd) bd.onclick = () => deplacerUI(nom, t.fichier, t.destination);
  const br = $("#exp-regarder");
  if (br) br.onclick = () => regarderUI(nom, t.fichier, t.destination, () => afficherResultatExport(nom, t));
  const bx = P.querySelector(".pc-examiner");
  if (bx) bx.onclick = () => {
    const v = JSON.parse(JSON.stringify(t.verification || {}));
    if (v.videoredo) delete v.videoredo.brut;
    pcLancer("export", nom, JSON.stringify({ fichier: t.fichier, duree_s: t.duree_s, verification: v }, null, 1));
  };
  brancherCorbeille(P, nom, t.fichier);
}
// Original à la corbeille après l'export : dossier du film ; pour une série,
// « cet épisode » (dossiers vidés compris) ou « toute la série ».
function brancherCorbeille(P, nom, fichier) {
  const b = $("#exp-corbeille");
  if (!b) return;
  b.onclick = async () => {
    let p;
    try { p = await api("/api/export/proposition?nom=" + encodeURIComponent(nom)); }
    catch (e) { message(TH("corbeille.impossible", { e: e.message }), true); return; }
    const opts = p.corbeille.options;
    // remarques du serveur : des clés de traduction (avis_cles) ; ancien serveur : texte français
    const avisDe = (o) => (o.avis_cles ? o.avis_cles.map((k) => T(k)).join(" ; ") : o.avis || "");
    const zone = document.createElement("div");
    zone.className = "ligne";
    zone.innerHTML = opts.map((o, i) => `<button data-i="${i}">🗑 ${TH("corbeille.portee." + o.portee, null, o.libelle)}</button>`).join(" ") +
      ` <button data-annuler>${TH("commun.annuler")}</button>` +
      opts.filter((o) => avisDe(o)).map((o) => `<div class="muted petit">${TH("corbeille.portee." + o.portee, null, o.libelle)} : ${echap(avisDe(o))}</div>`).join("");
    if (opts.length === 1) return envoyer(opts[0]);
    b.parentElement.after(zone);
    b.disabled = true;
    zone.querySelector("[data-annuler]").onclick = () => { zone.remove(); b.disabled = false; };
    zone.querySelectorAll("[data-i]").forEach((x) => x.onclick = () => envoyer(opts[+x.dataset.i]));

    async function envoyer(o) {
      const court = (c) => c.replace(/^.*\\(?=[^\\]+\\[^\\]+$)/, "…\\");
      // Confirmation en trois blocs (glossaire) : question, valeurs avec icônes, avertissements
      let q = T(options.a_effacer ? "corbeille.question_effacer" : "corbeille.question_corbeille",
                 { d: options.a_effacer }) + "\n\n" +
        T("corbeille.portee_libelle") + T("corbeille.portee." + o.portee, null, o.libelle).toLowerCase() + "\n" +
        o.cibles.map((c) => (/\.[a-z0-9]{2,4}$/i.test(c) ? "  📄 " : "  📁 ") + court(c)).join("\n");
      if (avisDe(o)) q += `\n\n(${avisDe(o)})`;
      if (o.autres_videos.length) q += "\n\n" +
        T("corbeille.autres_videos", { liste: o.autres_videos.map((a) => "  🎬 " + a).join("\n") });
      if (!p.integre) q += "\n\n" + T("corbeille.non_integre", { bouton: T("bouton.valider") });
      q += "\n\n" + (!options.a_effacer ? T("corbeille.recuperable_corbeille")
        : options.a_effacer_jours > 0 ? T("corbeille.recuperable_jours", { n: options.a_effacer_jours })
        : T("corbeille.jamais_vide"));
      if (!confirm(q)) return;
      try {
        const r = await api("/api/original/corbeille", { nom, portee: o.portee });
        P.innerHTML = `<h2>${TH(options.a_effacer ? "corbeille.fait_effacer" : "corbeille.fait_corbeille")} <button class="x">✕</button></h2>
          <p>${r.corbeille.map(echap).join(", ")}</p>${r.restants.length ? `<p class="ko">${TH("corbeille.restants")} ${r.restants.map(echap).join(", ")}</p>` : ""}
          <p class="muted petit">${TH("corbeille.export_dans")} <code>${echap(fichier)}</code>.</p>`;
        P.querySelector(".x").onclick = () => { P.hidden = true; afficherListe(); };
      } catch (e) { message(TH("corbeille.refusee", { e: e.message }), true); }
    }
  };
}
// Validation visuelle d'un export : à chaque jonction, images de l'export
// (repérées par leur temps) sous les images de l'original qui devraient y être.
async function regarderUI(nom, fichier, destination, retour) {
  const P = $("#panneau-export");
  P.hidden = false;
  P.innerHTML = `<p class='muted'>${TH("export.regarder.lecture")}</p>`;
  let pts;
  try { pts = await api("/api/export/points?nom=" + encodeURIComponent(nom)); }
  catch (e) { P.innerHTML = `<p class="erreur">${echap(e.message)}</p>`; return; }
  const LARG = 12;
  const premier = pts.points.find((p) => p.ok === false) || pts.points[1] || pts.points[0];
  let centre = premier.position, choisi = premier.point;
  const compte = pts.images_exportees != null && pts.images_exportees !== pts.images_attendues
    ? `<div class="avis">${TH("export.regarder.compte", { x: pts.images_exportees, y: pts.images_attendues })}</div>` : "";
  const inhab = pts.videoredo_inhabituels.length
    ? `<div class="avis">${TH("export.regarder.videoredo")} ${pts.videoredo_inhabituels.map((e) => `${echap(e.desc)} ${echap(e.valeur || "")}`).join(" ; ")}</div>` : "";
  P.innerHTML = `<h2>${TH("export.regarder.titre")} <span class="muted petit">${echap(fichier)}</span> <button class="x" title="${TH("commun.fermer")}">✕</button></h2>
    ${compte}${inhab}
    <div class="rg-points">${pts.points.map((p) => `<button data-pos="${p.position}" data-pt="${echap(p.point)}"
      class="${p.ok === false ? "ko" : p.ok ? "ok" : ""}">${echap(nomPoint(p.point))}${p.ok === false ? " ✗" : p.ok ? " ✓" : ""}<br><span class="petit">${fmt(p.temps_export)}</span></button>`).join("")}</div>
    <div class="ligne"><button id="rg-moins">${T("nav.images_prec", { n: LARG })}</button><span id="rg-titre" class="muted"></span><button id="rg-plus">${T("nav.images_suiv", { n: LARG })}</button></div>
    <div id="rg-bande" class="rg-bande"><p class="muted">…</p></div>
    <p class="muted petit">${TH("export.regarder.aide_lignes")}</p>
    <div class="ligne" style="margin-top:10px">
      <button id="rg-accepter" class="principal">${TH("export.regarder.accepter")}</button>
      <button id="rg-retour">${TH("commun.retour")}</button>
      <span class="muted petit">→ <code>${echap(destination || "")}</code></span></div>`;
  P.querySelector(".x").onclick = () => { P.hidden = true; };
  $("#rg-retour").onclick = () => retour();
  $("#rg-accepter").onclick = () => deplacerUI(nom, fichier, destination);
  const charger = async () => {
    P.querySelectorAll(".rg-points button").forEach((b) => b.classList.toggle("actif", b.dataset.pt === choisi));
    const pt = pts.points.find((p) => p.point === choisi);
    const d = centre - pt.position;
    $("#rg-titre").textContent = T(d ? "export.regarder.position_delta" : "export.regarder.position",
      { p: nomPoint(choisi), d: (d > 0 ? "+" : "") + d, n: centre, t: fmt(centre / pts.fps) });
    const B = $("#rg-bande");
    B.innerHTML = `<p class='muted'>${TH("export.regarder.extraction")}</p>`;
    try {
      const r = await api(`/api/export/images?nom=${encodeURIComponent(nom)}&position=${centre}&avant=${LARG / 2}&apres=${LARG / 2}`);
      const cell = (l, k) => {
        const u = l[k];
        const cls = ["rg-img", l.coupe ? "coupe" : "", k === "export" && l.egal != null ? (l.egal ? "egal" : "diff") : ""].join(" ");
        return `<div class="${cls}" title="${k === "export" ? T(l.ecart != null ? "export.regarder.exp_ecart" : "export.regarder.exp", { n: l.position, e: l.ecart }) : T("export.regarder.orig", { n: l.n_original ?? "—" })}">
          ${u ? `<a href="${u}" target="_blank"><img src="${u}" loading="lazy"></a>` : `<div class="vide">—</div>`}
          <span>${k === "export" ? l.position : (l.n_original ?? "")}</span></div>`;
      };
      B.innerHTML = `<div class="rg-rang"><b>${TH("export.regarder.export")}</b>${r.lignes.map((l) => cell(l, "export")).join("")}</div>
        <div class="rg-rang"><b>${TH("export.regarder.original")}</b>${r.lignes.map((l) => cell(l, "original")).join("")}</div>`;
    } catch (e) { B.innerHTML = `<p class="erreur">${echap(e.message)}</p>`; }
  };
  P.querySelectorAll(".rg-points button").forEach((b) => b.onclick = () => {
    choisi = b.dataset.pt; centre = +b.dataset.pos; charger();
  });
  $("#rg-moins").onclick = () => { centre = Math.max(0, centre - LARG); charger(); };
  $("#rg-plus").onclick = () => { centre += LARG; charger(); };
  charger();
}
// Export « à vérifier » regardé et accepté par l'utilisateur : vers la bibliothèque
async function deplacerUI(nom, fichier, destination) {
  if (!confirm(T("confirmer.deplacer", { f: fichier, d: destination }))) return;
  const P = $("#panneau-export");
  try {
    const r = await api("/api/export/deplacer", { nom });
    P.hidden = false;
    P.innerHTML = `<h2>${TH("export.deplace.titre")} <button class="x">✕</button></h2>
      <p><code>${echap(r.fichier)}</code>${r.dossier_cree ? ` <span class="muted petit">(${TH("export.deplace.dossier_cree")})</span>` : ""}</p>
      ${accompagnementHtml(r.accompagnement)}
      <p class="muted petit">${TH("export.deplace.aide")}</p>
      <div class="ligne" style="margin-top:10px"><button id="exp-corbeille">${TH(options.a_effacer ? "bouton.a_effacer" : "bouton.corbeille")}</button>
        <span class="muted petit">${TH("export.corbeille.aide")}</span></div>`;
    P.querySelector(".x").onclick = () => { P.hidden = true; };
    brancherCorbeille(P, nom, r.fichier);
  } catch (e) { message(TH("export.deplace.refuse", { e: e.message }), true); }
}

// ------------------------------------------------------------ gestion
// ------------------------------------------------------------ réparer (VideoReDo QSF)
const nbf = (x) => T.nombre(x);
async function reparerUI(nom) {
  nom = typeof nom === "string" ? nom : (etat.r && etat.r.nom);
  if (!nom) return;
  if (etat.r && etat.r.nom === nom && etat.histo.length && sale() &&
      !confirm(T("reparer.confirmer_modifiees"))) return;
  const P = $("#panneau-export");
  P.hidden = false; P.innerHTML = `<p class='muted'>${TH("reparer.diagnostic")}</p>`;
  try {
    const t = await api("/api/reparer/etat?nom=" + encodeURIComponent(nom));
    if (t.etat === "en cours") return suivreReparation(nom);
    const p = await api("/api/reparer/proposition?nom=" + encodeURIComponent(nom));
    const f = p.flux, avis = [];
    const chiffres = T("reparer.chiffres", { m: nbf(p.images_mesurees), p: nbf(f.paquets) });
    // Étiquettes plutôt que phrase assemblée (glossaire) ; t.etape et le reste viennent du serveur
    const diag = p.abime
      ? `<div class="avis">${TH("reparer.abime_titre")}${f.sauts ? " — " + T("reparer.trous", { n: nbf(f.sauts), s: T.nombre(f.perdu_s) }) : ""}${f.sauts && f.reculs ? " · " : ""}${f.reculs ? T("reparer.reculs", { n: f.reculs }) : ""}.
          ${TH("reparer.abime_aide")}
          <span class="muted petit">(${chiffres})</span></div>`
      : `<div class="avis info">${TH("reparer.sain_titre")}${f.perdu_s ? ` (${T("reparer.sain_trous", { n: T.nombre(f.perdu_s) })})` : ""}.
          ${TH("reparer.sain_aide")}
          <span class="muted petit">(${chiffres})</span></div>`;
    if (p.deja_repare) {
      const d = p.deja_repare;
      const fo = d.flux_original || {}, fr = d.flux_repare || {};
      P.innerHTML = `<h2>${TH("reparer.deja.titre")} <span class="muted petit">${T("reparer.deja.le", { d: echap(d.date) })}${d.auto ? TH("reparer.deja.auto") : ""}</span>
          <button class="x" title="${TH("commun.fermer")}">✕</button></h2>
        <p>${T("reparer.deja.fichier", { a: nbf(fo.paquets), s: T.nombre(fo.perdu_s || 0), b: nbf(fr.paquets) })}
          ${TH("reparer.deja.original")} <code>${echap(d.original)}</code> <span class="muted petit">(${TH("reparer.deja.menage")})</span></p>
        ${diag}
        ${p.valide ? `<div class="avis info">${TH("reparer.deja.valide")}</div>` : ""}
        <div class="ligne"><button id="rep-revenir" ${p.valide ? "disabled" : ""}>${TH("reparer.revenir")}</button>
          <span class="muted petit">${TH(d.auto ? "reparer.revenir_aide_auto" : "reparer.revenir_aide")} ; ${TH("reparer.revenir_copie")} <code>${echap(p.originaux)}</code>.</span></div>`;
      P.querySelector(".x").onclick = () => { P.hidden = true; };
      $("#rep-revenir").onclick = () => revenirUI(nom);
      return;
    }
    if (p.valide) avis.push(["", TH("reparer.avis.valide")]);
    if (p.videoredo_ouvert) avis.push(["", TH("reparer.avis.videoredo_ouvert")]);
    const ok = !p.valide && !p.videoredo_ouvert;
    P.innerHTML = `<h2>${TH("reparer.titre")} <span class="muted petit">${TH("reparer.sous_titre")}</span>
        <button class="x" title="${TH("commun.fermer")}">✕</button></h2>
      ${diag}
      ${avis.map(([c, a]) => `<div class="avis ${c}">${a}</div>`).join("")}
      <ol class="petit">
        <li>${TH("reparer.etape_1")}</li>
        <li>${TH("reparer.etape_2")}</li>
        <li>${T("reparer.etape_3", { d: p.originaux })}</li>
        <li>${TH("reparer.etape_4")}</li>
      </ol>
      <div class="ligne"><button id="rep-go" class="principal" ${ok ? "" : "disabled"}>${TH("bouton.reparer")}</button>
        <span class="muted petit">${TH("reparer.revenir_possible")}</span></div>`;
    P.querySelector(".x").onclick = () => { P.hidden = true; };
    $("#rep-go").onclick = async () => {
      if (!confirm(T("reparer.confirmer", { n: nom, d: p.originaux }))) return;
      try { await api("/api/reparer", { nom }); suivreReparation(nom); }
      catch (e) { message(TH("reparer.refuse", { e: e.message }), true); }
    };
  } catch (e) { P.innerHTML = `<p class="erreur">${echap(e.message)}</p>`; }
}
async function suivreReparation(nom) {
  const P = $("#panneau-export");
  P.hidden = false;
  for (;;) {
    let t;
    try { t = await api("/api/reparer/etat?nom=" + encodeURIComponent(nom)); }
    catch (e) { P.innerHTML = `<p class="erreur">${echap(e.message)}</p>`; return; }
    if (t.etat === "en cours") {
      const s = Math.round((Date.now() / 1000) - t.debut);
      P.innerHTML = `<h2>${TH(t.retour ? "reparer.retour_en_cours" : "reparer.reparation_en_cours")} <span class="muted petit">${echap(t.etape)} · ${Math.floor(s / 60)} min ${s % 60} s</span></h2>
        <progress max="100" value="${t.pourcent || 0}"></progress>
        <p class="muted petit">${T("reparer.en_cours.aide", { n: nom })}</p>`;
      await new Promise((ok) => setTimeout(ok, 1000));
      continue;
    }
    if (t.etat === "erreur") {
      P.innerHTML = `<h2>${TH("reparer.echoue")} <button class="x">✕</button></h2><p class="erreur">${echap(t.erreur)}</p>
        <p class="muted petit">${t.echange ? `${TH("reparer.echoue.echange")} <code>${echap(t.original)}</code>.
          <button id="rep-revenir">${TH("reparer.revenir")}</button>` : TH("export.original_intact_apres")}</p>`;
      P.querySelector(".x").onclick = () => { P.hidden = true; };
      const b = $("#rep-revenir"); if (b) b.onclick = () => revenirUI(nom);
      return;
    }
    if (t.etat === "terminé" && t.retour) {
      etat.orig = JSON.stringify(etat.ed);
      await ouvrir(nom);
      P.hidden = false;
      P.innerHTML = `<h2>${TH("reparer.retour_fait")} <button class="x">✕</button></h2>
        <p>${TH("reparer.retour_fait_aide")}</p>`;
      P.querySelector(".x").onclick = () => { P.hidden = true; };
      return;
    }
    if (t.etat === "terminé") {
      etat.orig = JSON.stringify(etat.ed);        // ancienne version abandonnée
      await ouvrir(nom);
      const v = t.videoredo || {}, d = t.images_avant - t.images_apres;
      P.hidden = false;
      P.innerHTML = `<h2>${TH("reparer.fait.titre")} <span class="muted petit">${Math.round(t.duree_s / 60)} min</span> <button class="x">✕</button></h2>
        <p>${T("reparer.fait.images", { a: nbf(t.images_avant), b: nbf(t.images_apres), d: (d >= 0 ? "−" : "+") + nbf(Math.abs(d)) })}.
          ${TH("reparer.fait.aide")}</p>
        ${(v.inhabituels || []).filter((e) => e.valeur && !e.cache).length ? `<p class="muted petit">${TH("reparer.fait.videoredo")} ${(v.inhabituels || []).filter((e) => e.valeur && !e.cache)
          .map((e) => `${echap(e.desc)} ${echap(e.valeur)}`).join(" · ")}</p>` : ""}
        <p class="muted petit">${TH("reparer.fait.original")} <code>${echap(t.original)}</code>.
          <button id="rep-revenir">${TH("reparer.revenir")}</button></p>`;
      P.querySelector(".x").onclick = () => { P.hidden = true; };
      $("#rep-revenir").onclick = () => revenirUI(nom);
      return;
    }
    P.hidden = true; return;
  }
}
async function revenirUI(nom) {
  if (!confirm(T("reparer.confirmer_revenir", { n: nom }))) return;
  try {
    const rv = await api("/api/reparer/revenir", { nom });
    if (rv.en_cours) return suivreReparation(nom);     // réparation automatique : l'original est remesuré
    etat.orig = JSON.stringify(etat.ed);
    await ouvrir(nom);
    message(TH("reparer.retour_message"));
    $("#panneau-export").hidden = true;
  } catch (e) { message(TH("reparer.retour_refuse", { e: e.message }), true); }
}

function messageG(txt, erreur) {
  const m = $("#message-gestion");
  m.hidden = !txt; m.className = erreur ? "erreur" : ""; m.innerHTML = txt || "";
}
// Corrections à faire avec et sans ce que les validations ont appris (progression.py)
function progressionUI(p) {
  if (!p) return "";
  const verdict = p.verdict === "tot" ? (p.reste ? TH("progression.tot", { n: p.reste }) : "") : TH("progression." + p.verdict);
  const l = [p.n ? TH("progression.resume", { n: p.n, a: p.avec, s: p.sans }) : "", verdict,
             p.attente ? TH("progression.attente", { n: p.attente }) : ""].filter(Boolean);
  return l.length ? `<p class="petit">${l.join(" · ")}</p>` : "";
}
async function afficherGestion() {
  if (etat.r && sale() && !confirm(T("confirmer.abandon"))) return;
  etat.r = null;
  $("#vue-liste").hidden = true; $("#vue-enreg").hidden = true; $("#vue-gestion").hidden = false;
  $("#edition").hidden = true; $("#auto-marques").hidden = true;
  $("#titre").textContent = T("gestion.titre"); $("#info").textContent = T("commun.chargement");
  history.replaceState(null, "", "#gestion");
  const g = await api("/api/gestion");
  $("#info").textContent = g.essai ? T("gestion.essai") : "";
  embyUI();
  const C = $("#gestion-chaines"); C.innerHTML = "";
  const nomProfil = (x) => T("profil." + x, null, x || "—");
  // « films » : groupe des films (pas une émission) ; profil d'un groupe : « chaîne » ou « émission (type) »
  const nomGroupe = (x) => x === "films" ? T("gestion.groupe.films") : x;
  const profilGroupe = (x) => { const m = /^émission \((.+)\)$/.exec(x || "");
    return x === "chaîne" ? T("gestion.groupe.chaine") : m ? T("gestion.groupe.emission", { p: nomProfil(m[1]) }) : nomProfil(x); };
  for (const ch of g.chaines) {
    const d = document.createElement("div"); d.className = "carte gchaine";
    const p = ch.profil;
    const grp = Object.entries(ch.groupes || {}).map(([k, v]) =>
      `${echap(nomGroupe(k))} : ${v.ex}/${v.lim} (${echap(profilGroupe(v.profil))})`).join(" · ");
    d.innerHTML = `<h2>${ch.chaine} <span class="score">${fmtScore(p)}</span>
      <span class="muted petit">${TH("gestion.chaine.resume", { p: nomProfil(p.choix),
        n: ch.revisions.filter((r) => r.etat === "active").length })}</span></h2>
      ${progressionUI(ch.progression)}
      <p class="muted petit">${grp}</p>
      <table><thead><tr><th>${TH("gestion.col.revision")}</th>
        <th>${TH("gestion.col.integree")}</th><th>${TH("gestion.col.detecteur")}</th><th title="${TH("gestion.col.temps.aide")}">${TH("gestion.col.temps")}</th><th>${TH("gestion.col.etat")}</th><th></th></tr></thead><tbody></tbody></table>
      <h3 class="petit" style="margin:12px 0 4px">${TH("gestion.emissions")} <span class="muted">${TH("gestion.emissions.aide")}</span></h3>
      <table class="ems gestion-emissions"><tbody></tbody></table>
      <h3 class="petit" style="margin:12px 0 4px">${TH("gestion.reperes")}</h3><table class="reps"><tbody></tbody></table>`;
    const te = d.querySelector(".ems tbody");
    if (!(ch.emissions || []).length) te.innerHTML = `<tr><td class='muted'>${TH("gestion.emissions.aucune")}</td></tr>`;
    for (const e of ch.emissions || []) {
      const tr = document.createElement("tr");
      const gb = e.gabarit;
      tr.innerHTML = `<td><b></b></td><td><select>
          <option value="reguliere"${e.format === "reguliere" ? " selected" : ""}>${TH("emission.reguliere")}</option>
          <option value="unique"${e.format !== "reguliere" ? " selected" : ""}>${TH("gestion.emission.unique")}</option></select>
          <span class="muted">${TH(e.origine === "vous" ? "gestion.emission.vous" : "gestion.emission.emby")}</span></td>
        <td class="muted">${TH("gestion.emission.episodes", { n: e.episodes })}${e.speciaux ? " " + TH("gestion.emission.speciaux", { n: e.speciaux }) : ""}</td>
        <td class="muted">${gb ? TH("gestion.emission.gabarit", { n: gb.nombre[0] === gb.nombre[1] ? gb.nombre[0] : gb.nombre.join("-"),
            a: Math.round(gb.pause_min), b: Math.round(gb.pause_max), s: Math.round(gb.segment_min) })
          : (e.format === "reguliere" ? TH("gestion.emission.gabarit_attente") : "")}</td>
        <td class="regle-g"></td>`;
      tr.querySelector("b").textContent = e.groupe;
      if (e.format === "reguliere") {
        const rg = e.regle || {}, td = tr.querySelector(".regle-g");
        const choix = (cle, valeurs, cour) => {
          const s2 = document.createElement("select");
          s2.innerHTML = (cour ? "" : `<option value="">${TH("regle.a_choisir")}</option>`) +
            valeurs.map((v) => `<option value="${v}"${cour === v ? " selected" : ""}>${TH("regle." + cle + "." + v)}</option>`).join("");
          s2.title = T("regle." + cle);
          s2.onchange = () => {
            const v = s2.value; s2.value = cour || "";
            if (!v) return;
            operation("/api/emission/regle", { chaine: ch.chaine, groupe: e.groupe, [cle]: v },
              T("confirmer.regle", { e: e.groupe, r: T("regle." + cle) + " : " + T("regle." + cle + "." + v) }));
          };
          return s2;
        };
        td.append(html(`<span class="muted">${TH("regle.bumpers")} </span>`), choix("bumpers", ["pause", "emission", "aucun"], rg.bumpers));
        if (rg.generique) td.append(html(` <span class="muted">${TH("regle.generique")} </span>`), choix("generique", ["emission", "pause"], rg.generique));
      }
      const s = tr.querySelector("select");
      s.onchange = () => {
        const v = s.value;
        s.value = e.format;          // remis tant que l'opération n'est pas confirmée
        operation("/api/emission/format", { chaine: ch.chaine, groupe: e.groupe, format: v },
          T(v === "reguliere" ? "confirmer.emission_reguliere" : "confirmer.emission_unique", { e: e.groupe, c: ch.chaine }));
      };
      te.appendChild(tr);
    }
    const tb = d.querySelector("tbody");
    // Une section par émission (films à la fin) ; dans chacune, ordre des validations (serveur)
    const parGroupe = new Map();
    for (const r of ch.revisions) {
      const g2 = r.groupe || ""; if (!parGroupe.has(g2)) parGroupe.set(g2, []);
      parGroupe.get(g2).push(r);
    }
    const groupes = [...parGroupe.keys()].sort((a, b) => (a === "films") - (b === "films") || a.localeCompare(b));
    for (const g2 of groupes) {
      const te2 = document.createElement("tr"); te2.className = "groupe";
      te2.innerHTML = `<td colspan="6"></td>`; te2.firstChild.textContent = nomGroupe(g2) || "—";
      tb.appendChild(te2);
      for (const r of parGroupe.get(g2)) tb.appendChild(ligneRevision(r));
    }
    function ligneRevision(r) {
      const tr = document.createElement("tr"); if (r.etat !== "active") tr.className = "retiree";
      tr.innerHTML = `<td></td><td class="nombre">${r.integree_le || "—"}</td>
        <td>${r.limites ? `${r.exactes}/${r.limites}` : "—"}</td>
        <td class="nombre">${r.temps ? `${Math.floor(r.temps.s / 60)}:${String(r.temps.s % 60).padStart(2, "0")} · ${r.temps.pct} %` : "—"}</td>
        <td>${TH("gestion.rev.etat." + r.etat, null, r.etat)}${r.retiree_le ? " " + TH("gestion.rev.le", { d: r.retiree_le }) : ""}</td><td class="actions"></td>`;
      tr.children[0].textContent = r.nom;
      const a = tr.querySelector(".actions");
      if (r.video) { const o = bouton(T("gestion.ouvrir"), () => ouvrir(r.nom)); a.append(o); }
      a.append(r.etat === "active"
        ? bouton(T("gestion.retirer"), () => operation("/api/revision/retirer", { nom: r.nom }, T("confirmer.retirer", { n: r.nom, c: ch.chaine })))
        : bouton(T("gestion.remettre"), () => operation("/api/revision/remettre", { nom: r.nom }, T("confirmer.remettre", { n: r.nom, c: ch.chaine }))));
      return tr;
    }
    const tr2 = d.querySelector(".reps tbody");
    if (!ch.reperes.length) tr2.innerHTML = `<tr><td class='muted'>${TH("gestion.reperes.aucun")}</td></tr>`;
    for (const r of ch.reperes) {
      const tr = document.createElement("tr"); if (r.etat !== "actif") tr.className = "retiree";
      const info = [T(r.type === "logo" ? "repere.logo" : (r.mode === "image" ? "repere.image" : "repere.son")),
        r.duree_s ? T.nombre(r.duree_s) + " s" : "", r.cadence ? T("repere.cadence", { c: T.nombre(r.cadence, 2) }) : "", r.role ? T("repere.role", { r: T("repere.role." + r.role, null, r.role) }) : "",
        r.serie ? T("repere.serie", { e: r.serie }) : "", r.serie_debut ? T("repere.serie_debut", { e: r.serie_debut }) : ""]
        .filter(Boolean).map(echap).join(" · ");
      // dernière utilisation par la détection : l'usager juge si le repère sert encore
      const u = r.utilisation;
      let vu = "";
      if (u && u.vu) vu = u.jours > u.seuil ? `<span class="ko">${TH("repere.vu_vieux", { n: u.jours, d: u.vu })}</span>` : TH("repere.vu", { d: u.vu });
      else if (u) vu = u.suivi && u.suivi_jours > u.seuil ? `<span class="ko">${TH("repere.jamais_vu", { d: u.suivi })}</span>`
        : `<span class="muted">${u.suivi ? TH("repere.pas_encore_vu", { d: u.suivi }) : TH("repere.pas_encore_suivi")}</span>`;
      tr.innerHTML = `<td><b></b></td><td class="muted">${info}</td><td class="petit">${vu}</td><td>${TH("gestion.rep.etat." + r.etat, null, r.etat)}</td><td class="actions"></td>`;
      tr.querySelector("b").textContent = r.nom;
      tr.querySelector(".actions").append(r.etat === "actif"
        ? bouton(T("gestion.desactiver"), () => operation("/api/repere/desactiver", { fichier: r.fichier }, T("confirmer.desactiver", { n: r.nom, c: ch.chaine })))
        : bouton(T("gestion.activer"), () => operation("/api/repere/activer", { fichier: r.fichier }, T("confirmer.activer", { n: r.nom }))));
      tr2.appendChild(tr);
    }
    C.appendChild(d);
  }
  // Scripts de l'utilisateur : en lecture seule, seulement s'il y en a
  const S = $("#gestion-scripts"), sc = g.scripts || { actifs: [] };
  S.hidden = !sc.actifs.length;
  S.innerHTML = `<h2>${TH("scripts.titre")}</h2><p class="muted petit">${TH("scripts.intro", { d: sc.dossier })}</p>
    <table><tbody>${sc.actifs.map((s) => `<tr><td><b>${echap(s.fichier)}</b></td><td>${TH("scripts.quand." + s.evenement)}</td></tr>`).join("")}</tbody></table>`;
  // Ménage
  const M = $("#gestion-menage");
  if (!g.menage.length) { M.innerHTML = `<p class='muted'>${TH("gestion.menage.rien")}</p>`; return; }
  const total = g.menage.reduce((s, r) => s + r.taille_mo, 0);
  M.innerHTML = `<table><thead><tr><th><input type="checkbox" id="tout"></th><th>${TH("liste.col.nom")}</th><th>${TH("liste.col.chaine")}</th><th>${TH("gestion.menage.taille")}</th></tr></thead><tbody></tbody></table>
    <p><button id="effacer-mesures">${TH("gestion.menage.effacer")}</button> <span class="muted petit">${TH("gestion.menage.total", { n: g.menage.length, t: T.nombre(total, 0) })}</span></p>`;
  const tb = M.querySelector("tbody");
  for (const r of g.menage) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td><input type="checkbox" class="choix"></td><td></td><td>${r.chaine}</td><td>${T.nombre(r.taille_mo)} ${TH("unite.mo")}</td>`;
    tr.children[1].textContent = r.nom; tr.querySelector(".choix").dataset.nom = r.nom;
    tb.appendChild(tr);
  }
  $("#tout").onchange = (e) => M.querySelectorAll(".choix").forEach((c) => c.checked = e.target.checked);
  $("#effacer-mesures").onclick = () => {
    const noms = [...M.querySelectorAll(".choix:checked")].map((c) => c.dataset.nom);
    if (!noms.length) return messageG(TH("gestion.menage.cocher"), true);
    operation("/api/menage/effacer", { noms }, T("confirmer.menage", { n: noms.length, liste: noms.join("\n") }));
  };
}
// Assistant de configuration par l'API d'Emby : clé temporaire, gardée en
// mémoire dans cette page seulement, jamais écrite ; détruite à la fin.
let embyCle = "", embyUrl = "";
async function embyUI(lu) {
  const E = $("#gestion-emby"); if (!E) return;
  if (!lu) {
    let a = { url: "http://localhost:8096" };
    try { a = await api("/api/emby/adresse"); } catch (e) {}
    E.innerHTML = `<h2>${TH("emby.titre")} <span class="muted petit">${TH("emby.sous_titre")}</span></h2>
      <p class="muted petit">${TH("emby.cle_aide")}</p>
      <div class="ligne"><label>${TH("emby.adresse")}</label><input id="emby-url" type="text" value="${echap(embyUrl || a.url)}" spellcheck="false"></div>
      <div class="ligne"><label>${TH("emby.cle")}</label><input id="emby-cle" type="password" autocomplete="off" spellcheck="false" value="${echap(embyCle)}">
        <button id="emby-lire" class="principal">${TH("emby.lire")}</button></div>`;
    $("#emby-lire").onclick = async () => {
      embyUrl = $("#emby-url").value.trim(); embyCle = $("#emby-cle").value.trim();
      $("#emby-lire").disabled = true;
      try { embyUI(await api("/api/emby/lire", { url: embyUrl, cle: embyCle })); }
      catch (e) { messageG("Emby : " + echap(e.message), true); $("#emby-lire").disabled = false; }
    };
    return;
  }
  const etatD = (d) => d.enregistrement ? `<span class="muted">${TH("emby.dossier.enregistrement")}</span>`
    : !d.existe ? `<span class="ko">${TH("emby.dossier.introuvable")}</span>`
    : d.ecriture ? `<span class="ok">${TH("emby.dossier.ecriture")}</span>`
    : `<span class="ko">${TH("emby.dossier.refusee")}${d.erreur ? " (" + echap(d.erreur) + ")" : ""}</span>`;
  const loc = (d) => `<code>${echap(d.local)}</code>${d.local !== d.emby ? ` <span class="muted petit">(Emby : ${echap(d.emby)})</span>` : ""}`;
  const pt = lu.post_traitement, ptp = lu.post_traitement_propose;
  E.innerHTML = `<h2>${TH("emby.titre")} <span class="muted petit">${echap(lu.serveur || "")} · Emby ${echap(lu.version || "")}</span></h2>
    <h3 class="petit">${TH("emby.bibliotheques")}</h3>
    <table class="petit"><thead><tr><th></th><th>${TH("emby.col.bibliotheque")}</th><th>${TH("emby.col.type")}</th><th>${TH("emby.col.dossiers")}</th></tr></thead><tbody>
      ${lu.bibliotheques.map((b, i) => `<tr><td><input type="checkbox" class="emby-b" data-nom="${echap(b.nom)}"${b.proposee ? " checked" : ""}></td>
        <td><b>${echap(b.nom)}</b></td><td>${TH(b.type === "films" ? "emby.type.films" : b.type === "series" ? "emby.type.series" : "emby.type.mixte")}</td>
        <td>${b.dossiers.map((d) => `${loc(d)} : ${etatD(d)}`).join("<br>") || `<span class='muted'>${TH("emby.aucun_dossier")}</span>`}</td></tr>`).join("")}
    </tbody></table>
    <p class="muted petit">${TH("emby.bibliotheques.aide")}</p>
    <h3 class="petit">${TH("emby.enregistrements")} <span class="muted">${TH("emby.enregistrements.aide")}</span></h3>
    <p class="petit">${lu.enregistrements.map((e) => `${TH("emby.genre." + e.genre, null, e.genre)} : ${loc(e)}${e.existe ? "" : ` <span class="ko">${TH("emby.dossier.introuvable")}</span>`}`).join("<br>")
      || `<span class='muted'>${TH("emby.enregistrements.defaut")}</span>`}</p>
    <p class="muted petit">${TH("emby.marges", { a: lu.marges.pre ?? "—", p: lu.marges.post ?? "—" })}</p>
    <h3 class="petit">${TH("emby.post")}</h3>
    <p class="petit">${TH("emby.post.en_place")} <code>${echap(pt.programme || T("emby.post.aucun"))}</code> <code>${echap(pt.arguments || "")}</code>
      ${pt.reconnu ? `<span class="ok">${TH("emby.post.reconnu", { r: pt.reconnu })}</span>` : `<span class="ko">${TH("emby.post.pas_detecteur")}</span>`}</p>
    ${ptp ? `<label class="petit"><input type="checkbox" id="emby-pt"${pt.reconnu ? "" : " checked"}> ${TH("emby.post.regler")}
        ${TH("emby.post.programme")} <code>${echap(ptp.programme)}</code>, ${TH("emby.post.arguments")} <code>${echap(ptp.arguments)}</code></label>
        ${pt.reconnu === "comskip.ps1" ? `<p class="muted petit">${TH("emby.post.comskip")}</p>` : ""}`
      : `<p class="muted petit">${TH("emby.post.conteneur")}
        <a href="${TH("emby.post.ancre")}" target="_blank" rel="noopener">${TH("emby.post.guide")}</a></p>`}
    <div class="ligne" style="margin-top:10px"><button id="emby-appliquer" class="principal">${TH("emby.enregistrer")}</button>
      <button id="emby-revoquer">${TH("emby.detruire")}</button>
      <button id="emby-annuler" class="ghost">${TH("emby.annuler")}</button></div>`;
  $("#emby-annuler").onclick = () => embyUI();
  $("#emby-appliquer").onclick = async () => {
    const choix = [...E.querySelectorAll(".emby-b:checked")].map((c) => c.dataset.nom);
    const pt2 = !!($("#emby-pt") && $("#emby-pt").checked);
    if (!confirm(T("confirmer.emby", { b: choix.join(", ") || T("confirmer.emby.aucune"),
        d: lu.enregistrements.map((e) => e.local).join(", ") || T("confirmer.emby.aucun") }) +
        (pt2 ? "\n" + T("confirmer.emby.post") : ""))) return;
    try {
      const r = await api("/api/emby/appliquer", { url: embyUrl, cle: embyCle, choix, post_traitement: pt2 });
      messageG(TH("emby.enregistree", { f: r.fichier, n: r.ecrit.bibliotheques.length }) +
        (r.post_traitement ? " " + TH(r.post_traitement.verifie ? "emby.post.regle" : "emby.post.non_garde") : "") +
        " " + TH("emby.penser_detruire"), r.post_traitement && !r.post_traitement.verifie);
    } catch (e) { messageG(TH("commun.refuse", { e: e.message }), true); }
  };
  $("#emby-revoquer").onclick = async () => {
    if (!confirm(T("confirmer.detruire_cle"))) return;
    try {
      const r = await api("/api/emby/revoquer", { url: embyUrl, cle: embyCle });
      embyCle = "";
      messageG(TH(r.revoquee ? "emby.cle_detruite" : "emby.cle_acceptee"), !r.revoquee);
      embyUI();
    } catch (e) { messageG("Emby : " + echap(e.message), true); }
  };
}
async function operation(url, corps, question) {
  if (!confirm(question)) return;
  document.body.classList.add("occupe");
  messageG(TH("gestion.operation"));
  try {
    const r = await api(url, corps);
    await afficherGestion();
    if (r.effaces) messageG(TH("gestion.menage.effaces", { n: r.effaces.length }) +
      (r.refuses.length ? " " + TH("gestion.menage.refuses", { l: r.refuses.join(", ") }) : ""), !!r.refuses.length);
    else if (r.change === false) messageG(TH("gestion.aucun_changement"));
    else if (r.regle) messageG(TH("gestion.regle_enregistree"));
    else messageG(texteRecalcul(r));
  } catch (e) { messageG(TH("commun.refuse", { e: e.message }), true); }
  finally { document.body.classList.remove("occupe"); }
}

// ------------------------------------------------------------ marques
async function poster(m, attente) {
  message(attente);
  try {
    const rec = await api("/api/marque", Object.assign({ nom: etat.r.nom }, m));
    etat.marques.push(rec); etat.marques.sort((a, b) => a.debut - b.debut);
    let txt = T("marque.enregistree", { m: T("marque." + rec.type), n: rec.debut });
    if (rec.clip) txt = T("marque.clip", { m: T("marque." + rec.type), n: rec.clip.images, d: rec.clip.duree_s,
        s: T(rec.clip.son ? "marque.avec_son" : "marque.sans_son"), u: rec.fichier_url }) +
      (rec.clip.images !== rec.clip.attendu ? ` <span class="ko">⚠ ${T("marque.attendues", { n: rec.clip.attendu })}</span>` : "");
    message(txt);
  } catch (e) { message(TH("marque.refusee", { e: e.message }), true); }
  etat.mode = null; majTout(); afficherBande(); afficherDecision();
}
function finPlage(n) {
  const { genre, a } = etat.mode;
  return poster({ type: genre, debut: a, fin: n }, T("marque.decoupe", { n: n - a + 1 }));
}
function ajouterNote(n) {
  const t = prompt(T("marque.note_invite", { n, t: fmt(t_de(n)) }));
  if (t && t.trim()) poster({ type: "note", debut: n, texte: t.trim() }, T("marque.note_enregistre"));
}
// ------------------------------------------------------------ test d'un candidat
// Bouton « Tester » d'une marque : candidat_test.py fait à la suite ce que fait
// l'assistant Claude (mesure, recherche, réglages, validation croisée), sans lui.
let testCand = { etat: "aucun" }, minuterieTest = null;
const testEnCours = () => ["attente", "en cours"].includes(testCand.etat);
async function testerCandidat(m) {
  if (!confirm(T("test.confirmer", { m: T("marque." + m.type), t: fmt(t_de(m.debut)) }))) return;
  try { testCand = await api("/api/candidat/tester", { nom: etat.r.nom, id: m.id }); }
  catch (e) { message(e.message, true); return; }
  afficherTest(); remplirMarques(); suivreTest();
}
async function suivreTest() {
  clearTimeout(minuterieTest);
  try { testCand = await api("/api/candidat/test"); } catch (e) { return; }
  afficherTest();
  if (testEnCours()) minuterieTest = setTimeout(suivreTest, 5000);
  else if (etat.r && etat.vue === "marques") remplirMarques();
}
const secTemps = (s) => fmt(s);
const ecartTxt = (a, v) => { const x = a - v; return (x >= 0 ? "+" : "−") + T.nombre(Math.abs(x), 1) + " s"; };
function afficherTest() {
  const Z = $("#test-candidat");
  if (!Z) return;
  const t = testCand;
  // le résultat ne se montre que dans l'enregistrement de la marque testée ;
  // un test en cours se montre partout (il bloque les autres « Tester »)
  const ici = etat.r && etat.r.nom === (t || {}).nom && etat.marques.some((m) => m.id === t.id);
  if (!t || t.etat === "aucun" || (!ici && !testEnCours())) { Z.hidden = true; Z.innerHTML = ""; return; }
  Z.hidden = false;
  const quoi = T("test.titre", { m: T("marque." + (t.type || "bumper")), e: echap(t.nom || "") });
  const h = [`<h3 class="petit">${quoi}</h3>`];
  if (testEnCours()) {
    h.push(`<p>⟳ ${TH("test.etape." + (t.etape || "attente"), null, echap(t.etape || ""))}</p><p class="muted petit">${TH("test.duree")}</p>`);
  } else if (t.etat === "echec") {
    h.push(`<p class="ko">${TH("test.echec", { e: echap(t.echec || "") })}</p>`);
  } else if (t.etat === "arret") {
    const a = t.arret || {};
    h.push(`<p class="${a.cle === "image_fixe_appris" ? "petit" : "ko"}">${T("test.arret." + a.cle, { e: echap(a.e || ""), r: echap(a.r || ""), n: a.n || 0, s: T.nombre(a.s || 0, 1) }, echap(a.cle || ""))}</p>`);
  } else if (t.etat === "fini") {
    const r = t.reglages || {};
    const regl = [r.mode === "image" ? T("test.mode_image", { s: T.nombre(r.seuil_image, 3) }) : T("test.mode_son"),
      T(r.role === "pauses" ? "test.role_pause" : "test.role_programme")];
    if (r.serie) regl.push(T("test.serie", { e: echap(r.serie) }));
    h.push(`<p class="petit">${T("test.reglages", { r: regl.join(" · "), n: echap(t.repere || "") })}</p>`);
    h.push(`<p class="petit">${T("test.retrouve", { l: (t.retenus || []).map((x) => `${echap(x.enreg)} ${secTemps(x.t0)}`).join(" ; ") })}</p>`);
    const c = t.cv || {};
    if (c.verdict === "IMPOSSIBLE") h.push(`<p class="ko">${TH("test.cv_impossible")}</p>`);
    else {
      const lig = (c.lignes || []).filter((l) => l.service);
      h.push(`<table class="petit test-cv"><thead><tr><th>${TH("test.col.chaine")}</th><th>${TH("test.col.exactes")}</th><th>${TH("test.col.sans_fuite")}</th></tr></thead><tbody>` +
        lig.map((l) => {
          const s = l.sans_avant && l.sans_apres ? `${l.sans_avant[0]}/${l.sans_avant[1]} ${l.sans_avant[2]}m ${l.sans_avant[3]}t → ${l.sans_apres[0]}/${l.sans_apres[1]} ${l.sans_apres[2]}m ${l.sans_apres[3]}t` : "—";
          return `<tr><td>${echap(l.chaine)} <span class="muted">${echap(T("profil." + l.type, null, l.type))}</span></td><td>${l.avant[0]}/${l.avant[1]} → ${l.apres[0]}/${l.apres[1]}</td><td>${s}</td></tr>`;
        }).join("") + `</tbody></table>`);
      if ((c.modifies || []).length) h.push(`<p class="petit">${T("test.modifies", { l: c.modifies.map((x) =>
          `${echap(x.enreg)} ${x.avant ? x.avant[0] + "/" + x.avant[1] : "?"} → ${x.apres ? x.apres[0] + "/" + x.apres[1] : "?"}`).join(" ; ") })}</p>`);
      if ((t.bords || []).length) {
        h.push(`<table class="petit test-cv"><thead><tr><th>${TH("test.col.enreg")}</th><th>${TH("test.col.debut_valide")}</th><th>${TH("test.col.avant")}</th><th>${TH("test.col.apres")}</th></tr></thead><tbody>` +
          t.bords.map((b) => `<tr><td>${echap(b.enreg)}</td><td>${secTemps(b.valide[0])}</td><td>${ecartTxt(b.avant[0], b.valide[0])}</td><td>${ecartTxt(b.apres[0], b.valide[0])}</td></tr>`).join("") +
          `</tbody></table>`);
      }
      const v = c.verdict === "RECUL" ? "test.verdict_recul" : t.gain ? "test.verdict_gain" : "test.verdict_sans_gain";
      h.push(`<p><b>${TH(v)}</b></p>`);
    }
  }
  if (t.installe) h.push(`<p class="ok">${TH("test.installe", { r: echap(t.repere || "") })}</p>`);
  else if (t.ecarte) h.push(`<p class="muted">${TH("test.ecarte")}</p>`);
  Z.innerHTML = h.join("");
  if (!testEnCours() && !t.installe && !t.ecarte) {
    const B = document.createElement("div"); B.className = "boutons";
    if (t.etat === "fini" && (t.cv || {}).verdict === "aucun recul")
      B.append(bouton(T("test.installer"), async () => {
        if (!confirm(T("test.confirmer_installer", { r: t.repere }))) return;
        try { testCand = await api("/api/candidat/installer", {}); afficherTest(); message(TH("test.installe", { r: echap(t.repere) })); }
        catch (e) { message(e.message, true); }
      }));
    // déjà installé, ou règle de l'émission à choisir : rien à écarter
    const cle = (t.arret || {}).cle || "";
    if (t.etat === "fini" || (t.etat === "arret" && !["deja", "bumper_sans_regle", "bumper_aucun"].includes(cle)))
      B.append(bouton(T("test.ecarter"), async () => {
        try { testCand = await api("/api/candidat/ecarter", {}); afficherTest(); } catch (e) { message(e.message, true); }
      }));
    // Claude peut trancher ce que les règles laissent indécis
    if (options.assistant && (t.etat === "echec" || ["nulle_part", "ambigu"].includes(cle)))
      B.append(bouton(T("test.avec_claude"), () => pcLancer("candidats", t.nom, T("test.claude_precision", { c: t.clip || "" }))));
    Z.append(B);
  }
}
setTimeout(suivreTest, 800);

function remplirMarques() {
  const L = $("#liste-marques");
  if (!etat.marques.length) { L.textContent = T("marques.aucune"); L.className = "muted petit"; return; }
  L.className = ""; L.innerHTML = "";
  for (const m of etat.marques) {
    const d = document.createElement("div"); d.className = "marque-ligne";
    let det = "";
    if (m.fin !== undefined) det = `→ ${fmt(t_de(m.fin))} · ${T("marque.images", { n: m.fin - m.debut + 1 })}` + (m.fichier_url ? ` · <a href="${m.fichier_url}" target="_blank">${T("marque.clip_lien")}</a>` : "");
    if (m.type === "logo" && m.zone_url) det = `<a href="${m.fichier_url}" target="_blank"><img src="${m.zone_url}" alt="${TH("marque.zone_logo")}"></a>`;
    if (m.type === "note") det = "";
    d.innerHTML = `<span class="t">${fmt(t_de(m.debut))}</span><strong>${T("marque." + m.type)}</strong><span class="muted">${det}</span>`;
    if (m.type === "note") { const s = document.createElement("span"); s.textContent = "« " + m.texte + " »"; d.appendChild(s); }
    if (["bumper", "generique", "identifiant"].includes(m.type) && m.fichier_url) {
      const b = bouton(T("test.bouton"), () => testerCandidat(m), !testEnCours());
      b.className = "tester"; b.title = T("test.bouton_titre");
      d.appendChild(b);
    }
    const x = document.createElement("button"); x.className = "x"; x.title = T("gestion.supprimer_bouton"); x.textContent = "×";
    x.onclick = async () => {
      if (!confirm(T("marque.confirmer_supprimer", { m: T("marque." + m.type), t: fmt(t_de(m.debut)) }))) return;
      try { await api("/api/marque/supprimer", { nom: etat.r.nom, id: m.id });
            etat.marques = etat.marques.filter((k) => k.id !== m.id); majTout(); afficherBande(); }
      catch (e) { message(e.message, true); }
    };
    d.appendChild(x);
    d.querySelector(".t").onclick = () => aller(m.debut);
    L.appendChild(d);
  }
}

// Cadre de logo : tracer un rectangle sur l'image agrandie
let cadreDep = null, cadreRect = null;
function debutCadrage(n) {
  if (etat.choisie !== n) {
    const d = document.querySelector(`#bande [data-n="${n}"] img`);
    choisirImage(n, d ? d.src : undefined);
  }
  etat.cadrage = true; cadreRect = null;
  $("#cadre-grand").classList.add("cadrage"); $("#rect").hidden = true;
  afficherDecision();
  $("#cadre-grand").scrollIntoView({ behavior: "smooth", block: "center" });
}
function finCadrage() {
  etat.cadrage = false; cadreDep = null;
  $("#cadre-grand").classList.remove("cadrage"); $("#rect").hidden = true;
}
function posRel(ev) {
  const r = $("#grand").getBoundingClientRect();
  return [Math.min(1, Math.max(0, (ev.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (ev.clientY - r.top) / r.height))];
}
$("#cadre-grand").addEventListener("mousedown", (ev) => { if (etat.cadrage) { cadreDep = posRel(ev); ev.preventDefault(); } });
window.addEventListener("mousemove", (ev) => {
  if (!etat.cadrage || !cadreDep) return;
  const p = posRel(ev), x = Math.min(p[0], cadreDep[0]), y = Math.min(p[1], cadreDep[1]);
  cadreRect = [x, y, Math.abs(p[0] - cadreDep[0]), Math.abs(p[1] - cadreDep[1])];
  const R = $("#rect"); R.hidden = false;
  Object.assign(R.style, { left: x * 100 + "%", top: y * 100 + "%", width: cadreRect[2] * 100 + "%", height: cadreRect[3] * 100 + "%" });
});
window.addEventListener("mouseup", () => { cadreDep = null; });
function enregistrerLogo() {
  if (!cadreRect || cadreRect[2] < 0.005 || cadreRect[3] < 0.005) throw new Error(T("marque.cadre_d_abord"));
  const n = cible(), rect = cadreRect;
  finCadrage();
  return poster({ type: "logo", debut: n, rect }, T("marque.extraction_logo"));
}

// ------------------------------------------------------------ navigation
// « b » = une bande moins une image (8 pour 9 images) : l'ancienne image du bord reste à l'écran
function demiBande() { return etat.nb - 1; }
function libellesDemi() {
  const k = demiBande();
  document.querySelectorAll(".nav .demi").forEach((b) =>
    b.textContent = b.dataset.pas[0] === "-" ? T("nav.images_prec", { n: k }) : T("nav.images_suiv", { n: k }));
}
function deplacer(code) {
  const sgn = code[0] === "-" ? -1 : 1, u = code.slice(1);
  const pas = u === "b" ? demiBande() : u.endsWith("i") ? parseFloat(u) : Math.round(parseFloat(u) * etat.r.fps);
  aller(etat.centre + sgn * pas);
}
function frontiere(dir) {
  const ns = [...new Set(etat.fr.map((f) => f.n))].sort((a, b) => a - b);
  const n = dir > 0 ? ns.find((x) => x > etat.centre) : ns.reverse().find((x) => x < etat.centre);
  if (n !== undefined) aller(n);
}
function desaccord() {
  const V = etat.fr.filter((f) => f.src === "val"), D = etat.fr.filter((f) => f.src === "det");
  const ko = V.filter((v) => !D.some((d) => d.type === v.type && d.n === v.n)).map((v) => v.n)
    .concat(D.filter((d) => !V.some((v) => v.type === d.type && v.n === d.n)).map((d) => d.n))
    .sort((a, b) => a - b);
  const n = ko.find((x) => x > etat.centre);
  if (ko.length) aller(n !== undefined ? n : ko[0]);
}
document.querySelectorAll(".nav [data-pas]").forEach((b) => b.onclick = () => deplacer(b.dataset.pas));
$("#prec").onclick = () => frontiere(-1);
$("#suiv").onclick = () => frontiere(1);
$("#desaccord").onclick = desaccord;
$("#averifier").onclick = aVerifier;
$("#nb-images").onchange = (e) => { etat.nb = +e.target.value; libellesDemi(); afficherBande(); };
libellesDemi();
$("#btn-liste").onclick = afficherListe;
$("#filtre").oninput = remplirListe;
$("#filtre-etat").onchange = remplirListe;
$("#annuler").onclick = annuler;
$("#enregistrer").onclick = enregistrer;
$("#valider").onclick = valider;
$("#exporter").onclick = exporterUI;
$("#reparer").onclick = () => reparerUI();
$("#btn-gestion").onclick = afficherGestion;
document.addEventListener("keydown", (ev) => {
  if (!etat.r || $("#vue-enreg").hidden || ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName)) return;
  const k = ev.key;
  if (ev.ctrlKey && (k === "z" || k === "Z")) { if (etat.vue === "pauses") annuler(); ev.preventDefault(); return; }
  if (ev.ctrlKey && (k === "s" || k === "S")) {
    ev.preventDefault();
    if (etat.vue === "pauses") enregistrer();
    else message(etat.mode ? TH("marque.ctrl_s_en_cours") : TH("marque.ctrl_s_deja", { n: etat.marques.length }), !!etat.mode);
    return;
  }
  if (k === "Escape") { if (etat.cadrage || etat.mode) annulerMode(); return; }
  if (!ev.ctrlKey && (k === "m" || k === "M")) { changerVue(etat.vue === "pauses" ? "marques" : "pauses"); return; }
  if (k === "[" || k === "]") {
    const n = cible();
    try {
      if (etat.mode && k === "]") { etat.mode.type === "nouvelle" ? finNouvelle(n) : finPlage(n); }
      else if (etat.vue === "pauses" && !etat.mode && etat.ed[etat.sel]) modifier(k === "[" ? "debut" : "fin", n);
    } catch (e) { message(e.message, true); }
    ev.preventDefault(); return;
  }
  const cmd = {
    ArrowLeft: ev.ctrlKey ? "-3s" : ev.shiftKey ? "-1s" : ev.altKey ? "-b" : "-1i",
    ArrowRight: ev.ctrlKey ? "+3s" : ev.shiftKey ? "+1s" : ev.altKey ? "+b" : "+1i",
    PageUp: "-10s", PageDown: "+10s",
  }[k];
  if (cmd) { deplacer(cmd); ev.preventDefault(); return; }
  if (k === "n" || k === "N") frontiere(1);
  else if (k === "p" || k === "P") frontiere(-1);
  else if (k === "d" || k === "D") desaccord();
  else if (k === "u" || k === "U") aVerifier();
  else if (k === "Home") aller(0);
  else if (k === "End") aller(etat.r.n_images - 1);
});
window.addEventListener("beforeunload", (ev) => { if (etat.r && sale()) { ev.preventDefault(); ev.returnValue = ""; } });

// ------------------------------------------------------------ démarrage
window.addEventListener("hashchange", () => {
  const h = new URLSearchParams(location.hash.slice(1));
  if (!h.get("nom")) return;
  if (etat.r && etat.r.nom === h.get("nom")) {
    if (h.get("n") !== null && +h.get("n") !== etat.centre) aller(+h.get("n"));
  } else ouvrir(h.get("nom"), h.get("n") !== null ? +h.get("n") : undefined);
});
(function demarrer() {
  const h = new URLSearchParams(location.hash.slice(1));
  if (h.get("nom")) ouvrir(h.get("nom"), h.get("n") !== null ? +h.get("n") : undefined)
    .catch((e) => { $("#info").textContent = "Erreur : " + e.message; });
  else if (location.hash === "#gestion") afficherGestion();
  else afficherListe();
})();
