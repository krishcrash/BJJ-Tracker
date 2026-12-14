/* Move picker: searchable position > sub-position > move list with recents.
   Picker.open({title, onPick(node|null)}) — node is null when "own words" is chosen. */
(function () {
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  let data = { nodes: [], recents: [], openSps: {}, coach: {} };
  let byId = new Map();
  let opts = {};
  const dlg = () => document.getElementById("picker");

  function setData(d) {
    data = d;
    byId = new Map(d.nodes.map((n) => [n.id, n]));
    childrenOf = new Map();
    for (const n of d.nodes) {
      const k = n.parent_id && byId.has(n.parent_id) ? n.parent_id : 0;
      if (!childrenOf.has(k)) childrenOf.set(k, []);
      childrenOf.get(k).push(n);
    }
  }
  let childrenOf = new Map();

  function ancestors(id) {
    const out = [];
    let n = byId.get(id);
    while (n && n.parent_id && byId.has(n.parent_id) && !out.includes(n.parent_id)) {
      out.push(n.parent_id);
      n = byId.get(n.parent_id);
    }
    return out;
  }
  /** open sticking points on this node and the positions above it */
  function spsFor(id) {
    if (!id) return [];
    const out = [];
    for (const nid of [id, ...ancestors(id)]) for (const sp of data.openSps[nid] || []) out.push({ ...sp, where: byId.get(nid)?.name });
    return out;
  }
  function coachFor(id) {
    if (!id) return [];
    const out = [];
    for (const nid of [id, ...ancestors(id)]) for (const q of data.coach[nid] || []) out.push({ ...q, where: byId.get(nid)?.name });
    return out;
  }

  function badges(n) {
    let b = "";
    if (n.starred) b += '<span class="badge star" title="Part of my game">★</span>';
    const sps = (data.openSps[n.id] || []).length;
    if (sps) b += `<span class="badge warn" title="Open sticking points">${sps} stuck</span>`;
    const qs = (data.coach[n.id] || []).length;
    if (qs) b += `<span class="badge info" title="Coach questions">${qs} coach</span>`;
    if (n.gi_mode !== "both") b += `<span class="badge">${n.gi_mode === "gi" ? "gi" : "no-gi"}</span>`;
    return b;
  }

  function row(n) {
    return `<button type="button" class="pick" data-id="${n.id}">
      <span class="pick-name">${esc(n.name)} ${badges(n)}</span>
      ${n.description ? `<span class="pick-desc">${esc(n.description)}</span>` : ""}</button>`;
  }

  function tree(parent) {
    return (childrenOf.get(parent) || []).map((n) => {
      const kids = childrenOf.get(n.id);
      if (!kids || !kids.length) return row(n);
      return `<details class="pick-group"><summary><span class="pick-name">${esc(n.name)} ${badges(n)}</span>
        <button type="button" class="use" data-id="${n.id}">use</button></summary>
        ${n.description ? `<p class="pick-desc">${esc(n.description)}</p>` : ""}
        <div class="pick-kids">${tree(n.id)}</div></details>`;
    }).join("");
  }

  function search(q) {
    const toks = q.toLowerCase().split(/\s+/).filter(Boolean);
    const scored = [];
    for (const n of data.nodes) {
      const hay = (n.path + " " + n.description).toLowerCase();
      if (!toks.every((t) => hay.includes(t))) continue;
      const name = n.name.toLowerCase();
      let score = 0;
      for (const t of toks) score += name.includes(t) ? (name.startsWith(t) ? 3 : 2) : n.path.toLowerCase().includes(t) ? 1 : 0;
      scored.push([score, n]);
    }
    scored.sort((a, b) => b[0] - a[0] || a[1].path.localeCompare(b[1].path));
    if (!scored.length) return `<p class="muted pad">No match. Use "my own words" above, or add it below.</p>`;
    return scored.slice(0, 60).map(([, n]) => `<button type="button" class="pick" data-id="${n.id}">
      <span class="pick-name">${esc(n.name)} ${badges(n)}</span>
      <span class="pick-path">${esc(n.path)}</span>
      ${n.description ? `<span class="pick-desc">${esc(n.description)}</span>` : ""}</button>`).join("");
  }

  function render() {
    const q = document.getElementById("picker-q").value.trim();
    document.getElementById("picker-body").innerHTML = q ? search(q) : tree(0);
    const rec = document.getElementById("picker-recent");
    const recents = data.recents.map((id) => byId.get(id)).filter(Boolean);
    rec.innerHTML = q || !recents.length ? "" :
      `<span class="muted small">Recent:</span>` + recents.map((n) => `<button type="button" class="chip pick-chip" data-id="${n.id}">${esc(n.name)}</button>`).join("");
    const sel = document.getElementById("pa-parent");
    sel.innerHTML = `<option value="">— top level (new position) —</option>` +
      data.nodes.filter((n) => n.kind !== "move").map((n) => `<option value="${n.id}">${esc(n.path)}</option>`).join("");
  }

  function choose(node) {
    dlg().close();
    if (opts.onPick) opts.onPick(node);
  }

  function open(o) {
    opts = o || {};
    document.getElementById("picker-q").value = "";
    document.getElementById("picker-words").hidden = opts.allowWords === false;
    render();
    dlg().showModal();
    document.getElementById("picker-body").scrollTop = 0;
  }

  document.addEventListener("DOMContentLoaded", () => {
    const d = dlg();
    if (!d) return;
    document.getElementById("picker-q").addEventListener("input", render);
    document.getElementById("picker-close").addEventListener("click", () => d.close());
    document.getElementById("picker-words").addEventListener("click", () => choose(null));
    d.addEventListener("click", (e) => {
      const t = e.target.closest("[data-id]");
      if (t && d.contains(t)) {
        e.preventDefault();
        choose(byId.get(+t.dataset.id));
      }
    });
    document.getElementById("pa-save").addEventListener("click", async () => {
      const name = document.getElementById("pa-name").value.trim();
      const parent = document.getElementById("pa-parent").value;
      const err = document.getElementById("pa-error");
      err.textContent = "";
      if (!name) { err.textContent = "Give it a name."; return; }
      const parentNode = byId.get(+parent);
      const kind = !parent ? "position" : parentNode.kind === "position" ? "subposition" : "move";
      const res = await fetch("/api/nodes", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, parent_id: parent || null, kind, description: document.getElementById("pa-desc").value }) });
      const body = await res.json();
      if (!res.ok) { err.textContent = body.error || "Could not add."; return; }
      const { id, ...pd } = body;
      setData(pd);
      document.getElementById("pa-name").value = "";
      document.getElementById("pa-desc").value = "";
      choose(byId.get(id));
    });
  });

  window.Picker = { open, setData, get data() { return data; }, node: (id) => byId.get(id), spsFor, coachFor, esc };
})();
