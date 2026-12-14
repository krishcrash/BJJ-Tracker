/* Moves page: pan/zoom for the diagram; sort + filter for the table. */
(function () {
  // ---------------------------------------------------------------- diagram
  const wrap = document.getElementById("diagram");
  const svg = wrap && wrap.querySelector("svg.diagram");
  if (svg) {
    const W = +svg.getAttribute("width"), H = +svg.getAttribute("height");
    let s = 1, tx = 0, ty = 0;
    const apply = () => { svg.style.transform = `translate(${tx}px,${ty}px) scale(${s})`; };
    const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
    const FX = +svg.dataset.fx || 0, FY = +svg.dataset.fy || H / 2;
    function fit() { // the whole diagram
      const r = wrap.getBoundingClientRect();
      s = clamp(Math.min((r.width - 16) / W, (r.height - 40) / H), 0.15, 1.1);
      tx = (r.width - W * s) / 2; ty = Math.max(8, (r.height - 30 - H * s) / 2);
      apply();
    }
    function start() { // readable: whole thing if it fits at a decent size, else zoom in on the main box
      const r = wrap.getBoundingClientRect();
      const f = Math.min((r.width - 16) / W, (r.height - 40) / H);
      if (f >= 0.8) return fit();
      s = 0.85;
      tx = Math.min(16, r.width * 0.3 - FX * s);
      ty = r.height / 2 - 20 - FY * s;
      apply();
    }
    function zoomAt(f, cx, cy) {
      const ns = clamp(s * f, 0.2, 3);
      tx = cx - (cx - tx) * (ns / s); ty = cy - (cy - ty) * (ns / s); s = ns; apply();
    }
    const pts = new Map();
    let moved = false, startDist = 0, startS = 1;
    wrap.addEventListener("pointerdown", (e) => {
      if (e.target.closest(".diagram-ctrl")) return;
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      moved = false;
      if (pts.size === 2) { const [a, b] = [...pts.values()]; startDist = Math.hypot(a.x - b.x, a.y - b.y); startS = s; }
    });
    wrap.addEventListener("pointermove", (e) => {
      if (!pts.has(e.pointerId)) return;
      const p = pts.get(e.pointerId), dx = e.clientX - p.x, dy = e.clientY - p.y;
      if (pts.size === 1) {
        if (!moved && Math.hypot(dx, dy) < 6) return;
        if (!moved) { moved = true; wrap.setPointerCapture(e.pointerId); wrap.classList.add("dragging"); }
        tx += dx; ty += dy; apply();
      }
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pts.size === 2) {
        moved = true;
        const [a, b] = [...pts.values()], r = wrap.getBoundingClientRect();
        const d = Math.hypot(a.x - b.x, a.y - b.y);
        zoomAt((startS * d / startDist) / s, (a.x + b.x) / 2 - r.left, (a.y + b.y) / 2 - r.top);
      }
    });
    const end = (e) => { pts.delete(e.pointerId); if (!pts.size) wrap.classList.remove("dragging"); };
    wrap.addEventListener("pointerup", end);
    wrap.addEventListener("pointercancel", end);
    // a drag must not count as a tap on a box
    wrap.addEventListener("click", (e) => { if (moved) { e.preventDefault(); e.stopPropagation(); moved = false; } }, true);
    wrap.addEventListener("wheel", (e) => {
      e.preventDefault();
      const r = wrap.getBoundingClientRect();
      zoomAt(e.deltaY < 0 ? 1.12 : 1 / 1.12, e.clientX - r.left, e.clientY - r.top);
    }, { passive: false });
    wrap.querySelectorAll("[data-zoom]").forEach((b) => b.addEventListener("click", () => {
      const r = wrap.getBoundingClientRect();
      if (b.dataset.zoom === "fit") fit(); else zoomAt(b.dataset.zoom === "in" ? 1.25 : 0.8, r.width / 2, r.height / 2);
    }));
    start();
  }

  // ---------------------------------------------------------------- table
  const table = document.getElementById("mtable");
  if (!table) return;
  const tbody = table.tBodies[0];
  let sortKey = null, dir = 1;
  const original = [...tbody.rows];
  const q = document.getElementById("mt-q");
  const hide = document.getElementById("mt-hide");
  function filter() {
    const t = q.value.trim().toLowerCase();
    let lastGrp = null, shownInGrp = 0;
    const closeGrp = () => { if (lastGrp) lastGrp.hidden = !!t || !shownInGrp || sortKey && sortKey !== "name"; };
    for (const r of [...tbody.rows]) {
      if (r.classList.contains("grp")) { closeGrp(); lastGrp = r; shownInGrp = 0; continue; }
      r.hidden = (t && !(r.dataset.name || "").includes(t)) || (hide.checked && r.dataset.empty === "1");
      if (!r.hidden) shownInGrp++;
    }
    closeGrp();
  }
  q.addEventListener("input", filter);
  hide.addEventListener("change", filter);
  table.querySelectorAll("th[data-sort]").forEach((th) => th.addEventListener("click", () => {
    const k = th.dataset.sort;
    if (sortKey === k) dir = -dir; else { sortKey = k; dir = k === "name" ? 1 : -1; }
    table.querySelectorAll("th").forEach((h) => h.classList.remove("asc", "desc"));
    th.classList.add(dir > 0 ? "asc" : "desc");
    if (k === "name") { // back to grouped order
      original.forEach((r) => tbody.appendChild(r));
      if (dir < 0) original.slice().reverse().forEach((r) => tbody.appendChild(r));
      return filter();
    }
    const rows = original.filter((r) => !r.classList.contains("grp"));
    original.filter((r) => r.classList.contains("grp")).forEach((r) => (r.hidden = true));
    rows.sort((a, b) => {
      const va = a.dataset[k], vb = b.dataset[k];
      if (k === "last") return dir * (va || "").localeCompare(vb || "");
      return dir * ((+va) - (+vb));
    });
    rows.forEach((r) => tbody.appendChild(r));
    filter();
  }));
  filter();
})();
