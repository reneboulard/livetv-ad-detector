// Panneau latéral de l'assistant Claude (utilise api() et echap() de app.js)
const PC = { depuis: 0, etat: "aucun", minuterie: null, session: null };
const PC_TACHES = { candidats: "claude.tache.candidats", expliquer: "claude.tache.expliquer", export: "claude.tache.export" };
const pcTache = (k) => PC_TACHES[k] ? T(PC_TACHES[k]) : k;
const pcLibelle = (t) => { const [k, ...n] = String(t).split(" : "); return pcTache(k) + (n.length ? ` — ${n.join(" : ")}` : ""); };

// Lancée depuis ailleurs dans l'outil (après Valider, résultat d'un export)
async function pcLancer(tache, nom, texte) {
  if (pcActif()) { pcOuvrir(); alert(T("claude.occupe")); return; }
  if (PC.etat === "pret" && !confirm(T("claude.confirmer.terminer"))) return;
  pcOuvrir();
  try { await api("/api/claude/demarrer", { tache, nom, texte: texte || "", langue: T.code }); } catch (e) { alert(e.message); }
  pcSuivre();
}
const pcActif = () => ["démarrage", "travail", "attente"].includes(PC.etat);
// État de la session (valeur du serveur) -> clé de traduction
const pcEtiquettes = { "démarrage": "claude.etat.demarrage", "travail": "claude.etat.travail", "attente": "claude.etat.attente",
  "pret": "claude.etat.pret", "terminé": "claude.etat.termine", "arrêté": "claude.etat.arrete", "erreur": "claude.etat.erreur" };

function pcOuvrir() { $("#panneau-claude").hidden = false; pcSuivre(); $("#pc-texte").focus(); }
function pcFermer() { $("#panneau-claude").hidden = true; }

function pcLigne(e) {
  const d = document.createElement("div");
  d.className = "ev " + e.type;
  const en = e.entree || {};
  switch (e.type) {
    case "debut": d.className = "ev usager"; d.textContent = e.tache === "question" ? (e.texte || "").replace(/^[\s\S]*?:\n\n/, "") : T("claude.fil.tache", { t: pcLibelle(e.tache) }); break;
    case "usager": d.textContent = e.texte; break;
    case "texte": d.textContent = e.texte; break;
    case "outil": d.textContent = `› ${e.outil} ${en.file_path || en.command || en.pattern || en.path || ""}`; break;
    case "refus": d.textContent = T("claude.fil.refus", { o: e.outil, r: e.raison }); break;
    case "demande": return null;                         // affichée dans la zone des décisions
    case "decision": d.textContent = T(e.accepte ? "claude.fil.autorise" : "claude.fil.refuse", { o: e.outil }); break;
    case "sauvegarde": d.textContent = T("claude.fil.sauvegarde", { c: e.copie }); break;
    case "fin_tour": d.className = "ev fin"; d.textContent = T("claude.fil.fin_tour", { s: e.duree_s }); break;
    case "erreur": d.textContent = T("claude.fil.erreur", { e: e.texte }); break;
    case "arret": d.className = "ev fin"; d.textContent = T("claude.fil.arret"); break;
    case "fermeture": d.className = "ev fin"; d.textContent = T("claude.fil.fermeture"); break;
    default: return null;
  }
  return d;
}

function pcDecisions(attentes) {
  const Z = $("#pc-decisions");
  const ids = attentes.map((a) => a.id).join(",");
  if (Z.dataset.ids === ids) return;
  Z.dataset.ids = ids; Z.innerHTML = "";
  for (const a of attentes) {
    const en = a.entree || {};
    const quoi = T(en.command ? "claude.demande.commande" : a.outil === "Write" ? "claude.demande.ecrire" : "claude.demande.modifier");
    const detail = en.command || en.file_path || JSON.stringify(en);
    const apercu = en.content ? `\n\n${String(en.content).slice(0, 600)}${String(en.content).length > 600 ? "…" : ""}`
      : en.new_string ? `\n\n${T("claude.demande.remplace")}\n${String(en.old_string || "").slice(0, 300)}\n${T("claude.demande.par")}\n${String(en.new_string).slice(0, 300)}` : "";
    const div = document.createElement("div"); div.className = "pc-demande";
    div.innerHTML = `<b>${echap(T("claude.demande", { q: quoi }))}</b><code></code>
      <button class="principal" data-ok="1">${echap(T("claude.autoriser"))}</button><button data-ok="0">${echap(T("claude.refuser"))}</button>
      <span class="muted petit">${en.command ? "" : echap(T("claude.demande.sauvegarde"))}</span>`;
    div.querySelector("code").textContent = detail + apercu;
    div.querySelectorAll("button").forEach((b) => b.onclick = async () => {
      div.querySelectorAll("button").forEach((x) => x.disabled = true);
      try { await api("/api/claude/decider", { id: a.id, accepte: b.dataset.ok === "1" }); } catch (e) { alert(e.message); }
      pcSuivre();
    });
    Z.appendChild(div);
  }
}

