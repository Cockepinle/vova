(() => {
  let active;
  function position(menu) {
    const {trigger, panel} = menu;
    const rect = trigger.getBoundingClientRect();
    const viewport = window.visualViewport;
    const leftEdge = viewport?.offsetLeft ?? 0;
    const topEdge = viewport?.offsetTop ?? 0;
    const widthAvailable = viewport?.width ?? innerWidth;
    const bottomEdge = topEdge + (viewport?.height ?? innerHeight);
    if (!trigger.getClientRects().length || rect.bottom < topEdge || rect.top > bottomEdge) {
      menu.close();
      return;
    }
    const margin = 8;
    const width = Math.min(Math.max(rect.width, menu.width), widthAvailable - margin * 2);
    const below = bottomEdge - rect.bottom - margin * 2;
    const above = rect.top - topEdge - margin * 2;
    const up = below < 220 && above > below;
    Object.assign(panel.style, {
      width: width + "px",
      maxHeight: Math.max(0, up ? above : below) + "px",
      left: Math.max(leftEdge + margin, Math.min(rect.left, leftEdge + widthAvailable - width - margin)) + "px",
      top: up ? "auto" : rect.bottom + margin + "px",
      bottom: up ? innerHeight - rect.top + margin + "px" : "auto",
    });
  }

  window.managementMenu = (trigger, panel, {width = 200, onOpen} = {}) => {
    const native = typeof panel.showPopover === "function";
    panel.classList.add("cms-popover");
    if (native) panel.setAttribute("popover", "manual");
    panel.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
    let closing;
    const menu = {
      trigger, panel, width,
      get open() { return active === menu; },
      show() {
        if (menu.open || trigger.disabled) return;
        active?.close();
        clearTimeout(closing);
        panel.classList.remove("is-closing");
        panel.inert = false;
        active = menu;
        onOpen?.();
        panel.hidden = false;
        trigger.setAttribute("aria-expanded", "true");
        if (native && !panel.matches(":popover-open")) panel.showPopover();
        position(menu);
      },
      close(focus = false) {
        if (!menu.open) return;
        active = undefined;
        trigger.setAttribute("aria-expanded", "false");
        if (focus) trigger.focus({preventScroll: true});
        const hide = () => {
          if (native && panel.matches(":popover-open")) panel.hidePopover();
          panel.hidden = true;
          panel.classList.remove("is-closing");
        };
        panel.inert = true;
        if (!panel.isConnected || matchMedia("(prefers-reduced-motion: reduce)").matches) hide();
        else {
          panel.classList.add("is-closing");
          closing = setTimeout(hide, 120);
        }
      },
    };
    trigger.addEventListener("click", () => menu.open ? menu.close() : menu.show());
    return menu;
  };
  document.addEventListener("pointerdown", event => {
    if (active && !active.panel.contains(event.target) && !active.trigger.contains(event.target)) active.close();
  }, true);
  document.addEventListener("focusin", event => {
    if (active && !active.panel.contains(event.target) && !active.trigger.contains(event.target)) active.close();
  });
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !active) return;
    event.preventDefault();
    event.stopPropagation();
    active.close(true);
  }, true);
  const reposition = () => { if (active) position(active); };
  window.addEventListener("resize", reposition);
  window.visualViewport?.addEventListener("resize", reposition);
  window.visualViewport?.addEventListener("scroll", reposition);
  document.addEventListener("scroll", event => {
    if (active?.panel.contains(event.target)) return;
    reposition();
  }, true);
  document.addEventListener("management-list-refreshed", reposition);
})();
