(() => {
  const root = document.querySelector("[data-management-content]");
  if (!root) return;
  const notice = document.querySelector(".workspace-notice");
  const {announce} = window.managementList;
  const messages = {
    published: "Опубликовано. Нажмите, чтобы скрыть",
    hidden: "Не опубликовано. Нажмите, чтобы опубликовать",
    draft: "Черновик. Нажмите, чтобы опубликовать",
  };

  function update(button, status) {
    button.dataset.published = status;
    button.value = status === "published" ? "hide" : "show";
    button.title = messages[status];
    button.setAttribute("aria-label", messages[status]);
    const preview = button.closest(".page-tree-row")?.querySelector("[data-publication-preview]");
    if (preview) {
      const url = new URL(preview.href);
      if (status === "published") url.searchParams.delete("preview");
      else url.searchParams.set("preview", "1");
      preview.href = url.href;
    }
    const publicLink = button.closest("[data-publication-document]")?.querySelector("[data-publication-public-link]");
    if (publicLink) publicLink.hidden = status !== "published";
  }

  async function save(form, button) {
    const csrf = form.elements.namedItem("csrfmiddlewaretoken")?.value;
    if (!csrf) throw new Error("Токен защиты отсутствует. Обновите страницу.");
    const body = new URLSearchParams({csrfmiddlewaretoken: csrf, workspace_visibility: button.value});
    const response = await fetch(button.formAction, {
      method: "POST", headers: {Accept: "application/json"}, body, redirect: "manual",
    });
    if (response.type === "opaqueredirect" || response.redirected || response.status === 401) {
      throw new Error("Сессия завершилась или доступ изменился. Войдите в панель повторно.");
    }
    const data = response.headers.get("Content-Type")?.includes("application/json")
      ? await response.json().catch(() => null) : null;
    if (!response.ok) {
      const errors = {
        400: "Передано недопустимое действие.",
        403: "Запрос отклонён. Проверьте права доступа и обновите страницу.",
        404: "Запись больше недоступна.",
        405: "Сервер не принимает изменение статуса по этому адресу.",
      };
      throw new Error(data?.error || errors[response.status] || `Ошибка сервера (${response.status}).`);
    }
    if (!Object.hasOwn(messages, data?.status)) throw new Error("Сервер не подтвердил новый статус.");
    return data.status;
  }

  root.addEventListener("submit", async event => {
    const button = event.submitter;
    if (!button?.matches("[data-publication-action]") || event.defaultPrevented) return;
    event.preventDefault();
    if (button.disabled) return;
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
    const restoreFocus = document.activeElement === button;
    const catalog = button.closest("[data-product-catalog]");
    const feedback = catalog?.querySelector("[data-catalog-notice]") || notice;
    feedback.classList.add("publication-notice", "mgmt-message");
    try {
      const status = await save(event.target, button);
      update(button, status);
      const filter = new URLSearchParams(location.search).get("status");
      const isFiltered = filter && filter !== status && ["product", "employee"].includes(button.dataset.publicationKind);
      const refreshed = !isFiltered || await root.managementRefresh();
      const text = catalog
        ? status === "published" ? "Товар опубликован." : "Товар снят с публикации."
        : status === "published" ? "Запись опубликована." : "Запись снята с публикации.";
      announce(feedback, refreshed ? text : text + " Не удалось обновить отфильтрованный список.", refreshed ? "success" : "error");
      if (document.activeElement === document.body && restoreFocus) {
        const focus = button.isConnected ? button : catalog?.querySelector(".catalog-table-wrap") || root;
        if (focus) {
          button.disabled = false;
          focus.focus({preventScroll: true});
        }
      }
    } catch (error) {
      announce(feedback, error instanceof TypeError ? "Не удалось связаться с сервером. Повторите попытку." : error.message, "error");
    } finally {
      button.disabled = false;
      button.removeAttribute("aria-busy");
    }
  });
})();
