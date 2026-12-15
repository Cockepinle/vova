function closeStoreSideDrawers(except) {
  document.querySelectorAll(".side-drawer.is-open").forEach(drawer => {
    if (drawer === except) return;
    drawer.classList.remove("is-open");
    drawer.setAttribute("aria-hidden", "true");
  });
}

function openStoreSideDrawer(drawer) {
  closeStoreSideDrawers(drawer);
  window.closeCartDrawer?.();
  drawer.classList.add("is-open");
  drawer.setAttribute("aria-hidden", "false");
}

function openStoreLogin(message) {
  try {
    if (message) sessionStorage.setItem("store-sign-in-message", message);
  } catch {
    // Sign-in remains available when storage is disabled.
  }
  window.location.assign("/account/sign-in/");
}

if (document.querySelector(".account-page-sign-in")) {
  let message;
  try {
    message = sessionStorage.getItem("store-sign-in-message");
    sessionStorage.removeItem("store-sign-in-message");
  } catch {
    // There is no stored message to show.
  }
  if (message) showAccountMessage(message);
}

function resetRegisterVerification() {
  const registerForm = document.querySelector(".account-form-register");

  if (!registerForm) {
    return;
  }

  const codeField = registerForm.querySelector(".account-code-field");
  const codeInput = codeField ? codeField.querySelector("input") : null;
  const submitButton = registerForm.querySelector(".account-submit");

  registerForm.dataset.verification = "";
  registerForm.dataset.email = "";

  if (codeField) {
    codeField.hidden = true;
  }

  if (codeInput) {
    codeInput.value = "";
  }

  if (submitButton) {
    submitButton.textContent = "Зарегистрироваться";
  }
}

function setActiveAccountForm(name) {
  document.querySelectorAll(".account-tab").forEach((item) => item.classList.toggle("is-active", item.dataset.tab === name));
  document.querySelectorAll(".account-form").forEach((item) => item.classList.remove("is-active"));
  document.querySelector(`.account-form-${name}`)?.classList.add("is-active");
}

function showPasswordResetStep(form, email, message) {
  form.dataset.verification = "1";
  form.dataset.email = email;
  form.querySelector(".reset-code-field").hidden = false;
  form.querySelector(".reset-password-field").hidden = false;
  form.querySelector(".account-submit").textContent = "Сменить пароль";
  form.querySelector('[name="code"]').focus();
  showAccountMessage(message || "Введите код из письма и новый пароль.");
}

function openCookieModal() {
  const modal = document.querySelector(".cookie-modal");

  if (!modal) {
    return;
  }

  let savedSettings = {};
  try { savedSettings = JSON.parse(localStorage.getItem("paklineCookieSettings") || "{}") || {}; } catch { /* The dialog works without storage. */ }
  const status = modal.querySelector(".cookie-status");
  if (status) status.hidden = true;
  const analyticsInput = modal.querySelector('input[name="analytics"]');
  const marketingInput = modal.querySelector('input[name="marketing"]');

  if (analyticsInput) {
    analyticsInput.checked = Boolean(savedSettings.analytics);
  }

  if (marketingInput) {
    marketingInput.checked = Boolean(savedSettings.marketing);
  }

  modal.classList.add("is-open");
  modal.setAttribute("aria-hidden", "false");
}

function closeCookieModal() {
  const modal = document.querySelector(".cookie-modal");

  if (!modal) {
    return;
  }

  modal.classList.remove("is-open");
  modal.setAttribute("aria-hidden", "true");
}

async function postJson(url, data) {
  let response;
  try {
    response = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Requested-With": "XMLHttpRequest",
        "X-CSRFToken": document.querySelector('.checkout-panel [name="csrfmiddlewaretoken"]').value,
      },
      body: JSON.stringify(data),
    });
  } catch {
    throw new Error("Не удалось связаться с сервером. Проверьте соединение и повторите попытку.");
  }
  const payload = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(payload.error || "Не удалось выполнить действие");
  }

  return payload;
}

function formDataToObject(form) {
  return Object.fromEntries(new FormData(form).entries());
}

function startFormSubmission(form) {
  if (form.getAttribute("aria-busy") === "true") return null;
  const button = form.querySelector('button[type="submit"]');
  form.setAttribute("aria-busy", "true");
  button.disabled = true;
  return () => {
    form.removeAttribute("aria-busy");
    button.disabled = false;
  };
}

function showAccountMessage(text, isError = false) {
  const messageBox = document.querySelector(".account-message");

  if (!messageBox) {
    return;
  }

  messageBox.textContent = text;
  messageBox.hidden = false;
  messageBox.classList.toggle("is-error", isError);
}

