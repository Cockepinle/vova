(() => {
  let counter = 0;
  const bound = new WeakSet();

  function install(table) {
    if (bound.has(table)) return;
    const headings = [...table.tHead?.rows[0]?.cells || []];
    const optional = headings.flatMap((heading, index) => heading.dataset.column
      ? [{key: heading.dataset.column, label: heading.textContent.trim(),
          defaultVisible: !heading.hasAttribute("data-column-secondary"), index: index + 1}] : []);
    if (!optional.length) return;
    bound.add(table);
    const defaults = Object.fromEntries(optional.map(column => [column.key, column.defaultVisible]));
    const storageKey = "cms-columns:" + document.body.dataset.managementUser + ":" + table.dataset.columns;
    function read() {
      try { return {...defaults, ...JSON.parse(localStorage.getItem(storageKey))}; }
      catch { return {...defaults}; }
    }
    let settings = read();
    const id = ++counter;
    table.dataset.columnsInstance = id;

    const controls = document.createElement("div");
    controls.className = "cms-column-controls";
    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.className = "ghost-button cms-column-button";
    trigger.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 9h18M10 9v10m5-10v10"/></svg>Столбцы';
    const panel = document.createElement("div");
    panel.id = "cms-column-menu-" + id;
    panel.className = "cms-column-menu";
    panel.setAttribute("role", "group");
    panel.setAttribute("aria-label", "Видимые столбцы");
    trigger.setAttribute("aria-controls", panel.id);
    const reset = document.createElement("button");
    reset.type = "button";
    reset.className = "ghost-button";
    reset.textContent = "По умолчанию";
    const style = document.createElement("style");
    const inputs = new Map();
    const rows = optional.map(column => {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      inputs.set(column.key, input);
      input.addEventListener("change", () => {
        settings[column.key] = input.checked;
        persist();
      });
      label.append(input, column.label);
      return label;
    });

    function apply() {
      const hidden = optional.filter(column => !settings[column.key]);
      const prefix = `table[data-columns-instance="${id}"]`;
      style.textContent = hidden.length ? hidden.map(({index}) =>
        `${prefix} > thead > tr > :nth-child(${index}), ${prefix} > tbody > tr > :nth-child(${index}):not([colspan])`
      ).join(",") + "{display:none !important}" : "";
      table.classList.toggle("cms-table-expanded", optional.some(column => !column.defaultVisible && settings[column.key]));
      table.dataset.columnsReady = "";
      for (const [key, input] of inputs) input.checked = Boolean(settings[key]);
    }
    function persist() {
      try { localStorage.setItem(storageKey, JSON.stringify(settings)); } catch {}
      apply();
    }
    reset.addEventListener("click", () => {
      settings = {...defaults};
      persist();
    });
    panel.append(...rows, reset);
    controls.append(trigger, panel, style);
    const region = table.closest("[data-product-catalog]");
    const slot = region?.querySelector("[data-catalog-column-controls]");
    if (slot) slot.append(controls);
    else table.closest(".table-wrap").before(controls);
    window.managementMenu(trigger, panel, {width: 210});
    apply();
  }

  function initialize() {
    document.querySelectorAll("table[data-columns]").forEach(install);
  }
  initialize();
  document.addEventListener("management-list-refreshed", initialize);
})();
