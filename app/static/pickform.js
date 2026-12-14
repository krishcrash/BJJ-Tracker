/* Buttons with [data-pick-into] open the move picker and put the chosen id into a hidden
   input in the same form (name from data-field, default "other_id"). Inside a
   [data-pick-scope] element, the input and label are looked up there instead. */
(function () {
  Picker.setData(window.BJJ.picker);
  document.querySelectorAll("[data-pick-into]").forEach((btn) => btn.addEventListener("click", () => {
    const form = btn.closest("form");
    const scope = btn.closest("[data-pick-scope]") || form;
    const field = btn.dataset.field || "other_id";
    Picker.open({ allowWords: false, onPick: (node) => {
      if (!node) return;
      scope.querySelector(`[name="${field}"]`).value = node.id;
      const label = scope.querySelector(".pick-label");
      if (label) label.textContent = node.path;
      const submit = form.querySelector("[data-pick-submit]");
      if (submit) submit.hidden = false;
      if (btn.dataset.autosubmit) form.requestSubmit();
    } });
  }));
})();
