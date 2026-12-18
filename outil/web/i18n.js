"use strict";
// Traduction de l'interface. Les textes viennent de /langue.js (window.LANGUE),
// dans la langue choisie par le serveur (langues.py), complétés par l'anglais.
// Règles de rédaction : langues/glossaire.md.
//
//   T("cle", {nom: valeur}, "texte de secours")  -> texte avec {nom} remplacé
//   T.nombre(x, decimales), T.heure(t)           -> mis en forme selon la langue
//   T.appliquer(racine)                           -> éléments data-t, data-t-title, data-t-ph
//
// Un texte avec paramètres est inséré par textContent, jamais comme HTML.
(function () {
  const L = window.LANGUE || { code: "fr", locale: "fr-CA", textes: {} };
  function T(cle, params, secours) {
    let v = L.textes[cle];
    if (typeof v !== "string") v = secours !== undefined ? secours : cle;
    if (params) for (const k in params) v = v.split("{" + k + "}").join(String(params[k]));
    return v;
  }
  T.code = L.code;
  T.locale = L.locale;
  T.nombre = (x, dec) => Number(x).toLocaleString(L.locale,
    dec === undefined ? {} : { minimumFractionDigits: dec, maximumFractionDigits: dec });
  T.heure = (t) => new Date(t * 1000).toLocaleTimeString(L.locale, { hour: "2-digit", minute: "2-digit" });
  T.appliquer = (racine) => {
    (racine || document).querySelectorAll("[data-t],[data-t-title],[data-t-ph]").forEach((el) => {
      if (el.dataset.t) el.textContent = T(el.dataset.t, null, el.textContent);
      if (el.dataset.tTitle) el.title = T(el.dataset.tTitle, null, el.title);
      if (el.dataset.tPh) el.placeholder = T(el.dataset.tPh, null, el.placeholder);
    });
  };
  window.T = T;
  document.documentElement.lang = L.code;
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => T.appliquer());
  else T.appliquer();
})();
