(() => {
  function initialize(nav) {
    const form = nav.closest("form");
    const tabs = [...nav.querySelectorAll("a")];
    const panels = tabs.map(tab => document.getElementById(tab.hash.slice(1)));
    if (!tabs.length || panels.some(panel => !panel)) return;
    let active;
    function activate(index, focus = false) {
      active = index;
      tabs.forEach((tab, position) => {
        const selected = position === index;
        tab.setAttribute("aria-selected", selected);
        tab.tabIndex = selected ? 0 : -1;
        panels[position].hidden = !selected;
      });
      if (focus) tabs[index].focus();
    }
    nav.setAttribute("role", "tablist");
    tabs.forEach((tab, index) => {
      const panel = panels[index];
      tab.id = panel.id + "-tab";
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-controls", panel.id);
      panel.setAttribute("role", "tabpanel");
      panel.setAttribute("aria-labelledby", tab.id);
      tab.addEventListener("click", event => {
        event.preventDefault();
        activate(index);
      });
      tab.addEventListener("keydown", event => {
        const positions = {
          ArrowLeft: (index + tabs.length - 1) % tabs.length,
          ArrowRight: (index + 1) % tabs.length,
          Home: 0,
          End: tabs.length - 1,
        };
        if (Object.hasOwn(positions, event.key)) {
          event.preventDefault();
          activate(positions[event.key], true);
        }
      });
    });

    // Reveal the first native validation error before the browser focuses its field.
    let invalid = false;
    form.addEventListener("invalid", event => {
      if (invalid) return;
      invalid = true;
      queueMicrotask(() => { invalid = false; });
      const index = panels.findIndex(panel => panel.contains(event.target));
      if (index >= 0) activate(index);
    }, true);

    form.managementTabs = {
      get activePanel() { return panels[active].id; },
      restore(id) {
        const index = panels.findIndex(panel => panel.id === id);
        if (index >= 0) activate(index);
      },
      reveal(element) {
        const index = panels.findIndex(panel => panel.contains(element));
        if (index >= 0) activate(index);
      },
    };
    activate(0);
  }

  for (const nav of document.querySelectorAll("[data-editor-sections]")) initialize(nav);
})();
