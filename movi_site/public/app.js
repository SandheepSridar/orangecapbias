const $ = id => document.getElementById(id), D = window.MOVI;
const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };

/* 120 balls: how many are gone when each position first faces */
const overs = $("overs");
for (let b = 1; b <= 120; b++) overs.append(el("i"));
function showPosition(p) {
  const at = D.arrive[p];
  [...overs.children].forEach((n, i) => { n.classList.toggle("gone", i + 1 < at); n.classList.toggle("now", i + 1 === at); });
  $("w-pos").textContent = p; $("w-ball").textContent = at; $("w-left").textContent = 121 - at;
  [...$("picker").children].forEach(b => b.setAttribute("aria-pressed", b.dataset.p == p));
}
Object.keys(D.arrive).forEach(p => {
  const b = el("button", null, p); b.type = "button"; b.dataset.p = p; b.setAttribute("aria-label", `Number ${p}`);
  b.onclick = () => showPosition(p); $("picker").append(b);
});
showPosition(5);

/* season explorer */
const SKILLS = ["Volume", "Efficiency", "Finishing", "Consistency"], motion = !matchMedia("(prefers-reduced-motion: reduce)").matches;
const signed = v => (v < 0 ? "\u2212" : "+") + Math.abs(v).toFixed(2);
function showPlayer(row, btn) {
  document.querySelectorAll("#top8 button").forEach(b => b.setAttribute("aria-pressed", b === btn));
  $("who").textContent = `What made ${row[0]}'s season`;
  $("parts").replaceChildren(...SKILLS.map((s, i) => {
    const v = row[6 + i], li = el("li"), d = el("span", "d"), bar = el("i", v < 0 ? "neg" : ""), w = Math.min(Math.abs(v) / 6 * 100, 75);
    bar.style.width = w + "%"; bar.style.left = (v < 0 ? 25 - w : 25) + "%"; d.append(bar);
    li.append(el("span", null, s), d, el("b", null, signed(v))); return li;
  }));
}
function showSeason(s) {
  const rows = D.seasons[s], max = rows[0][5]; $("season").value = s;
  $("top8").replaceChildren(...rows.map(r => {
    const li = el("li"), b = el("button"), name = el("span"), bar = el("span", "b"), i = el("i");
    b.type = "button"; const stats = el("small"); stats.append(el("span", null, `${r[2]} runs, `), el("span", null, `strike rate ${r[4].toFixed(1)}`));
    name.append(el("strong", null, r[0]), stats);
    i.style.width = Math.max(r[5] / max * 100, 0) + "%"; bar.append(i);
    b.append(name, el("em", null, r[5].toFixed(2)), bar); b.onclick = () => showPlayer(r, b); li.append(b); return li;
  }));
  showPlayer(rows[0], document.querySelector("#top8 button"));
  if (motion && window.gsap) gsap.from("#top8 .b i", { scaleX: 0, duration: .4, stagger: .02, ease: "power2.out" });
}
$("season").onchange = e => showSeason(e.target.value);
document.querySelectorAll("tr[data-season]").forEach(r => {
  const th = r.querySelector("th"), go = () => { showSeason(r.dataset.season); $("explore").scrollIntoView(); };
  r.onclick = go; th.tabIndex = 0; th.setAttribute("aria-label", `${r.dataset.season}, show this season's top eight`);
  th.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } };
});
showSeason($("season").options[0].value);

/* motion: only adds to a page that is already complete */
if (motion && window.gsap && window.ScrollTrigger) {
  gsap.registerPlugin(ScrollTrigger);
  const steps = [1, 3, 5, 7];
  gsap.matchMedia().add("(min-width: 52rem) and (min-height: 48rem)", () => {
    let last;
    ScrollTrigger.create({ trigger: ".wait", start: () => `top ${document.querySelector(".nav").offsetHeight}px`, end: "+=1400", pin: true,
      onUpdate: t => { const p = steps[Math.min(3, Math.floor(t.progress * 4))]; if (p !== last) { last = p; showPosition(p); } },
      onLeave: () => { last = null; showPosition(5); } });
  });
  gsap.from(".hero h1", { y: 40, duration: .8, ease: "power3.out" });
  const grow = (sel, trigger, vars) => gsap.from(sel, { ...vars, ease: "power2.out", scrollTrigger: { trigger, start: "top 80%", once: true } });
  grow(".board tbody", ".board", { opacity: 0, duration: .5 });
  /* overlapping marks move and fade as one group; only transform and opacity change, so nothing re-lays out */
  grow(".sure .bar", ".sure .rows", { scaleX: 0, duration: .6 });
  grow(".pairs", ".pairs", { opacity: 0, duration: .5 });
  const at = n => parseFloat(n.style.left) / 100, track = document.querySelector(".track");
  let width; const measure = () => { width = track.clientWidth; }; measure(); ScrollTrigger.addEventListener("refresh", measure);
  grow(".track .m", ".pairs", { x: (i, n) => (at(n.previousElementSibling) - at(n)) * width, duration: .6 });
  addEventListener("load", () => ScrollTrigger.refresh());
}