function formatPhone(value) {
  let digits = value.replace(/\D/g, "");

  if (digits.startsWith("8")) {
    digits = `7${digits.slice(1)}`;
  }

  if (!digits.startsWith("7")) {
    digits = `7${digits}`;
  }

  digits = digits.slice(0, 11);
  const phone = digits.slice(1);
  let result = "+7";

  if (phone.length > 0) {
    result += ` (${phone.slice(0, 3)}`;
  }

  if (phone.length >= 3) {
    result += ")";
  }

  if (phone.length > 3) {
    result += ` ${phone.slice(3, 6)}`;
  }

  if (phone.length > 6) {
    result += `-${phone.slice(6, 8)}`;
  }

  if (phone.length > 8) {
    result += `-${phone.slice(8, 10)}`;
  }

  return result;
}

function showVerificationStep(form, email, message) {
  const codeField = form.querySelector(".account-code-field");
  const submitButton = form.querySelector(".account-submit");

  form.dataset.verification = "1";
  form.dataset.email = email;

  if (codeField) {
    codeField.hidden = false;
    codeField.querySelector("input")?.focus();
  }

  if (submitButton) {
    submitButton.textContent = "Подтвердить email";
  }

  showAccountMessage(message || "Введите код из письма.");
}

document.addEventListener("input", (event) => {
  if (event.target.matches('.account-form-profile [name="email"]')) {
    setProfileCode(event.target.form, false);
  }
  const phoneInput = event.target.closest('input[name="phone"]');

  if (!phoneInput || phoneInput.form?.matches(".account-form-profile")) {
    return;
  }

  phoneInput.value = formatPhone(phoneInput.value);
});

function setProfileCode(form, required) {
  form.querySelector("[data-profile-code]").hidden = !required;
  form.elements.code.disabled = !required;
  form.elements.code.required = required;
  if (!required) form.elements.code.value = "";
}

function closeProfileForm(form) {
  form.reset();
  setProfileCode(form, false);
  form.classList.remove("is-active");
  const edit = document.querySelector(".account-profile-edit");
  edit.setAttribute("aria-expanded", "false");
  edit.focus();
}

async function submitProfile(form) {
  const finish = startFormSubmission(form);
  if (!finish) return;
  const cancel = form.querySelector(".account-profile-cancel");
  cancel.disabled = true;
  try {
    const response = await postJson(form.action, formDataToObject(form));
    showAccountMessage(response.message);
    if (response.verification_required) {
      setProfileCode(form, true);
      form.elements.code.focus();
      return;
    }
    const profile = response.profile;
    const checkout = document.querySelector(".checkout-panel");
    for (const [field, value] of Object.entries(profile)) {
      const input = form.elements[field];
      const checkoutInput = checkout?.elements[field === "name" ? "full_name" : field];
      if (checkoutInput) {
        if (checkoutInput.value === checkoutInput.defaultValue) checkoutInput.value = value;
        checkoutInput.defaultValue = value;
      }
      input.defaultValue = value;
      const summary = document.querySelector('[data-profile-value="' + field + '"]');
      const prefix = {company: "Компания: ", phone: "Телефон: "}[field];
      summary.hidden = Boolean(prefix && !value);
      summary.textContent = prefix && value ? prefix + value : field === "name" ? value || profile.email : field === "legal_address" ? value || "Не указан" : value;
    }
    closeProfileForm(form);
  } catch (error) {
    showAccountMessage(error.message, true);
  } finally {
    cancel.disabled = false;
    finish();
  }
}

