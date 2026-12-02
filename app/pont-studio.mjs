// Pont Mnemoptra -> onglet Zyphra Voice Studio (Chrome CDP sur 9222).
// Usage : node pont-studio.mjs <fichier-texte> <fichier-wav-de-sortie>
// Ecrit le WAV, affiche un JSON de compte rendu, sort en code 0 ; sinon code d'erreur.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const [fichierTexte, fichierSortie] = process.argv.slice(2);
if (!fichierTexte || !fichierSortie) { console.error("usage : pont-studio.mjs <texte> <wav>"); process.exit(2); }
const texte = fs.readFileSync(fichierTexte, "utf8").trim();
if (!texte) { console.error("texte vide"); process.exit(2); }

const pause = (ms) => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);

const cibles = await (await fetch("http://127.0.0.1:9222/json/list")).json();
const page = cibles.find((t) => t.type === "page" && /zyphra\.com\/zonos3-mini/.test(t.url || ""));
if (!page) { console.error("onglet du studio introuvable (zyphra.com/zonos3-mini)"); process.exit(3); }

const ws = new WebSocket(page.webSocketDebuggerUrl);
const ouverture = Promise.withResolvers();
ws.onopen = ouverture.resolve;
ws.onerror = () => ouverture.reject(new Error("connexion CDP impossible"));
await ouverture.promise;

let id = 0;
const attente = new Map();
ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.id && attente.has(m.id)) { attente.get(m.id)(m); attente.delete(m.id); } };
const envoyer = (method, params = {}) => {
  const d = Promise.withResolvers();
  const i = ++id;
  attente.set(i, d.resolve);
  ws.send(JSON.stringify({ id: i, method, params }));
  return d.promise;
};
const ev = async (expr) => {
  const r = await envoyer("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
  if (r.result && r.result.exceptionDetails) {
    const d = r.result.exceptionDetails.exception;
    throw new Error(String(d && d.description || "erreur JavaScript dans la page"));
  }
  return r.result && r.result.result ? r.result.result.value : undefined;
};

// Chrome tourne cote Windows : le dossier de telechargement se donne en chemin Windows,
// et on le relit depuis WSL sous /mnt/<lettre>/...
const cheminChrome = process.env.ZONOS_DOSSIER_CHROME || ("C:\\Users\\" + os.userInfo().username + "\\AppData\\Local\\Temp\\zyphra-pont");
const dossier = "/mnt/" + cheminChrome[0].toLowerCase() + "/" + cheminChrome.slice(3).replace(/\\/g, "/");
fs.rmSync(dossier, { recursive: true, force: true });
fs.mkdirSync(dossier, { recursive: true });
const reg = await envoyer("Browser.setDownloadBehavior", { behavior: "allow", downloadPath: cheminChrome, eventsEnabled: true });
if (reg.error) { console.error("telechargement non redirige : " + JSON.stringify(reg.error)); process.exit(4); }

const etat = `(() => {
  const boutons = Array.prototype.slice.call(document.querySelectorAll("button")).map((e) => (e.textContent || "").trim());
  const champ = document.querySelector("textarea.speak-area");
  return JSON.stringify({ stop: boutons.indexOf("Stop") >= 0, speak: boutons.indexOf("Speak") >= 0, champ: champ ? champ.value : null });
})()`;

if ((JSON.parse(String(await ev(etat)))).stop) { console.error("le studio fabrique deja une phrase"); process.exit(5); }

const pose = await ev(`(() => {
  const champ = document.querySelector("textarea.speak-area");
  if (!champ) return "sans-champ";
  const poseur = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
  poseur.call(champ, ${JSON.stringify(texte)});
  champ.dispatchEvent(new Event("input", { bubbles: true }));
  return "ok";
})()`);
if (pose !== "ok") { console.error("champ de texte introuvable dans le studio"); process.exit(5); }

const lance = await ev(`(() => {
  const b = Array.prototype.slice.call(document.querySelectorAll("button")).filter((e) => (e.textContent || "").trim() === "Speak")[0];
  if (!b) return "sans-bouton";
  b.click();
  return "ok";
})()`);
if (lance !== "ok") { console.error("bouton Speak introuvable"); process.exit(5); }

const debut = Date.now();
let vuStop = false;
let fini = false;
while (Date.now() - debut < 170000) {
  pause(400);
  const e = JSON.parse(String(await ev(etat)));
  if (e.stop) vuStop = true;
  else if (vuStop && e.speak) { fini = true; break; }
}
if (!fini) { console.error("la fabrication n'a pas rendu la main en 170 s"); process.exit(6); }

await ev(`(() => {
  const b = Array.prototype.slice.call(document.querySelectorAll("button")).filter((e) => (e.getAttribute("aria-label") || "").indexOf("Export A as WAV") >= 0)[0];
  if (!b) return "sans-export";
  b.click();
  return "ok";
})()`);

let fichier = null;
for (let i = 0; i < 60; i++) {
  pause(300);
  const noms = fs.existsSync(dossier) ? fs.readdirSync(dossier).filter((n) => n.endsWith(".wav")) : [];
  if (noms.length) {
    const p = path.join(dossier, noms[noms.length - 1]);
    const taille = fs.statSync(p).size;
    pause(250);
    if (taille > 20000 && fs.statSync(p).size === taille) { fichier = p; break; }
  }
}
if (!fichier) { console.error("aucun WAV exporte"); process.exit(7); }
fs.copyFileSync(fichier, fichierSortie);
console.log(JSON.stringify({ ok: true, octets: fs.statSync(fichierSortie).size, secondes: Number(((Date.now() - debut) / 1000).toFixed(1)) }));
ws.close();