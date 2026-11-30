(() => {
  let nextId = 0;
  const rendered = new WeakMap();
  const optionText = option => !option.value && /^[-–—]*$/.test(option.text.trim()) ? "Не выбрано" : option.text;

  function enhance(select) {
    if (select.hidden || select.dataset.mediaField || select.classList.contains("search-select-source")) return;
    const label = select.labels?.[0];
    const name = select.getAttribute("aria-label") ||
      document.getElementById(select.getAttribute("aria-labelledby"))?.textContent ||
      label?.querySelector("span")?.textContent || label?.textContent || select.name || "Выбор значения";
    const wrap = document.createElement("div");
    wrap.className = "cms-select single-store-select";
    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.className = "cms-select-trigger";
    const panel = document.createElement("div");
    panel.id = "cms-select-menu-" + ++nextId;
    trigger.setAttribute("aria-controls", panel.id);
    trigger.setAttribute("aria-haspopup", "listbox");
    const search = document.createElement("input");
    search.type = "search";
    search.placeholder = "Найти вариант";
    search.setAttribute("aria-label", "Поиск вариантов");
    const options = document.createElement("div");
    options.setAttribute("role", "listbox");
    options.setAttribute("aria-label", name.trim());
    if (select.multiple) options.setAttribute("aria-multiselectable", "true");
    const empty = document.createElement("p");
    empty.className = "cms-menu-empty";
    empty.textContent = "Варианты не найдены";
    panel.append(search, options, empty);
    wrap.append(trigger, panel);
    select.after(wrap);
    select.classList.add("search-select-source");
    select.tabIndex = -1;
    select.setAttribute("aria-hidden", "true");

    function sync() {
      const chosen = [...select.selectedOptions];
      const first = chosen[0] ? optionText(chosen[0]) : "Выбрать";
      const text = select.multiple && chosen.length > 1 ? "Выбрано: " + chosen.length : first;
      trigger.textContent = text;
      trigger.title = select.multiple ? chosen.map(option => option.text).join(", ") : text;
      trigger.setAttribute("aria-label", name.trim() + ": " + text);
      trigger.disabled = select.matches(":disabled");
      trigger.setAttribute("aria-invalid", String(select.getAttribute("aria-invalid") === "true"));
      if (trigger.disabled) menu.close();
    }

    function render() {
      const query = search.value.trim().toLocaleLowerCase();
      const rows = [];
      let previousGroup;
      let count = 0;
      for (const option of select.options) {
        const text = optionText(option);
        if (option.hidden || !text.toLocaleLowerCase().includes(query)) continue;
        const group = option.closest("optgroup");
        if (group && group !== previousGroup) {
          const heading = document.createElement("div");
          heading.className = "cms-menu-group";
          heading.setAttribute("role", "presentation");
          heading.textContent = group.label;
          rows.push(heading);
        }
        previousGroup = group;
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = text;
        button.setAttribute("role", "option");
        button.setAttribute("aria-selected", String(option.selected));
        button.disabled = option.disabled || Boolean(group?.disabled);
        button.addEventListener("click", () => {
          if (select.multiple) option.selected = !option.selected;
          else select.selectedIndex = option.index;
          if (select.multiple) button.setAttribute("aria-selected", String(option.selected));
          else menu.close(true);
          select.dispatchEvent(new Event("input", {bubbles: true}));
          select.dispatchEvent(new Event("change", {bubbles: true}));
        });
        rows.push(button);
        count++;
      }
      options.replaceChildren(...rows);
      empty.hidden = count !== 0;
    }

    const menu = window.managementMenu(trigger, panel, {
      width: 220,
      onOpen() {
        search.hidden = select.options.length < 9;
        search.value = "";
        render();
      },
    });
    trigger.addEventListener("click", () => {
      if (menu.open && !search.hidden) search.focus({preventScroll: true});
    });
    wrap.addEventListener("keydown", event => {
      if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key) ||
          trigger.disabled || (event.target === search && ["Home", "End"].includes(event.key))) return;
      event.preventDefault();
      const opening = !menu.open;
      menu.show();
      const items = [...options.querySelectorAll("button:enabled")];
      if (!search.hidden) items.unshift(search);
      const index = items.indexOf(document.activeElement);
      const selected = items.findIndex(item => item.getAttribute("aria-selected") === "true");
      const step = event.key === "ArrowUp" ? -1 : 1;
      const next = event.key === "Home" ? 0 : event.key === "End" ? items.length - 1
        : opening && selected >= 0 ? selected : Math.max(0, Math.min(items.length - 1, index + step));
      items[next]?.focus();
    });
    search.addEventListener("input", render);
    search.addEventListener("keydown", event => { if (event.key === "Enter") event.preventDefault(); });
    select.addEventListener("change", sync);
    select.addEventListener("invalid", event => {
      event.preventDefault();
      trigger.setAttribute("aria-invalid", "true");
      trigger.focus();
    });
    new MutationObserver(() => {
      sync();
      if (menu.open) render();
    }).observe(select, {attributes: true, childList: true, subtree: true});
    rendered.set(select, sync);
    sync();
  }

  document.addEventListener("reset", event => {
    queueMicrotask(() => {
      for (const select of event.target.querySelectorAll("select")) rendered.get(select)?.();
    });
  });
  window.enhanceStoreSelects = root => root.querySelectorAll("select").forEach(enhance);
  window.enhanceStoreSelects(document);
})();
