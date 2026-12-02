/* Les orbes de matière — dessinés en 2D, à côté des deux orbes de tissu (WebGL).
   Chaque entrée : cle, nom, dessin(ctx, t, L, rgb).
   rgb est la couleur de l'état courant (veille, écoute, réflexion, parole). */
(function () {
  "use strict";

  var grain = null;
  function preparerGrain() {
    if (grain) return grain;
    grain = document.createElement("canvas");
    grain.width = grain.height = 128;
    var g = grain.getContext("2d"), d = g.createImageData(128, 128);
    for (var i = 0; i < d.data.length; i += 4) {
      var v = 128 + (Math.random() - .5) * 70;
      d.data[i] = d.data[i + 1] = d.data[i + 2] = v;
      d.data[i + 3] = 255;
    }
    g.putImageData(d, 0, 0);
    return grain;
  }
  function rgba(c, a) { return "rgba(" + (c[0] | 0) + "," + (c[1] | 0) + "," + (c[2] | 0) + "," + a + ")"; }
  function poserGrain(x, L) {
    var motif = preparerGrain();
    x.save();
    x.globalAlpha = .05;
    x.globalCompositeOperation = "overlay";
    x.fillStyle = x.createPattern(motif, "repeat");
    x.fillRect(0, 0, L, L);
    x.restore();
  }
  function halo(x, cx, cy, r, c, force) {
    x.save();
    x.globalCompositeOperation = "lighter";
    var g = x.createRadialGradient(cx, cy, r * .05, cx, cy, r);
    g.addColorStop(0, rgba(c, .55 * force));
    g.addColorStop(.45, rgba(c, .18 * force));
    g.addColorStop(1, rgba(c, 0));
    x.fillStyle = g;
    x.fillRect(0, 0, x.canvas.width, x.canvas.height);
    x.restore();
  }

  var ORBES_MATIERE = [
  { cle: "noyau", nom: "noyau liquide",
    dessin: function (x, t, L, c) {
      var R = L * .27, cx = L / 2, cy = L / 2;
      halo(x, cx, cy, R * 2.9, c, 1);
      x.beginPath();
      for (var i = 0; i <= 90; i++) {
        var a = i / 90 * Math.PI * 2;
        var r = R * (1 + .035 * Math.sin(3 * a + t * 1.05) + .022 * Math.sin(5 * a - t * .75) + .012 * Math.sin(8 * a + t * 1.7));
        var px = cx + Math.cos(a) * r, py = cy + Math.sin(a) * r;
        if (i) x.lineTo(px, py); else x.moveTo(px, py);
      }
      x.closePath();
      var verre = x.createRadialGradient(cx - R * .3, cy - R * .34, R * .08, cx, cy, R * 1.02);
      verre.addColorStop(0, "rgba(255,255,255,.55)");
      verre.addColorStop(.22, rgba(c, .55));
      verre.addColorStop(.62, rgba([c[0] * .45, c[1] * .5, c[2] * .6], .55));
      verre.addColorStop(1, "rgba(3,7,11,.92)");
      x.fillStyle = verre;
      x.fill();
      var hx = cx + Math.cos(t * .55) * R * .14, hy = cy + Math.sin(t * .47) * R * .11;
      var coeur = x.createRadialGradient(hx, hy, 1, hx, hy, R * .62);
      coeur.addColorStop(0, "rgba(255,255,255,.95)");
      coeur.addColorStop(.3, rgba(c, .8));
      coeur.addColorStop(1, rgba(c, 0));
      x.globalCompositeOperation = "lighter";
      x.fillStyle = coeur;
      x.beginPath(); x.arc(hx, hy, R * .62, 0, 7); x.fill();
      x.globalCompositeOperation = "source-over";
      x.beginPath(); x.arc(cx, cy, R * .86, .55, 2.1);
      x.strokeStyle = rgba(c, .5);
      x.lineWidth = R * .06;
      x.filter = "blur(" + (R * .05) + "px)";
      x.stroke();
      x.filter = "none";
      x.save();
      x.globalCompositeOperation = "lighter";
      var ref = x.createRadialGradient(cx - R * .42, cy - R * .46, 1, cx - R * .42, cy - R * .46, R * .34);
      ref.addColorStop(0, "rgba(255,255,255,.9)");
      ref.addColorStop(1, "rgba(255,255,255,0)");
      x.fillStyle = ref;
      x.beginPath(); x.arc(cx - R * .42, cy - R * .46, R * .34, 0, 7); x.fill();
      x.restore();
      x.save();
      x.globalCompositeOperation = "lighter";
      x.filter = "blur(6px)";
      x.beginPath(); x.ellipse(cx, cy + R * 1.32, R * .85, R * .09, 0, 0, 7);
      x.fillStyle = rgba(c, .22);
      x.fill();
      x.restore();
      poserGrain(x, L);
    } },

  { cle: "nuee", nom: "nuée",
    dessin: function (x, t, L, c) {
      var cx = L / 2, cy = L / 2, R = L * .36;
      halo(x, cx, cy, R * 2.2, c, .8);
      var couches = [
        { n: 170, r: .95, taille: 1.25, alpha: .28, flou: 2.4, vitesse: .16 },
        { n: 220, r: .62, taille: 1.5, alpha: .5, flou: .6, vitesse: .26 },
        { n: 120, r: .34, taille: 1.9, alpha: .8, flou: 0, vitesse: .4 }
      ];
      x.save();
      x.globalCompositeOperation = "lighter";
      couches.forEach(function (couche, k) {
        if (couche.flou) x.filter = "blur(" + couche.flou + "px)";
        for (var i = 0; i < couche.n; i++) {
          var a = i * 2.399963 + t * couche.vitesse * (k % 2 ? -1 : 1);
          var d = Math.sqrt(i / couche.n) * R * couche.r;
          var z = Math.sin(i * 1.7 + t * .6 + k);
          var px = cx + Math.cos(a) * d * (1 + .1 * z), py = cy + Math.sin(a) * d * .9 * (1 + .1 * z);
          var proche = 1 - d / (R * couche.r);
          x.beginPath();
          x.arc(px, py, couche.taille * (.7 + .5 * Math.abs(z)), 0, 7);
          x.fillStyle = rgba(c, couche.alpha * (.35 + .65 * proche));
          x.fill();
        }
        x.filter = "none";
      });
      var noyau = x.createRadialGradient(cx, cy, 1, cx, cy, R * .34);
      noyau.addColorStop(0, "rgba(255,255,255,.55)");
      noyau.addColorStop(1, rgba(c, 0));
      x.fillStyle = noyau;
      x.beginPath(); x.arc(cx, cy, R * .34, 0, 7); x.fill();
      x.restore();
      poserGrain(x, L);
    } },

  { cle: "double", nom: "le double",
    dessin: function (x, t, L, c) {
      var R = L * .155, a = t * .42;
      var p1 = [L * .40 + Math.cos(a) * L * .085, L * .50 + Math.sin(a) * L * .045];
      var p2 = [L * .62 + Math.cos(a + 2.3) * L * .075, L * .52 + Math.sin(a + 2.3) * L * .075 * .73];
      halo(x, p1[0], p1[1], R * 3.2, c, 1);
      halo(x, p2[0], p2[1], R * 2.4, c, .6);
      var fil = x.createLinearGradient(p1[0], p1[1], p2[0], p2[1]);
      fil.addColorStop(0, rgba(c, .55));
      fil.addColorStop(.5, "rgba(255,255,255,.35)");
      fil.addColorStop(1, rgba(c, .35));
      x.save();
      x.globalCompositeOperation = "lighter";
      x.filter = "blur(1.6px)";
      x.beginPath();
      x.moveTo(p1[0], p1[1]);
      x.quadraticCurveTo((p1[0] + p2[0]) / 2, Math.min(p1[1], p2[1]) - L * .05, p2[0], p2[1]);
      x.strokeStyle = fil;
      x.lineWidth = 1.3;
      x.stroke();
      x.restore();
      x.save();
      x.globalCompositeOperation = "lighter";
      for (var k = 1; k < 14; k++) {
        var b = a - k * .09;
        var anciens = [
          [L * .40 + Math.cos(b) * L * .085, L * .50 + Math.sin(b) * L * .045],
          [L * .62 + Math.cos(b + 2.3) * L * .075, L * .52 + Math.sin(b + 2.3) * L * .075 * .73]
        ];
        anciens.forEach(function (p) {
          x.beginPath();
          x.arc(p[0], p[1], R * .12 * (1 - k / 14), 0, 7);
          x.fillStyle = rgba(c, .10 * (1 - k / 14));
          x.fill();
        });
      }
      x.restore();
      [[p1, 1], [p2, .62]].forEach(function (s) {
        var p = s[0], f = s[1];
        var corps = x.createRadialGradient(p[0] - R * .35, p[1] - R * .38, 1, p[0], p[1], R);
        corps.addColorStop(0, "rgba(255,255,255," + (.95 * f) + ")");
        corps.addColorStop(.35, rgba(c, .85 * f));
        corps.addColorStop(1, "rgba(5,9,14,.85)");
        x.beginPath(); x.arc(p[0], p[1], R, 0, 7);
        x.fillStyle = corps; x.fill();
      });
      poserGrain(x, L);
    } },

  { cle: "bulle", nom: "bulle de savon",
    dessin: function (x, t, L, c) {
      var R = L * .29, cx = L / 2, cy = L / 2;
      halo(x, cx, cy, R * 2.6, c, .55);
      var base = x.createRadialGradient(cx - R * .3, cy - R * .35, R * .1, cx, cy, R);
      base.addColorStop(0, "rgba(255,255,255,.10)");
      base.addColorStop(.7, rgba(c, .16));
      base.addColorStop(1, rgba(c, .30));
      x.beginPath(); x.arc(cx, cy, R, 0, 7);
      x.fillStyle = base; x.fill();
      x.save();
      x.globalCompositeOperation = "lighter";
      for (var k = 0; k < 9; k++) {
        var teinte = 190 + Math.sin(t * .5 + k * .7) * 80;
        x.beginPath();
        x.arc(cx, cy, R * (.42 + .06 * k) + Math.sin(t * .8 + k) * 1.2, 0, 7);
        x.strokeStyle = "hsla(" + (teinte | 0) + ",85%,68%," + (.05 + .035 * (9 - k)) + ")";
        x.lineWidth = R * .09;
        x.filter = "blur(2px)";
        x.stroke();
      }
      x.filter = "none";
      [[-.4, -.44, .16, .85], [.34, .30, .09, .5]].forEach(function (r) {
        var g = x.createRadialGradient(cx + R * r[0], cy + R * r[1], 1, cx + R * r[0], cy + R * r[1], R * r[2] * 2.2);
        g.addColorStop(0, "rgba(255,255,255," + r[3] + ")");
        g.addColorStop(1, "rgba(255,255,255,0)");
        x.beginPath(); x.arc(cx + R * r[0], cy + R * r[1], R * r[2] * 2.2, 0, 7);
        x.fillStyle = g; x.fill();
      });
      x.restore();
      poserGrain(x, L);
    } },

  { cle: "perle", nom: "perle",
    dessin: function (x, t, L, c) {
      var R = L * .27, cx = L / 2, cy = L / 2;
      halo(x, cx, cy, R * 2.4, c, .45);
      var corps = x.createRadialGradient(cx - R * .3, cy - R * .34, R * .05, cx, cy, R);
      corps.addColorStop(0, "rgba(252,250,244,.95)");
      corps.addColorStop(.32, "rgba(226,224,214,.85)");
      corps.addColorStop(.66, rgba([c[0] * .5 + 120, c[1] * .5 + 118, c[2] * .5 + 124], .75));
      corps.addColorStop(1, "rgba(18,24,30,.9)");
      x.beginPath(); x.arc(cx, cy, R, 0, 7);
      x.fillStyle = corps; x.fill();
      x.save();
      x.globalCompositeOperation = "lighter";
      for (var k = 0; k < 4; k++) {
        var dx = cx + Math.cos(t * .3 + k) * R * .1, dy = cy + Math.sin(t * .3 + k) * R * .1;
        var rr = R * (.5 - k * .08);
        var g = x.createRadialGradient(dx, dy, 1, dx, dy, rr);
        g.addColorStop(0, rgba(c, .10));
        g.addColorStop(1, rgba(c, 0));
        x.beginPath(); x.arc(cx, cy, rr, 0, 7);
        x.fillStyle = g; x.fill();
      }
      var sheen = x.createLinearGradient(cx - R, cy - R, cx + R * .4, cy + R * .8);
      sheen.addColorStop(0, "rgba(255,255,255,0)");
      sheen.addColorStop(.45, "rgba(255,255,255,.22)");
      sheen.addColorStop(1, "rgba(255,255,255,0)");
      x.beginPath(); x.arc(cx, cy, R * .98, 0, 7);
      x.fillStyle = sheen; x.fill();
      x.restore();
      poserGrain(x, L);
    } },

  { cle: "venise", nom: "verre de Venise",
    dessin: function (x, t, L, c) {
      var R = L * .27, cx = L / 2, cy = L / 2;
      halo(x, cx, cy, R * 2.6, [Math.min(255, c[0] + 40), c[1] * .8 + 20, c[2] * .6], .8);
      x.beginPath(); x.arc(cx, cy, R, 0, 7);
      var verre = x.createRadialGradient(cx, cy, R * .55, cx, cy, R);
      verre.addColorStop(0, "rgba(120,170,200,.06)");
      verre.addColorStop(.82, "rgba(150,200,230,.16)");
      verre.addColorStop(1, "rgba(210,240,255,.42)");
      x.fillStyle = verre; x.fill();
      var battement = .9 + .1 * Math.sin(t * 1.7);
      var lave = x.createRadialGradient(cx, cy + R * .05, 1, cx, cy + R * .05, R * .6 * battement);
      lave.addColorStop(0, "rgba(255,246,214,.95)");
      lave.addColorStop(.35, "rgba(255,186,92,.85)");
      lave.addColorStop(.7, rgba([c[0] * .8, c[1] * .3, 60], .55));
      lave.addColorStop(1, "rgba(60,18,6,0)");
      x.beginPath(); x.arc(cx, cy + R * .05, R * .78, 0, 7);
      x.fillStyle = lave; x.fill();
      x.beginPath(); x.arc(cx, cy, R, 0, 7);
      var voile = x.createRadialGradient(cx - R * .3, cy - R * .4, R * .1, cx, cy, R);
      voile.addColorStop(0, "rgba(255,255,255,.14)");
      voile.addColorStop(.6, "rgba(160,200,225,.05)");
      voile.addColorStop(1, "rgba(10,16,22,.55)");
      x.fillStyle = voile; x.fill();
      x.beginPath(); x.arc(cx, cy, R * .96, 3.7, 5.5);
      x.strokeStyle = "rgba(230,248,255,.65)";
      x.lineWidth = 1.4;
      x.filter = "blur(1px)";
      x.stroke();
      x.filter = "none";
      poserGrain(x, L);
    } },

  { cle: "aurore", nom: "aurore",
    dessin: function (x, t, L, c) {
      var cx = L / 2;
      x.save();
      x.globalCompositeOperation = "lighter";
      for (var k = 0; k < 5; k++) {
        var decalage = k * L * .035 - L * .07;
        var teinte = [c[0] * (.8 + .2 * Math.sin(k)), c[1] * (.85 + .15 * Math.cos(k * 1.3)), c[2]];
        x.beginPath();
        x.moveTo(cx - L * .3 + decalage, L * .82);
        x.bezierCurveTo(cx - L * .24 + decalage, L * .55,
                        cx - L * .12 + decalage + Math.sin(t * .5 + k) * L * .06, L * .34,
                        cx + Math.cos(t * .4 + k * .9) * L * .10 + decalage, L * .16 + k * L * .012);
        x.bezierCurveTo(cx + L * .12 + decalage, L * .34,
                        cx + L * .22 + decalage, L * .58,
                        cx + L * .30 + decalage, L * .84);
        var g = x.createLinearGradient(cx - L * .2, L * .85, cx, L * .15);
        g.addColorStop(0, rgba(teinte, 0));
        g.addColorStop(.45, rgba(teinte, .16));
        g.addColorStop(.75, rgba([Math.min(255, teinte[0] + 40), Math.min(255, teinte[1] + 30), teinte[2]], .30));
        g.addColorStop(1, rgba(teinte, 0));
        x.strokeStyle = g;
        x.lineWidth = 2.2 + k * .6;
        x.filter = "blur(" + (1.2 + k * .5) + "px)";
        x.stroke();
      }
      x.filter = "none";
      var coeur = x.createRadialGradient(cx, L * .7, 1, cx, L * .7, L * .3);
      coeur.addColorStop(0, rgba(c, .30));
      coeur.addColorStop(1, rgba(c, 0));
      x.fillStyle = coeur;
      x.beginPath(); x.arc(cx, L * .7, L * .3, 0, 7); x.fill();
      x.restore();
      poserGrain(x, L);
    } }
  ];

  window.ORBES_MATIERE = ORBES_MATIERE;
})();
