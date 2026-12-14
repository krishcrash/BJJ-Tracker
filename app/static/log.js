/* Log-session form. State lives in JS, is autosaved to localStorage as a draft,
   and is posted as JSON on save. */
(function () {
  const B = window.BJJ;
  Picker.setData(B.picker);
  const esc = Picker.esc;
  const form = document.getElementById("log-form");
  const draftKey = "bjj-draft-" + (B.session.id || "new");

  const GOALS = ["sweep", "pass", "escape", "submit", "takedown", "retain"];
  let keySeq = 0;
  const newKey = () => "k" + ++keySeq + "-" + Date.now();

  let state = {
    session: { ...B.session },
    items: B.items.map((it) => ({ ...it, key: newKey(), open: false })),
  };
  const initialJSON = JSON.stringify(serialise());

  // ------------------------------------------------------------------ helpers
  function serialise() {
    return {
      ...state.session,
      items: state.items.map(({ key, open, _spChanged, ...rest }) => rest),
    };
  }
  function blankItem(part, extra) {
    return { key: newKey(), id: null, part, sub: 0, outcome: null, node_id: null, description: "", struggle: "",
      note: "", side: null, goal: null, opened_up: "", copied_from_item_id: null, sp_id: null, open: false, ...extra };
  }
  const find = (key) => state.items.find((i) => i.key === key);
  const needsSp = (it) => it.outcome === "bad" || (it.struggle || "").trim() !== "";

  function title(it) {
    const n = it.node_id && Picker.node(it.node_id);
    if (n) return `<span class="it-name">${esc(n.name)}</span><span class="it-path">${esc(n.path.split(" > ").slice(0, -1).join(" › "))}</span>`
      + (it.description ? `<span class="it-words">“${esc(it.description)}”</span>` : "");
    if (it.description) return `<span class="it-words main">“${esc(it.description)}”</span><span class="it-path">no move linked yet</span>`;
    if (it.struggle) return `<span class="it-words main">${esc(it.struggle)}</span>`;
    return `<span class="muted">Describe it…</span>`;
  }

  const SVG = (d) => `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
  const I_CHECK = SVG('<path d="m5 12.5 4.5 4.5L19 7.5"/>'), I_X = SVG('<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>');
  function outcomeButtons(it) {
    const [g, b] = it.part === "drill" ? ["Went well", "Struggled"] : it.sub ? ["Landed", "Conceded"] : ["Went well", "Went poorly"];
    return `<div class="oc" role="group" aria-label="Outcome">
      <button type="button" class="oc-good ${it.outcome === "good" ? "on" : ""}" data-act="outcome" data-v="good" aria-pressed="${it.outcome === "good"}" aria-label="${g}" title="${g}">${I_CHECK}</button>
      <button type="button" class="oc-bad ${it.outcome === "bad" ? "on" : ""}" data-act="outcome" data-v="bad" aria-pressed="${it.outcome === "bad"}" aria-label="${b}" title="${b}">${I_X}</button></div>`;
  }

  function chips(it, field, values, labels) {
    return `<div class="chips">` + values.map((v, i) =>
      `<button type="button" class="chip ${it[field] === v ? "on" : ""}" data-act="chip" data-field="${field}" data-v="${v}" aria-pressed="${it[field] === v}">${labels ? labels[i] : v}</button>`).join("") + `</div>`;
  }

  function spBlock(it) {
    if (it.id && it.sp_id && !it._spChanged) {
      return `<p class="sp-linked">Linked to a sticking point · <a href="/sticking/${it.sp_id}" target="_blank">view</a></p>`;
    }
    const open = Picker.spsFor(it.node_id);
    if (!needsSp(it)) {
      return open.length ? `<div class="sp-open"><b>Open sticking points here:</b><ul>${open.map((s) => `<li>${esc(s.title)} <span class="muted small">(${s.status})</span></li>`).join("")}</ul></div>` : "";
    }
    if (!open.length) return `<p class="sp-note">Will be saved as a new sticking point.</p>`;
    return `<fieldset class="sp-choose"><legend>Same as an open sticking point?</legend>
      ${open.map((s) => `<label class="radio"><input type="radio" name="sp-${it.key}" data-act="sp" value="${s.id}" ${it.sp_id == s.id ? "checked" : ""}>
        <span>Same issue: ${esc(s.title)}<span class="tiny muted" style="display:block">${esc(s.where)} · ${s.status}</span></span></label>`).join("")}
      <label class="radio"><input type="radio" name="sp-${it.key}" data-act="sp" value="" ${!it.sp_id ? "checked" : ""}> No, a new sticking point</label></fieldset>`;
  }

  function coachBlock(it) {
    const qs = Picker.coachFor(it.node_id);
    if (!qs.length) return "";
    return `<div class="coach-mini"><b>Coach notes</b>${qs.map((q) => `<p><span class="q">Q: ${esc(q.q)}</span>${q.a ? `<br><span class="a">A: ${esc(q.a)}</span>` : ' <span class="muted small">(no answer yet)</span>'}</p>`).join("")}</div>`;
  }

  function itemHTML(it) {
    const spCount = Picker.spsFor(it.node_id).length;
    const cls = ["item", it.outcome ? "oc-" + it.outcome : "", it.open ? "open" : "", needsSp(it) ? "has-sp" : ""].join(" ");
    return `<div class="${cls}" data-key="${it.key}">
      <div class="item-head">
        <button type="button" class="item-title" data-act="toggle" aria-expanded="${it.open}">${title(it)}
          ${it.struggle && !it.open ? `<span class="it-struggle">Struggled with: ${esc(it.struggle)}</span>` : ""}
          ${spCount && !it.open ? `<span class="it-path">${spCount} open sticking point${spCount > 1 ? "s" : ""} here</span>` : ""}
        </button>
        ${outcomeButtons(it)}
      </div>
      ${it.open ? `<div class="item-body">
        <div class="move-line">${it.node_id ? `<span>${esc(Picker.node(it.node_id)?.path || "?")}</span>` : `<span>No move linked. That's fine, you can link it later.</span>`}
          <button type="button" class="link-btn" data-act="pick">${it.node_id ? "change" : "pick a move"}</button>
          ${it.node_id ? `<button type="button" class="link-btn" data-act="unlink">unlink</button>` : ""}</div>
        <label>In my own words<textarea rows="2" data-field="description" placeholder="What was it?">${esc(it.description)}</textarea></label>
        <label>Struggled with <span class="faint">· becomes a sticking point, even if it went well</span><textarea rows="2" data-field="struggle" placeholder="e.g. switching my guard leg while keeping the other wrapped">${esc(it.struggle)}</textarea></label>
        <label>Note<textarea rows="2" data-field="note">${esc(it.note)}</textarea></label>
        <div class="tag-row"><span class="tag-label">Top / bottom</span>${chips(it, "side", ["top", "bottom"])}</div>
        <div class="tag-row"><span class="tag-label">Goal</span>${chips(it, "goal", GOALS)}</div>
        <label>What it opened up<input data-field="opened_up" value="${esc(it.opened_up)}" placeholder="e.g. my post stopped the roll but gave up my back"></label>
        ${spBlock(it)}
        ${coachBlock(it)}
        <div class="item-actions">
          ${it.part === "spar" && !it.sub ? `<button type="button" class="link-btn" data-act="tosub">mark as a submission</button>` : ""}
          ${it.sub ? `<button type="button" class="link-btn" data-act="unsub">not a submission</button>` : ""}
          <button type="button" class="link-btn danger" data-act="remove">remove</button>
          <button type="button" class="btn small" data-act="toggle">Done</button>
        </div>
      </div>` : ""}
    </div>`;
  }

  function render() {
    const drills = state.items.filter((i) => i.part === "drill");
    document.getElementById("items-drill").innerHTML = drills.map(itemHTML).join("") || `<p class="empty">Nothing yet. Leave empty if there was no drilling.</p>`;
    const spar = state.items.filter((i) => i.part === "spar");
    const groups = [
      ["Went well", spar.filter((i) => !i.sub && i.outcome === "good")],
      ["Went poorly", spar.filter((i) => !i.sub && i.outcome === "bad")],
      ["Not marked yet", spar.filter((i) => !i.sub && !i.outcome)],
      ["Submissions", spar.filter((i) => i.sub)],
    ];
    document.getElementById("spar-groups").innerHTML = spar.length
      ? groups.filter(([, l]) => l.length).map(([h, l]) => `<h3>${h}</h3><div class="items">${l.map(itemHTML).join("")}</div>`).join("")
      : `<p class="empty">Nothing yet. Leave empty if you didn't spar.</p>`;
    document.getElementById("copy-drills").hidden = !drills.length;
  }

  // ------------------------------------------------------------------ session fields
  function loadSessionFields() {
    const s = state.session;
    form.date.value = s.date || "";
    form.duration_min.value = s.duration_min ?? "";
    form.notes.value = s.notes || "";
    form.injury_note.value = s.injury_note || "";
    for (const r of form.querySelectorAll('input[name="gi"]')) r.checked = r.value === s.gi;
    let found = false;
    for (const r of form.querySelectorAll('input[name="session_type"]')) { r.checked = r.value === s.session_type; found ||= r.checked; }
    if (!found && s.session_type) {
      document.getElementById("session-types").insertAdjacentHTML("beforeend",
        `<label class="chip"><input type="radio" name="session_type" value="${esc(s.session_type)}" checked><span>${esc(s.session_type)}</span></label>`);
    }
    document.getElementById("injury-box").open = !!s.injury_note;
  }
  form.addEventListener("input", (e) => {
    const t = e.target;
    if (t.closest(".item")) return;
    if (t.name in state.session || ["date", "gi", "session_type", "duration_min", "notes", "injury_note"].includes(t.name)) {
      state.session[t.name] = t.value;
      changed();
    }
  });

  // ------------------------------------------------------------------ item events
  form.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-act]");
    const el = e.target.closest(".item");
    if (!btn || !el) return;
    const it = find(el.dataset.key);
    if (!it) return;
    const act = btn.dataset.act;
    if (act === "toggle") { it.open = !it.open; }
    else if (act === "outcome") { it.outcome = it.outcome === btn.dataset.v && !it.sub ? null : btn.dataset.v; it._spChanged = true; }
    else if (act === "chip") { const f = btn.dataset.field; it[f] = it[f] === btn.dataset.v ? null : btn.dataset.v; }
    else if (act === "pick") { pickFor(it); return; }
    else if (act === "unlink") { it.node_id = null; it.sp_id = null; }
    else if (act === "remove") { if (!confirm("Remove this item?")) return; state.items = state.items.filter((i) => i !== it); }
    else if (act === "tosub") { it.sub = 1; if (!it.outcome) it.outcome = "good"; }
    else if (act === "unsub") { it.sub = 0; }
    else if (act === "sp") { it.sp_id = btn.value ? +btn.value : null; changed(); return; }
    else return;
    render(); changed();
  });
  form.addEventListener("change", (e) => {
    if (e.target.dataset.act === "sp") {
      const it = find(e.target.closest(".item").dataset.key);
      it.sp_id = e.target.value ? +e.target.value : null;
      changed();
    }
  });
  form.addEventListener("input", (e) => {
    const t = e.target;
    const el = t.closest(".item");
    if (!el || !t.dataset.field) return;
    const it = find(el.dataset.key);
    const before = needsSp(it);
    it[t.dataset.field] = t.value;
    if (before !== needsSp(it)) {
      it._spChanged = true;
      // re-render only the sticking-point block so the textarea keeps focus
      const blk = el.querySelector(".sp-choose, .sp-note, .sp-open, .sp-linked");
      const html = spBlock(it);
      if (blk) blk.outerHTML = html || "<span hidden class='sp-note'></span>";
      else el.querySelector(".coach-mini, .item-actions").insertAdjacentHTML("beforebegin", html);
    }
    changed();
  });

  function pickFor(it) {
    Picker.open({ onPick: (node) => {
      if (node) { it.node_id = node.id; it.sp_id = null; }
      it.open = true;
      render(); changed();
      if (!node) focusField(it, "description");
    } });
  }
  function focusField(it, field) {
    const el = document.querySelector(`.item[data-key="${it.key}"] [data-field="${field}"]`);
    if (el) { el.focus(); el.scrollIntoView({ block: "center", behavior: "smooth" }); }
  }

  document.querySelectorAll("[data-add]").forEach((b) => b.addEventListener("click", () => {
    const part = b.dataset.add;
    Picker.open({ onPick: (node) => {
      const it = blankItem(part, { node_id: node ? node.id : null, outcome: b.dataset.outcome || null, sub: b.dataset.sub ? 1 : 0, open: !node });
      state.items.push(it);
      render(); changed();
      if (!node) focusField(it, "description");
    } });
  }));
  document.querySelectorAll("[data-add-words]").forEach((b) => b.addEventListener("click", () => {
    const it = blankItem(b.dataset.addWords, { open: true });
    state.items.push(it);
    render(); changed();
    focusField(it, "description");
  }));
  document.getElementById("copy-drills").addEventListener("click", () => {
    const drills = state.items.filter((i) => i.part === "drill");
    const already = new Set(state.items.filter((i) => i.part === "spar").map((i) => `${i.node_id}|${i.description}`));
    let n = 0;
    for (const d of drills) {
      if (already.has(`${d.node_id}|${d.description}`)) continue;
      state.items.push(blankItem("spar", { node_id: d.node_id, description: d.description, side: d.side, goal: d.goal }));
      n++;
    }
    render(); changed();
    toast(n ? `Copied ${n}. Mark each one went well or went poorly.` : "Already copied.");
  });

  // ------------------------------------------------------------------ copy from last session
  const copyDlg = document.getElementById("copy-dialog");
  let copyPart = "drill", lastItems = [];
  document.querySelectorAll("[data-copy-last]").forEach((b) => b.addEventListener("click", async () => {
    copyPart = b.dataset.copyLast;
    const res = await fetch("/api/sessions/" + B.lastSessionId);
    const s = await res.json();
    lastItems = s.items;
    document.getElementById("copy-when").textContent = `${s.date} · ${s.gi === "gi" ? "Gi" : "No-gi"} · ${s.session_type}`;
    const label = (i) => { const n = i.node_id && Picker.node(i.node_id); return esc(n ? n.name : "") + (i.description ? ` “${esc(i.description)}”` : "") || esc(i.struggle); };
    const part = (p, h) => { const l = lastItems.filter((i) => i.part === p); return l.length ? `<h3>${h}</h3>` + l.map((i) =>
      `<label class="check"><input type="checkbox" value="${i.id}" ${p === copyPart ? "checked" : ""}> ${label(i)}</label>`).join("") : ""; };
    document.getElementById("copy-list").innerHTML = (part("drill", "Drilled") + part("spar", "Sparring")) || `<p class="muted">That session has no items.</p>`;
    copyDlg.showModal();
  }));
  copyDlg.addEventListener("close", () => {
    if (copyDlg.returnValue !== "ok") return;
    const ids = [...copyDlg.querySelectorAll("input:checked")].map((c) => +c.value);
    for (const src of lastItems.filter((i) => ids.includes(i.id))) {
      state.items.push(blankItem(copyPart, { node_id: src.node_id, description: src.description, side: src.side, goal: src.goal,
        opened_up: src.opened_up, copied_from_item_id: src.id }));
    }
    render(); changed();
    if (ids.length) toast(`Copied ${ids.length} item${ids.length > 1 ? "s" : ""}.`);
  });

  // ------------------------------------------------------------------ draft autosave
  let timer;
  function changed() {
    clearTimeout(timer);
    timer = setTimeout(() => {
      const cur = serialise();
      if (JSON.stringify(cur) === initialJSON) localStorage.removeItem(draftKey);
      else localStorage.setItem(draftKey, JSON.stringify({ at: new Date().toISOString(), data: cur }));
    }, 400);
  }
  function checkDraft() {
    const raw = localStorage.getItem(draftKey);
    if (!raw) return;
    let d;
    try { d = JSON.parse(raw); } catch { localStorage.removeItem(draftKey); return; }
    if (JSON.stringify(d.data) === initialJSON) return;
    const banner = document.getElementById("draft-banner");
    document.getElementById("draft-when").textContent = new Date(d.at).toLocaleString();
    banner.hidden = false;
    document.getElementById("draft-restore").onclick = () => {
      const { items, ...session } = d.data;
      state.session = session;
      state.items = items.map((i) => ({ ...i, key: newKey(), open: false }));
      loadSessionFields(); render();
      banner.hidden = true;
    };
    document.getElementById("draft-discard").onclick = () => { localStorage.removeItem(draftKey); banner.hidden = true; };
  }

  // ------------------------------------------------------------------ save
  let saving = false;
  document.getElementById("save-btn").addEventListener("click", async () => {
    if (saving) return;
    const errEl = document.getElementById("save-error");
    errEl.textContent = "";
    if (!state.session.gi) { errEl.textContent = "Choose gi or no-gi."; return; }
    saving = true;
    const btn = document.getElementById("save-btn");
    btn.disabled = true; btn.textContent = "Saving…";
    try {
      const id = B.session.id;
      const res = await fetch(id ? `/api/sessions/${id}` : "/api/sessions", {
        method: id ? "PUT" : "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(serialise()) });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error || `Save failed (${res.status})`);
      localStorage.removeItem(draftKey);
      window.onbeforeunload = null;
      location.href = body.redirect;
    } catch (err) {
      errEl.textContent = (err.message || "Save failed") + ". Your draft is kept on this phone.";
      btn.disabled = false; btn.textContent = "Save session";
      saving = false;
    }
  });

  function toast(text) {
    const t = document.createElement("div");
    t.className = "toast"; t.textContent = text;
    document.body.appendChild(t);
    setTimeout(() => t.remove(), 2600);
  }

  loadSessionFields();
  render();
  checkDraft();
})();
