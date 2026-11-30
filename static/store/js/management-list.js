(() => {
  function announce(region, message, level) {
    region.textContent = message;
    if (level) {
      region.classList.toggle("error", level === "error");
      region.classList.toggle("success", level === "success");
    }
  }

  async function request(url, options) {
    const response = await fetch(url, options);
    if (!response.ok || response.redirected) throw new Error(`HTTP ${response.status}`);
    return response;
  }

  function sessionState(key, defaults) {
    let state = defaults;
    try {
      state = {...defaults, ...JSON.parse(sessionStorage.getItem(key))};
    } catch {}
    return {
      state,
      save() {
        try { sessionStorage.setItem(key, JSON.stringify(state)); } catch {}
      },
    };
  }

  function preserveScroll(elements, update) {
    const positions = elements.map(element => [element.scrollLeft, element.scrollTop]);
    update();
    elements.forEach((element, index) => element.scrollTo(...positions[index]));
  }

  function createEditor(root, dialog, options) {
    const frame = dialog.querySelector("[data-editor-frame]");
    const title = dialog.querySelector("h2");
    const recordName = dialog.querySelector("[data-editor-name]");
    const status = dialog.querySelector("[data-editor-status]");
    const expand = dialog.querySelector("[data-editor-expand]");
    const saves = [...dialog.querySelectorAll("[data-editor-save]")];
    let editor;

    function setSaving(enabled) {
      for (const button of saves) button.disabled = !enabled;
    }
    function closeEditor(discard = true) {
      if (!editor || editor.pending) return;
      const drafts = editor.forms?.map(form => form.managementDraft).filter(Boolean) || [];
      if (discard && (editor.related || drafts.some(draft => draft.isDirty())) &&
          !confirm("Закрыть без сохранения изменений?")) return;
      if (discard) drafts.forEach(draft => draft.discard());
      const {opener, context} = editor;
      editor = undefined;
      dialog.close();
      frame.src = "about:blank";
      (opener.isConnected ? opener : options.restoreFocus(context)).focus({preventScroll: true});
    }
    function open(link) {
      if (editor) return;
      if (typeof dialog.showModal !== "function") {
        location.assign(link.href);
        return;
      }
      const context = options.context(link);
      editor = {opener: link, context, mode: "stay"};
      title.textContent = link.dataset.editorHeading || link.getAttribute("aria-label") || link.textContent.trim() || "Карточка записи";
      recordName.textContent = link.dataset.editorName || "";
      announce(status, "Загрузка формы…");
      setSaving(false);
      dialog.showModal();
      const url = new URL(link.href);
      url.searchParams.set("editor", "modal");
      frame.src = url.href;
    }
    root.addEventListener("click", event => {
      const link = event.target.closest(options.selector || "[data-management-editor]");
      if (!link || event.defaultPrevented || event.button || event.ctrlKey || event.metaKey ||
          event.shiftKey || event.altKey || typeof dialog.showModal !== "function") return;
      event.preventDefault();
      open(link);
    });
    expand.addEventListener("click", () => {
      const expanded = dialog.classList.toggle("is-expanded");
      const label = expanded ? "Восстановить размер окна" : "Развернуть на весь экран";
      expand.setAttribute("aria-pressed", String(expanded));
      expand.setAttribute("aria-label", label);
      expand.title = label;
    });
    dialog.addEventListener("cancel", event => {
      event.preventDefault();
      closeEditor();
    });
    for (const button of dialog.querySelectorAll("[data-editor-close]")) {
      button.addEventListener("click", () => closeEditor());
    }
    for (const button of saves) {
      button.addEventListener("click", () => {
        if (!editor?.form || editor.pending) return;
        editor.mode = button.dataset.editorSave;
        const submitter = editor.form.querySelector("[data-management-submit]") ||
          editor.form.querySelector('.form-actions button[type="submit"]:not([formtarget]):not([name="preview_document"])');
        editor.form.requestSubmit(submitter || undefined);
        editor.mode = "stay";
      });
    }

    frame.addEventListener("load", async () => {
      const current = editor;
      if (!current) return;
      let doc;
      try {
        if (frame.contentWindow.location.href === "about:blank") return;
        doc = frame.contentDocument;
      } catch {}
      const generic = doc?.body?.hasAttribute("data-management-embedded");
      const form = doc?.querySelector(generic ? "[data-management-primary]" : "[data-embedded-editor]");
      const forms = generic ? [...doc.querySelectorAll("[data-management-primary], [data-management-operation]")] : form ? [form] : [];
      const pending = current.pending;
      current.pending = null;
      current.form = form;
      current.forms = forms;
      saves.forEach(button => { button.hidden = generic && !form; });
      setSaving(Boolean(form));
      if (!form && !generic) {
        current.related = Boolean(doc?.querySelector(".mgmt-topbar") && !pending);
        status.textContent = current.related ? "" : "Не удалось загрузить форму.";
        return;
      }
      current.related = false;
      const id = generic ? doc.body.dataset.managementRecord : form.dataset.editorId;
      if (generic) {
        title.textContent = doc.querySelector(".mgmt-topbar h1")?.textContent || title.textContent;
        recordName.textContent = "";
      } else {
        if (id) title.textContent = form.dataset.editorHeading;
        recordName.textContent = form.dataset.editorName;
      }
      form?.managementTabs?.restore(current.activePanel);
      doc.addEventListener("management-editor-updated", () => options.refresh());

      for (const submitted of forms) {
        if (generic && submitted.hasAttribute("action")) {
          const action = new URL(submitted.action);
          action.searchParams.set("editor", "modal");
          submitted.action = action.href;
        }
        submitted.addEventListener("submit", event => {
          if (event.submitter?.formTarget === "_blank" || event.submitter?.name === "preview_document") return;
          if (event.defaultPrevented) return;
          if (current.pending) {
            event.preventDefault();
            return;
          }
          current.pending = current.mode;
          current.activePanel = form?.managementTabs?.activePanel;
          setSaving(false);
          status.textContent = "Сохранение…";
          // Let the form finish preparing the multipart submission.
          requestAnimationFrame(() => {
            if (current.pending && submitted.isConnected) submitted.inert = true;
          });
        });
      }
      doc.addEventListener("keydown", event => {
        if (event.key !== "Escape" || event.defaultPrevented ||
            doc.querySelector('dialog[open], [data-media-picker]:not([hidden])')) return;
        event.preventDefault();
        closeEditor();
      });

      if (pending && (generic ? doc.body.hasAttribute("data-management-saved") : form.hasAttribute("data-embedded-saved"))) {
        current.pending = pending;
        setSaving(false);
        announce(status, "Сохранено. Обновление списка…");
        const name = form?.dataset.editorName || form?.elements.namedItem("name")?.value || "";
        const category = form?.elements.namedItem("category")?.value || "";
        const refreshed = await options.refresh(id, {name, category, context: current.context});
        if (editor !== current) return;
        current.pending = null;
        const message = refreshed ? (doc.querySelector(".mgmt-message.success")?.textContent.trim() ||
          form?.dataset.editorSavedMessage || "Изменения сохранены.") : "Сохранено. Не удалось обновить список.";
        announce(status, message);
        options.notify(message);
        if (pending === "close") closeEditor(false);
        else {
          setSaving(Boolean(form));
          if (form) saves[0].focus({preventScroll: true});
        }
      } else if (form?.dataset.bound === "1" || (generic && pending)) {
        const error = form?.querySelector(".errorlist:not(:empty), .mgmt-message.error:not([hidden])") ||
          doc.querySelector(".errorlist:not(:empty), .mgmt-message.error:not([hidden])");
        status.textContent = error ? "Проверьте ошибки в форме." : "Не удалось подтвердить сохранение.";
        if (error) {
          form?.managementTabs?.reveal(error);
          error.tabIndex = -1;
          error.scrollIntoView({block: "center"});
          error.focus({preventScroll: true});
        }
      } else {
        status.textContent = pending ? "Не удалось подтвердить сохранение." : "";
      }
    });
    return {open};
  }

  window.managementList = {announce, request, sessionState, preserveScroll, createEditor};
})();