document.addEventListener("submit", async (event) => {
  if (event.target.matches(".account-form-profile")) {
    event.preventDefault();
    await submitProfile(event.target);
    return;
  }
  const loginForm = event.target.closest(".account-form-login");
  const registerForm = event.target.closest(".account-form-register");
  const resetForm = event.target.closest(".account-form-reset");
  const requestForm = event.target.closest(".request-form");

  if (loginForm || registerForm) {
    event.preventDefault();
    const form = loginForm || registerForm;
    const finish = startFormSubmission(form);
    if (!finish) return;
    const data = formDataToObject(form);
    const isVerification = registerForm && registerForm.dataset.verification === "1";
    const url = loginForm ? "/account/login/" : isVerification ? "/account/verify/" : "/account/register/";
    const payload = isVerification ? { email: registerForm.dataset.email || data.email, code: data.code } : data;

    try {
      showAccountMessage("Отправляем данные…");
      const response = await postJson(url, payload);

      if (response.verification_required && registerForm) {
        showVerificationStep(registerForm, data.email, response.message);
        return;
      }

      window.location.assign(response.redirect_url);
    } catch (error) {
      showAccountMessage(error.message, true);
    } finally {
      finish();
    }
  }

  if (requestForm) {
    event.preventDefault();
    const message = requestForm.querySelector(".request-message");
    const finish = startFormSubmission(requestForm);
    if (!finish) return;

    try {
      if (message) {
        message.textContent = "Отправляем запрос…";
        message.hidden = false;
        message.classList.remove("is-error");
      }
      const payload = await postJson("/requests/create/", formDataToObject(requestForm));
      requestForm.reset();
      if (message) {
        message.textContent = payload.message || "Заявка сохранена.";
        message.hidden = false;
        message.classList.remove("is-error");
      }
    } catch (error) {
      if (message) {
        message.textContent = error.message;
        message.hidden = false;
        message.classList.add("is-error");
      }
    } finally {
      finish();
    }
  }

  if (resetForm) {
    event.preventDefault();
    const finish = startFormSubmission(resetForm);
    if (!finish) return;
    const data = formDataToObject(resetForm);
    const isVerification = resetForm.dataset.verification === "1";
    const url = isVerification ? "/account/password-reset/confirm/" : "/account/password-reset/";
    const payload = isVerification ? { email: resetForm.dataset.email || data.email, code: data.code, password: data.password } : { email: data.email };

    try {
      showAccountMessage("Отправляем данные…");
      const response = await postJson(url, payload);

      if (response.verification_required) {
        showPasswordResetStep(resetForm, data.email, response.message);
        return;
      }

      showAccountMessage(response.message || "Пароль изменён. Сейчас обновим страницу.");
      window.location.assign(response.redirect_url);
    } catch (error) {
      showAccountMessage(error.message, true);
    } finally {
      finish();
    }
  }

  const cookieForm = event.target.closest(".cookie-form");

  if (cookieForm) {
    event.preventDefault();
    try {
      localStorage.setItem(
      "paklineCookieSettings",
      JSON.stringify({
        necessary: true,
        analytics: cookieForm.elements.analytics.checked,
        marketing: cookieForm.elements.marketing.checked,
        updatedAt: new Date().toISOString(),
      })
      );
    } catch {
      const status = cookieForm.querySelector(".cookie-status");
      status.textContent = "Браузер не разрешил сохранить настройки cookie.";
      status.hidden = false;
      return;
    }
    closeCookieModal();
  }
});

document.addEventListener("click", async (event) => {
  const profileEdit = event.target.closest(".account-profile-edit");
  const profileCancel = event.target.closest(".account-profile-cancel");
  if (profileEdit || profileCancel) {
    const form = document.querySelector(".account-form-profile");
    document.querySelector(".account-message").hidden = true;
    if (profileCancel || form.classList.contains("is-active")) {
      if (form.getAttribute("aria-busy") !== "true") closeProfileForm(form);
    } else {
      form.classList.add("is-active");
      profileEdit.setAttribute("aria-expanded", "true");
      form.elements.name.focus();
    }
    return;
  }

  const cookieButton = event.target.closest(".js-cookie-settings");
  const cookieClose = event.target.closest(".cookie-close, .cookie-backdrop");
  const cookieSaveAll = event.target.closest(".cookie-save-all");
  const logoutButton = event.target.closest(".account-logout");
  const resetOpen = event.target.closest(".account-reset-open");
  const backLogin = event.target.closest(".account-back-login");
  const repeatButton = event.target.closest(".account-repeat-order");

  if (repeatButton) {
    repeatButton.disabled = true;
    try {
      const payload = await postJson(`/account/orders/${repeatButton.dataset.orderId}/repeat/`, {});
      showAccountMessage(payload.message);
      if (typeof window.applyRepeatedOrder === "function") window.applyRepeatedOrder(payload.cart);
    } catch (error) {
      showAccountMessage(error.message, true);
    } finally {
      repeatButton.disabled = false;
    }
    return;
  }

  if (cookieButton) {
    openCookieModal();
    return;
  }

  if (cookieClose) {
    closeCookieModal();
    return;
  }

  if (cookieSaveAll) {
    const form = cookieSaveAll.closest(".cookie-form");

    if (form) {
      form.elements.analytics.checked = true;
      form.elements.marketing.checked = true;
      form.requestSubmit();
    }

    return;
  }

  const accountTab = event.target.closest(".account-tab");

  if (accountTab && accountTab.dataset.tab !== "register") {
    resetRegisterVerification();
  }

  if (resetOpen) {
    setActiveAccountForm("reset");
    showAccountMessage("Введите email аккаунта — отправим код для смены пароля.");
    return;
  }

  if (backLogin) {
    setActiveAccountForm("login");
    return;
  }

  if (!logoutButton) {
    return;
  }

  if (logoutButton.disabled) return;
  logoutButton.disabled = true;
  try {
    const response = await postJson(logoutButton.dataset.url, {});
    window.location.assign(response.redirect_url);
  } catch (error) {
    showAccountMessage(error.message, true);
    logoutButton.disabled = false;
  }
});
