(() => {
  const {announce, request, sessionState, preserveScroll, createEditor} = window.managementList;
  const catalog = document.querySelector("[data-product-catalog]");
  const bulk = catalog.querySelector("[data-catalog-bulk]");
  const table = catalog.querySelector(".catalog-table-wrap");
  const notice = catalog.querySelector("[data-catalog-notice]");
  const categories = catalog.querySelector(".catalog-categories");
  const categoryButton = catalog.querySelector("[data-catalog-categories]");
  const checkAll = catalog.querySelector("[data-catalog-check-all]");
  const selectedCount = bulk.querySelector("[data-catalog-selected]");
  const applyBulk = bulk.querySelector("[data-catalog-apply-bulk]");
  const bulkSelect = bulk.querySelector('select[name="action"]');
  const categoryDialog = bulk.querySelector("[data-catalog-category-dialog]");
  const categoryTarget = categoryDialog.querySelector("[name=category_id]");
  const categoryAccept = categoryDialog.querySelector("[data-catalog-category-accept]");
  const mobile = matchMedia("(max-width: 900px)");
  const selected = new Set();
  const layoutKey = "management-catalog:" + document.body.dataset.managementUser;
  const {state: layout, save: saveLayout} = sessionState(layoutKey, {branches: {}});
  function showCategories(show) {
    categories.hidden = !show;
    categoryButton.setAttribute("aria-expanded", String(show));
  }
  function applyBranches() {
    for (const branch of categories.querySelectorAll("[data-category-branch]")) {
      const key = branch.dataset.categoryBranch;
      if (Object.hasOwn(layout.branches, key)) branch.open = layout.branches[key];
    }
  }
  function applyLayout() {
    showCategories(layout[mobile.matches ? "mobile" : "desktop"] ?? !mobile.matches);
  }
  applyLayout();
  applyBranches();
  // Reveal the active branch when arriving via the category filter or a deep link.
  const activeCategory = categories.querySelector('[aria-current="page"]');
  for (let node = activeCategory?.parentElement; node && node !== categories; node = node.parentElement) {
    if (node.matches("details") && node.querySelector("summary").contains(activeCategory) === false) node.open = true;
  }
  categories.addEventListener("toggle", event => {
    const key = event.target.dataset.categoryBranch;
    if (!key) return;
    layout.branches[key] = event.target.open;
    saveLayout();
  }, true);
  function toggleCategories(show) {
    layout[mobile.matches ? "mobile" : "desktop"] = show;
    showCategories(show);
    saveLayout();
  }
  categoryButton.addEventListener("click", () => toggleCategories(categories.hidden));
  categories.addEventListener("click", event => {
    if (mobile.matches && event.target.closest(".catalog-category-link")) {
      toggleCategories(false);
    }
  });
  catalog.addEventListener("keydown", event => {
    if (event.key === "Escape" && !categoryDialog.open && mobile.matches && !categories.hidden) {
      toggleCategories(false);
      categoryButton.focus();
    }
  });
  mobile.addEventListener("change", applyLayout);

  function updateCheckAll() {
    const checks = [...bulk.querySelectorAll("[name=ids]")];
    const count = checks.filter(check => check.checked).length;
    checkAll.checked = count > 0 && count === checks.length;
    checkAll.indeterminate = count > 0 && count < checks.length;
    checkAll.disabled = !checks.length;
    selectedCount.textContent = "Выбрано: " + count;
    bulkSelect.disabled = !count;
    applyBulk.disabled = !count || !bulkSelect.value;
  }

  function chooseCategory() {
    const count = bulk.querySelectorAll("[name=ids]:checked").length;
    if (!count || categoryDialog.open) return;
    categoryDialog.querySelector("[data-catalog-category-count]").textContent = "Выбрано товаров: " + count;
    categoryTarget.value = "";
    categoryTarget.dispatchEvent(new Event("change"));
    categoryDialog.showModal();
  }

  categoryTarget.addEventListener("change", () => { categoryAccept.disabled = !categoryTarget.value; });
  categoryDialog.querySelector("[data-catalog-category-cancel]").addEventListener("click", () => categoryDialog.close());
  bulk.addEventListener("submit", event => {
    if (bulkSelect.value !== "change_category" || (event.submitter !== applyBulk && event.submitter !== categoryAccept)) return;
    if (event.submitter === categoryAccept && categoryDialog.open && categoryTarget.value) {
      categoryDialog.close();
    } else {
      event.preventDefault();
      chooseCategory();
    }
  });
  function releaseBrokenPhotos() {
    for (const photo of table.querySelectorAll("[data-catalog-photo]")) {
      if (photo.complete && !photo.naturalWidth) photo.hidden = true;
    }
  }
  table.addEventListener("error", event => {
    if (event.target.matches("[data-catalog-photo]")) event.target.hidden = true;
  }, true);
  releaseBrokenPhotos();
  function trackCheck(check) {
    if (check.checked) selected.add(check.value);
    else selected.delete(check.value);
  }
  for (const check of bulk.querySelectorAll("[name=ids]")) trackCheck(check);
  updateCheckAll();
  bulk.addEventListener("change", event => {
    const control = event.target;
    if (control === checkAll) {
      for (const check of bulk.querySelectorAll("[name=ids]")) {
        check.checked = checkAll.checked;
        trackCheck(check);
      }
    } else if (control.name === "ids") {
      trackCheck(control);
    }
    updateCheckAll();
    if (control === bulkSelect && bulkSelect.value === "change_category") chooseCategory();
  });

  function syncRows(updated) {
    const current = table.querySelector("tbody");
    const rows = new Map([...current.rows].map(row => [row.dataset.productRow, row]));
    let index = 0;
    for (const incoming of [...updated.rows]) {
      const id = incoming.dataset.productRow;
      const existing = rows.get(id);
      const row = existing?.outerHTML === incoming.outerHTML ? existing : incoming;
      if (current.rows[index] !== row) current.insertBefore(row, current.rows[index] ?? null);
      if (existing && existing !== row) existing.remove();
      rows.delete(id);
      if (id) {
        row.querySelector("[name=ids]").checked = selected.has(id);
      }
      index++;
    }
    for (const row of rows.values()) row.remove();
    updateCheckAll();
  }
  const paginationSelector = "[data-catalog-pagination]";
  let moreController;
  function showProgress(message = "") {
    const pagination = catalog.querySelector(paginationSelector);
    const count = table.querySelectorAll("[data-product-row]").length;
    pagination.querySelector("[data-catalog-progress]").textContent =
      message || `Показано ${count} из ${pagination.dataset.total} товаров`;
  }

  showProgress();
  catalog.addEventListener("click", async event => {
    const button = event.target.closest("[data-catalog-more]");
    if (!button || moreController || refreshController) return;
    const controller = moreController = new AbortController();
    button.disabled = true;
    showProgress("Загрузка товаров…");
    try {
      const url = new URL(button.dataset.catalogMore, location.href);
      url.searchParams.set("fragment", "1");
      const response = await request(url, {signal: controller.signal, cache: "no-store"});
      const doc = new DOMParser().parseFromString(await response.text(), "text/html");
      const pagination = doc.querySelector(paginationSelector);
      const incoming = doc.querySelector("tbody");
      if (!pagination || !incoming) throw new Error();
      if (controller.signal.aborted) return;
      const body = table.querySelector("tbody");
      const ids = new Set([...body.rows].map(row => row.dataset.productRow));
      const hadFocus = document.activeElement === button;
      preserveScroll([table, document.scrollingElement], () => {
        for (const row of [...incoming.rows]) {
          const id = row.dataset.productRow;
          if (!id || ids.has(id)) continue;
          ids.add(id);
          row.querySelector("[name=ids]").checked = selected.has(id);
          body.append(row);
        }
        catalog.querySelector(paginationSelector).replaceWith(pagination);
        if (hadFocus) (pagination.querySelector("[data-catalog-more]") || table).focus({preventScroll: true});
      });
      updateCheckAll();
      releaseBrokenPhotos();
      showProgress();
      document.dispatchEvent(new Event("management-list-refreshed"));
    } catch (error) {
      if (!controller.signal.aborted) showProgress("Не удалось загрузить товары. Повторите попытку.");
    } finally {
      button.disabled = false;
      moreController = null;
    }
  });

  let refreshController;
  async function refreshCatalog() {
    moreController?.abort();
    refreshController?.abort();
    const controller = refreshController = new AbortController();
    const url = new URL(location.href);
    url.searchParams.set("fragment", "1");
    try {
      const lastPage = Number(catalog.querySelector(paginationSelector).dataset.page);
      const requestedPage = Number(url.searchParams.get("page"));
      const firstPage = url.searchParams.has("page") ? Math.max(1, Number.isSafeInteger(requestedPage)
        && requestedPage > 0 ? requestedPage : lastPage) : 1;
      const documents = [];
      for (let page = firstPage; page <= Math.max(firstPage, lastPage); page++) {
        url.searchParams.set("page", page);
        const response = await request(url, {signal: controller.signal, cache: "no-store"});
        const doc = new DOMParser().parseFromString(await response.text(), "text/html");
        const pagination = doc.querySelector(paginationSelector);
        if (!pagination || !doc.querySelector("tbody")) throw new Error();
        documents.push(doc);
        if (!pagination.querySelector("[data-catalog-more]")) break;
      }
      const doc = documents[0];
      const rows = doc.querySelector("tbody");
      const actualFirstPage = doc.querySelector(paginationSelector).dataset.page;
      for (const next of documents.slice(1)) rows.append(...next.querySelector("tbody").rows);
      const tree = doc.querySelector("[data-category-tree]");
      const pagination = documents.at(-1).querySelector(paginationSelector);
      if (!rows || !tree || !pagination) throw new Error();
      if (controller.signal.aborted) return true;
      const previousTree = categories.querySelector("[data-category-tree]");
      for (const branch of previousTree.querySelectorAll("[data-category-branch]")) {
        layout.branches[branch.dataset.categoryBranch] = branch.open;
      }
      preserveScroll([table, categories], () => {
        syncRows(rows);
        window.enhanceStoreSelects?.(table);
        releaseBrokenPhotos();
        previousTree.replaceWith(tree);
        applyBranches();
        catalog.querySelector("[data-catalog-pagination]").replaceWith(pagination);
      });
      document.dispatchEvent(new Event("management-list-refreshed"));
      showProgress();
      if (firstPage !== Number(actualFirstPage)) {
        const current = new URL(location.href);
        current.searchParams.set("page", actualFirstPage);
        history.replaceState(history.state, "", current);
      }
      return true;
    } catch (error) {
      return error.name === "AbortError";
    } finally {
      if (refreshController === controller) refreshController = null;
    }
  }

  catalog.managementRefresh = refreshCatalog;

  catalog.managementEditor = createEditor(catalog, document.querySelector("#catalog-editor"), {
    context(link) {
      return {
        id: link.closest("[data-product-row]")?.dataset.productRow,
        nameLink: link.matches(".catalog-product-name"),
      };
    },
    restoreFocus({id, nameLink}) {
      const selector = nameLink ? ".catalog-product-name" : ".catalog-icon[data-management-editor]";
      return (id && bulk.querySelector(`[data-product-row="${id}"] ${selector}`)) || table;
    },
    refresh: refreshCatalog,
    notify(message) {
      announce(notice, message, message.includes("Не удалось") ? "error" : "success");
    },
  });
})();