async function pcSuivre() {
  clearTimeout(PC.minuterie);
  let r;
  try { r = await api("/api/claude/etat?depuis=" + PC.depuis); } catch (e) { $("#pc-etat").textContent = e.message; return; }
  const F = $("#pc-fil");
  if (r.id && r.id !== PC.session) { PC.session = r.id; PC.depuis = 0; F.innerHTML = ""; return pcSuivre(); }
  if (!r.id && !F.children.length) { F.innerHTML = `<p class="vide"></p>`; F.firstChild.textContent = T("claude.accueil"); }
  const bas = F.scrollHeight - F.scrollTop - F.clientHeight < 40;
  for (const e of r.evenements || []) {
    const d = pcLigne(e);
    if (d) { F.querySelector(".vide")?.remove(); F.appendChild(d); }
  }
  PC.depuis += (r.evenements || []).length;
  if (bas) F.scrollTop = F.scrollHeight;
  PC.etat = r.etat;
  pcDecisions(r.attentes || []);
  $("#pc-etat").textContent = r.etat === "aucun" ? "" : pcEtiquettes[r.etat] ? T(pcEtiquettes[r.etat]) : r.etat;
  const p = $("#claude-pastille");
  p.hidden = !(pcActif() || r.etat === "pret"); p.className = r.etat === "travail" || r.etat === "démarrage" ? "travail" : "";
  $("#pc-envoyer").disabled = pcActif();
  $("#pc-envoyer").textContent = T(r.etat === "pret" ? "claude.repondre" : "claude.envoyer");
  $("#pc-arreter").disabled = !pcActif();
  $("#pc-terminer").disabled = r.etat !== "pret";
  document.querySelectorAll(".pc-taches button").forEach((b) => b.disabled = pcActif());
  if (pcActif()) PC.minuterie = setTimeout(pcSuivre, 1000);
  else if (r.etat === "pret") PC.minuterie = setTimeout(pcSuivre, 4000);
}

async function pcEnvoyer() {
  const texte = $("#pc-texte").value.trim();
  if (!texte) return;
  try {
    if (PC.etat === "pret") await api("/api/claude/repondre", { texte });
    else { await api("/api/claude/demarrer", { tache: "question", texte, langue: T.code }); }
    $("#pc-texte").value = "";
  } catch (e) { alert(e.message); }
  pcSuivre();
}

document.querySelectorAll(".pc-taches button").forEach((b) => b.onclick = async () => {
  const t = b.dataset.tache;
  let q = T("claude.confirmer.tache", { t: pcTache(t) });
  if (t === "candidats") q += "\n\n" + T("claude.confirmer.candidats");
  if (PC.etat === "pret") q += "\n\n" + T("claude.confirmer.conversation");
  if (!confirm(q)) return;
  try { await api("/api/claude/demarrer", { tache: t, texte: $("#pc-texte").value.trim(), langue: T.code }); $("#pc-texte").value = ""; }
  catch (e) { alert(e.message); }
  pcSuivre();
});
$("#btn-claude").onclick = () => ($("#panneau-claude").hidden ? pcOuvrir() : pcFermer());
$("#pc-fermer").onclick = pcFermer;
$("#pc-envoyer").onclick = pcEnvoyer;
$("#pc-arreter").onclick = async () => { try { await api("/api/claude/arreter", {}); } catch (e) { alert(e.message); } pcSuivre(); };
$("#pc-terminer").onclick = async () => { try { await api("/api/claude/fermer", {}); } catch (e) { alert(e.message); } setTimeout(pcSuivre, 500); };
$("#pc-texte").addEventListener("keydown", (ev) => { if (ev.key === "Enter" && ev.ctrlKey) { ev.preventDefault(); pcEnvoyer(); } });
pcSuivre();   // une tâche peut être en cours (page rechargée)
