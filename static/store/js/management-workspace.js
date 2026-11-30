(() => {
  const root = document.querySelector("[data-management-content]");
  if (!root) return;
  const {createEditor, announce, request, preserveScroll} = window.managementList;
  const notice = document.createElement("p");
  notice.className = "mgmt-message workspace-notice publication-notice";
  notice.setAttribute("role", "status");
  root.before(notice);
  const selector = "[data-workspace-editor], [data-related-editor]";
  let dialog;
  let editor;
  function mountEditor() {
    if (dialog || !root.querySelector(selector + ", [data-workspace-results]")) return;
    dialog = document.querySelector("[data-management-dialog-template]").content.firstElementChild.cloneNode(true);
    document.body.append(dialog);
    editor = createEditor(root, dialog, {
      selector,
      context: link => ({href: link.getAttribute("href"), related: link.dataset.relatedEditor}),
      restoreFocus: context => [...root.querySelectorAll(selector)].find(link => link.getAttribute("href") === context.href) || root,
      refresh(id, detail) {
        if (detail?.context.related) {
          root.dispatchEvent(new CustomEvent("management-related-saved", {
            bubbles: true, detail: {id, ...detail, field: detail.context.related},
          }));
          document.dispatchEvent(new Event("management-editor-updated"));
          return true;
        }
        return refresh();
      },
      notify: message => announce(notice, message, "success"),
    });
  }

  function snapshot() {
    return [...root.querySelectorAll("input[type=checkbox][name]:checked")]
      .map(input => [input.name, input.value]);
  }

  let refreshQueue = Promise.resolve();
  function refresh() {
    refreshQueue = refreshQueue.then(refreshRegion);
    return refreshQueue;
  }
  root.managementRefresh = refresh;
  async function refreshRegion() {
    const refreshAdapter = root.querySelector("[data-workspace-refresh-adapter]")?.managementRefresh;
    if (refreshAdapter) return refreshAdapter();
    try {
      const response = await request(location.href, {cache: "no-store"});
      const doc = new DOMParser().parseFromString(await response.text(), "text/html");
      const next = doc.querySelector("[data-management-content]");
      if (!next) return false;
      if (!root.dispatchEvent(new Event("management-before-refresh", {cancelable: true}))) return false;
      const checked = snapshot();
      const filterControls = 'form[method="get"] :is(input, select)[name]';
      const filterValues = [...root.querySelectorAll(filterControls)].map(control => control.value);
      const scroll = [...root.querySelectorAll(".table-wrap")].map(el => [el.scrollLeft, el.scrollTop]);
      const branches = new Map([...root.querySelectorAll(".page-tree-toggle[aria-expanded]")]
        .map(button => [button.closest(".page-tree-node")?.dataset.pageId, button.getAttribute("aria-expanded")]));
      const treeToolbar = root.querySelector("[data-page-tree-toggle]");
      const treeExpanded = treeToolbar?.getAttribute("aria-expanded");
      preserveScroll([document.scrollingElement], () => {
        const results = root.querySelector("[data-workspace-results]");
        const incoming = next.querySelector("[data-workspace-results]");
        if (results && incoming) results.replaceChildren(...incoming.childNodes);
        else root.replaceChildren(...next.childNodes);
        root.querySelectorAll(filterControls).forEach((control, index) => {
          if (filterValues[index] !== undefined) control.value = filterValues[index];
        });
        for (const input of root.querySelectorAll("input[type=checkbox][name]")) {
          if (checked.some(([name, value]) => input.name === name && input.value === value)) input.checked = true;
        }
        window.enhanceStoreSelects?.(root);
        document.dispatchEvent(new Event("management-list-refreshed"));
        const nextToolbar = root.querySelector("[data-page-tree-toggle]");
        if (treeExpanded && nextToolbar && treeExpanded !== nextToolbar.getAttribute("aria-expanded")) nextToolbar.click();
        for (const button of root.querySelectorAll(".page-tree-toggle[aria-expanded]")) {
          const value = branches.get(button.closest(".page-tree-node")?.dataset.pageId);
          if (value && value !== button.getAttribute("aria-expanded")) button.click();
        }
        root.querySelectorAll(".table-wrap").forEach((el, index) => {
          if (scroll[index]) el.scrollTo(...scroll[index]);
        });
      });
      mountEditor();
      return true;
    } catch {
      return false;
    }
  }

  let submitting = false;
  const confirmationDialog = document.querySelector("[data-action-confirmation]");

  function confirmAction(message, button) {
    if (typeof confirmationDialog?.showModal !== "function") return Promise.resolve(false);
    const deleting = Boolean(button?.querySelector('[data-action-icon="delete"]')) ||
      button?.form?.querySelector('select[name="action"]')?.value === "delete";
    const name = button?.dataset.deleteName;
    confirmationDialog.querySelector("h2").textContent = name ? `Удалить «${name}»?` :
      deleting ? "Подтвердите удаление" : "Подтвердите действие";
    confirmationDialog.querySelector("p").textContent = message;
    confirmationDialog.querySelector("[data-confirm-accept]").textContent = deleting ? "Удалить" : "Подтвердить";
    confirmationDialog.classList.toggle("is-destructive", deleting);
    confirmationDialog.returnValue = "";
    return new Promise(resolve => {
      confirmationDialog.addEventListener("close", () => {
        resolve(confirmationDialog.returnValue === "accept");
      }, {once: true});
      confirmationDialog.showModal();
    });
  }

  root.addEventListener("submit", async event => {
    const form = event.target;
    const button = event.submitter;
    if (event.defaultPrevented || !(button?.matches("[data-workspace-action]") || form.matches("[data-workspace-action]"))) return;
    event.preventDefault();
    const confirmation = button?.dataset.confirm || form.dataset.confirm;
    if (submitting) return;
    submitting = true;
    const restoreFocus = document.activeElement === button;
    if (confirmation && !await confirmAction(confirmation, button)) {
      submitting = false;
      return;
    }
    const url = button?.getAttribute("formaction") || form.getAttribute("action") || location.href;
    const body = new FormData(form);
    if (button?.name) body.append(button.name, button.value);
    if (button) button.disabled = true;
    try {
      const response = await fetch(url, {method: "POST", body});
      const doc = new DOMParser().parseFromString(await response.text(), "text/html");
      if (!response.ok || !doc.querySelector("[data-management-content]")) throw new Error();
      const feedback = [...doc.querySelectorAll(".mgmt-messages .mgmt-message")];
      const message = feedback.map(item => item.textContent.trim()).join(" ");
      const failed = feedback.some(item => item.classList.contains("error"));
      const refreshed = failed || await refresh();
      announce(notice, refreshed ? (message || "Изменения сохранены.") :
        (message ? message + " " : "") + "Не удалось обновить список.", failed || !refreshed ? "error" : "success");
      if (restoreFocus && button && !button.isConnected && document.activeElement === document.body) {
        (root.querySelector(".catalog-table-wrap") || root).focus({preventScroll: true});
      }
      if (!failed && button?.hasAttribute("data-workspace-duplicate") && response.redirected &&
          doc.querySelector("[data-management-primary], [data-product-editor]")) {
        const target = new URL(response.url);
        if (target.origin === location.origin && target.pathname.startsWith("/management/")) {
          const opener = document.createElement("a");
          opener.href = target.href;
          opener.dataset.editorHeading = doc.querySelector(".mgmt-topbar h1")?.textContent;
          (root.querySelector("[data-workspace-refresh-adapter]")?.managementEditor || editor)?.open(opener);
        }
      }
    } catch {
      announce(notice, "Не удалось выполнить действие. Проверьте соединение и доступ.", "error");
    } finally {
      submitting = false;
      if (button) button.disabled = false;
    }
  });
  root.addEventListener("management-related-saved", event => {
    const {field, id, name} = event.detail;
    const select = root.querySelector(`select[name="${CSS.escape(field)}"]`);
    if (!select || !id || !name) return;
    let option = [...select.options].find(item => item.value === id);
    if (!option) {
      option = new Option(name, id);
      select.add(option);
    } else option.textContent = name;
    option.selected = true;
    select.dispatchEvent(new Event("change", {bubbles: true}));
  });
  mountEditor();
})();
