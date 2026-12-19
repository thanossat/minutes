/*
 * nav.js — κοινή λίστα projects για την μπάρα πλοήγησης του dashboard.
 *
 * Κάθε σελίδα έχει <div class="nav">…</div> και ακριβώς μετά: <script src="nav.js"></script>
 * (ή "../nav.js" από υποφάκελο). Το script ΜΟΝΟ προσθέτει όσα projects λείπουν από την μπάρα
 * και σημαδεύει την τρέχουσα σελίδα· δεν σβήνει ούτε αλλάζει τα στατικά links της σελίδας.
 *
 * Αφαίρεση project: σβήσε τη γραμμή του εδώ + τα αρχεία του (βλ. PROJECTS.md).
 * Προσθήκη project: μία γραμμή εδώ. Οι διαδρομές είναι σχετικές με τη ρίζα του site.
 */
(function () {
  var PROJECTS = [
    { href: "middle-x.html", label: "Middle + Χ" },
    { href: "fav-o05.html", label: "Φαβορί O0.5" },
    { href: "stake/", label: "Stake" },
  ];
  var me = document.currentScript;
  var root = me ? me.src.replace(/nav\.js(\?.*)?$/, "") : "";
  var navs = document.querySelectorAll(".nav");
  var nav = navs[navs.length - 1];
  if (!nav || !root) return;
  var here = location.href.split(/[?#]/)[0].replace(/index\.html$/, "");
  var have = {};
  Array.prototype.forEach.call(nav.querySelectorAll("a[href]"), function (a) {
    have[a.href.replace(/index\.html$/, "")] = a;
  });
  PROJECTS.forEach(function (p) {
    var url = new URL(p.href, root).href.replace(/index\.html$/, "");
    var a = have[url];
    if (!a) {
      a = document.createElement("a");
      a.href = url;
      a.textContent = p.label;
      nav.appendChild(a);
    }
    if (url === here) a.className = "on";
  });
})();
