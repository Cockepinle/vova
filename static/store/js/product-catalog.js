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
    if (bulkSelect.value !== "change_category") return;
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
  let refreshController;
  async function refreshCatalog() {
    refreshController?.abort();
    const controller = refreshController = new AbortController();
    const url = new URL(location.href);
    url.searchParams.set("fragment", "1");
    try {
      const response = await request(url, {signal: controller.signal, cache: "no-store"});
      const doc = new DOMParser().parseFromString(await response.text(), "text/html");
      const rows = doc.querySelector("tbody");
      const tree = doc.querySelector("[data-category-tree]");
      const pagination = doc.querySelector("[data-catalog-pagination]");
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
      if (url.searchParams.has("page") && url.searchParams.get("page") !== pagination.dataset.page) {
        const current = new URL(location.href);
        current.searchParams.set("page", pagination.dataset.page);
        history.replaceState(history.state, "", current);
      }
      return true;
    } catch (error) {
      return error.name === "AbortError";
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
