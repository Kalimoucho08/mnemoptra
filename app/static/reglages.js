/* Le modèle qui écrit — un seul morceau, pour les trois pages.
   Posé le 29/10/2026 : le bouton ne vivait que sur la page du miroir alors que
   le lanceur ouvre le fil écrit. Il se pose donc tout seul, où qu'on soit, et
   il n'y a qu'un seul exemplaire du code à corriger. */
(function () {
  if (window.__miroirReglages) { return; }
  window.__miroirReglages = true;

  var css = [
    '#miroir-reglages-bouton{position:fixed;right:16px;bottom:16px;z-index:40;',
    'background:rgba(18,22,28,.85);color:#c9c5bc;border:1px solid rgba(255,255,255,.14);',
    'border-radius:999px;padding:8px 16px;font-family:Georgia,serif;font-size:13px;',
    'letter-spacing:.04em;cursor:pointer;backdrop-filter:blur(4px)}',
    '#miroir-reglages-bouton:hover{background:rgba(38,44,54,.95);color:#fff}',
    '#miroir-reglages{position:fixed;inset:0;z-index:41;display:flex;align-items:center;',
    'justify-content:center;background:rgba(4,6,9,.82);backdrop-filter:blur(3px)}',
    '#miroir-reglages[hidden]{display:none}',
    '#miroir-reglages-boite{width:min(560px,92vw);max-height:82vh;overflow:auto;',
    'background:#0d1015;border:1px solid rgba(255,255,255,.10);border-radius:14px;',
    'padding:18px 20px;color:#dfe3e8;font-family:Georgia,serif;font-size:13px;',
    'line-height:1.5;text-align:left;box-shadow:0 20px 60px rgba(0,0,0,.5)}',
    '#miroir-reglages-tete{display:flex;justify-content:space-between;align-items:center;',
    'margin-bottom:8px;font-size:11px;letter-spacing:.09em;text-transform:uppercase;opacity:.65}',
    '#miroir-reglages .modele{display:flex;gap:14px;align-items:flex-start;padding:11px 0;',
    'border-top:1px solid rgba(255,255,255,.07)}',
    '#miroir-reglages .modele:first-child{border-top:none}',
    '#miroir-reglages .qui{flex:1;min-width:0}',
    '#miroir-reglages .nom{color:#f2f4f7}',
    '#miroir-reglages .dit{opacity:.6;font-size:12px;margin-top:3px}',
    '#miroir-reglages .quand{opacity:.62;font-size:11px;margin-top:4px}',
    '#miroir-reglages .cote{display:flex;gap:8px;flex-shrink:0}',
    '#miroir-reglages button,#miroir-reglages-bouton{font-family:Georgia,serif}',
    '#miroir-reglages .cote button{font-size:11px;padding:5px 12px;border-radius:999px;',
    'background:rgba(255,255,255,.06);color:#c9c5bc;border:1px solid rgba(255,255,255,.14);',
    'cursor:pointer}',
    '#miroir-reglages .cote button:hover:enabled{background:rgba(255,255,255,.14);color:#fff}',
    '#miroir-reglages .cote button:disabled{opacity:.4;cursor:default}',
    '#miroir-reglages-fermer{background:none;border:none;color:#c9c5bc;font-size:18px;',
    'line-height:1;cursor:pointer;padding:2px 8px}',
    '#miroir-reglages-note{margin-top:14px;min-height:18px;font-size:12px;opacity:.8}'
  ].join('');

  var style = document.createElement('style');
  style.textContent = css;
  document.head.appendChild(style);

  var bouton = document.createElement('button');
  bouton.id = 'miroir-reglages-bouton';
  bouton.type = 'button';
  bouton.textContent = 'modèle';
  bouton.title = "Choisir le modèle qui écrit les réponses";
  document.body.appendChild(bouton);

  var voile = document.createElement('div');
  voile.id = 'miroir-reglages';
  voile.hidden = true;
  voile.innerHTML = '<div id="miroir-reglages-boite" role="dialog" aria-modal="true"'
    + ' aria-label="le modèle qui écrit">'
    + '<div id="miroir-reglages-tete"><span>le modèle qui écrit</span>'
    + '<button id="miroir-reglages-fermer" type="button" title="Fermer">×</button></div>'
    + '<div id="miroir-reglages-liste">je regarde…</div>'
    + '<div id="miroir-reglages-note"></div></div>';
  document.body.appendChild(voile);

  var liste = document.getElementById('miroir-reglages-liste');
  var note = document.getElementById('miroir-reglages-note');

  function ouvrir() {
    voile.hidden = false;
    note.textContent = '';
    liste.textContent = 'je regarde…';
    charger();
  }

  function fermer() { voile.hidden = true; }

  function charger() {
    fetch('/api/modeles').then(function (r) { return r.json(); }).then(function (d) {
      dessiner(d);
      note.textContent = d.force
        ? "le modèle est forcé par une variable d'environnement : ce choix-ci ne s'appliquera pas"
        : '';
    }).catch(function () {
      liste.textContent = "personne n'a répondu : le serveur de Mnemoptra n'est pas joignable";
    });
  }

  function dessiner(d) {
    liste.innerHTML = '';
    (d.modeles || []).forEach(function (m) {
      var ligne = document.createElement('div');
      ligne.className = 'modele';

      var qui = document.createElement('div');
      qui.className = 'qui';
      var nom = document.createElement('div');
      nom.className = 'nom';
      nom.textContent = m.nom;
      var dit = document.createElement('div');
      dit.className = 'dit';
      dit.textContent = m.remarque;
      var quand = document.createElement('div');
      quand.className = 'quand';
      if (m.actif) { quand.textContent = "c'est lui qui répond en ce moment"; }
      else if (!m.cle) { quand.textContent = 'pas de clé « ' + (m.cle_nom || '?') + ' » : à ajouter une fois'; }
      qui.appendChild(nom);
      qui.appendChild(dit);
      qui.appendChild(quand);

      var cote = document.createElement('div');
      cote.className = 'cote';
      var essai = document.createElement('button');
      essai.type = 'button';
      essai.textContent = 'tester';
      essai.onclick = function () { tester(m.identifiant, quand, essai); };
      cote.appendChild(essai);
      if (!m.actif) {
        var prendre = document.createElement('button');
        prendre.type = 'button';
        prendre.textContent = 'utiliser';
        // Un modèle sans clé ne peut pas écrire : le bouton reste éteint et le
        // dit, au lieu de rendre le miroir muet après le clic (29/10/2026).
        prendre.disabled = !!d.force || !m.cle;
        if (m.cle === false) {
          prendre.title = 'aucune clé « ' + (m.cle_nom || '?') + ' » : à ajouter une fois';
        }
        prendre.onclick = function () { choisir(m.identifiant, quand, prendre); };
        cote.appendChild(prendre);
      }

      ligne.appendChild(qui);
      ligne.appendChild(cote);
      liste.appendChild(ligne);
    });
  }

  function tester(identifiant, cible, bouton) {
    bouton.disabled = true;
    cible.textContent = "j'essaie…";
    fetch('/api/modeles/tester', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ modele: identifiant }) })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        bouton.disabled = false;
        cible.textContent = d.ok
          ? 'ça répond en ' + d.ms + ' ms (« ' + d.modele + ' »)'
          : 'ça ne répond pas : ' + d.erreur;
      })
      .catch(function () {
        bouton.disabled = false;
        cible.textContent = "personne n'a répondu à cette adresse";
      });
  }

  function choisir(identifiant, cible, bouton) {
    bouton.disabled = true;
    cible.textContent = 'je change…';
    fetch('/api/modeles/choisir', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ modele: identifiant }) })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (d.ok) { note.textContent = d.message; charger(); return; }
        bouton.disabled = false;
        cible.textContent = 'refusé : ' + (d.erreur || 'raison inconnue');
      })
      .catch(function () {
        bouton.disabled = false;
        cible.textContent = "personne n'a répondu à cette adresse";
      });
  }

  bouton.onclick = ouvrir;
  document.getElementById('miroir-reglages-fermer').onclick = fermer;
  voile.addEventListener('click', function (e) { if (e.target === voile) { fermer(); } });
  window.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !voile.hidden) {
      e.stopPropagation();
      e.preventDefault();
      fermer();
    }
  }, true);
})();
