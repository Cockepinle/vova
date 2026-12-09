const drawer = document.querySelector(".cart-drawer");
const cartItems = drawer.querySelector(".cart-items");
const cartTitleCount = drawer.querySelector(".cart-panel-header span");
const cartTotal = drawer.querySelector(".cart-total strong");
const cartFooter = drawer.querySelector(".cart-panel-footer");
const cartSummaryCount = drawer.querySelector("[data-cart-summary-count]");
const cartDiscount = drawer.querySelector("[data-cart-discount]");
const cartCard = drawer.querySelector("[data-cart-card]");
const cartEmpty = drawer.querySelector("[data-cart-empty]");
const cartWeight = drawer.querySelector("[data-cart-weight]");
const cartVolume = drawer.querySelector("[data-cart-volume]");
const cartBulkActions = drawer.querySelector(".cart-bulk-actions");
const cartSelectAll = drawer.querySelector(".cart-select-all");
const cartRemoveSelected = drawer.querySelector(".cart-remove-selected");
const checkoutDrawer = document.querySelector(".checkout-drawer");
const checkoutStorageOwner = checkoutDrawer?.dataset.checkoutOwner || "guest";
const checkoutDraftKey = "paklineCheckoutFormDraft:" + checkoutStorageOwner;
const checkoutOrderKey = "paklineCheckoutOrderId:" + checkoutStorageOwner;
let cartProductQuantities = {};
let cartActionPending = false;
let cartRevision = 0;
let cartRefreshRequest = null;
let cartLastSync = Date.now();
let cartSnapshot = null;
let storeFeedbackTimer;
let checkoutSubmitting = false;
let checkoutRevision = 0;
let checkoutDraftQueue = Promise.resolve();

function notifyStore(message, error = false, link = "") {
  const feedback = document.querySelector("[data-store-feedback]");
  if (!feedback) return;
  clearTimeout(storeFeedbackTimer);
  feedback.dataset.error = String(error);
  feedback.replaceChildren(message);
  if (link) {
    const delivery = document.createElement("a");
    delivery.href = link;
    delivery.target = "_blank";
    delivery.rel = "noopener";
    delivery.textContent = "Информация о доставке";
    feedback.append(" ", delivery);
  }
  feedback.classList.add("is-visible");
  storeFeedbackTimer = setTimeout(() => {
    feedback.classList.remove("is-visible");
    feedback.replaceChildren();
  }, link ? 10000 : error ? 5500 : 3500);
}

function setStoreButtonPending(button) {
  if (!button) return () => {};
  const disabled = button.disabled;
  const spinner = document.createElement("i");
  spinner.className = "store-action-spinner";
  spinner.setAttribute("aria-hidden", "true");
  button.append(spinner);
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  return () => {
    spinner.remove();
    button.disabled = disabled;
    button.removeAttribute("aria-busy");
  };
}

async function postStoreAction(url, payload) {
  let response;
  try {
    response = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Requested-With": "XMLHttpRequest",
        "X-CSRFToken": checkoutDrawer.querySelector('[name="csrfmiddlewaretoken"]').value,
      },
      body: JSON.stringify(payload),
    });
  } catch {
    throw new Error("Проверьте соединение и повторите попытку");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    if (data?.auth_required) window.openAccountDrawer?.(data.error);
    throw new Error(data?.error || "Не удалось выполнить действие");
  }
  return data;
}

async function runCartAction(button, action) {
  if (cartActionPending) return;
  cartActionPending = true;
  cartRevision += 1;
  const row = button?.closest(".cart-item");
  const restoreRowFocus = row && document.activeElement === button;
  const restore = setStoreButtonPending(button);
  const controls = [...drawer.querySelectorAll(".cart-remove, .cart-clear, .cart-remove-selected, .cart-favorite, .cart-checkout, .cart-invoice, .cart-quantity button")]
    .filter(control => control !== button && !control.disabled);
  controls.forEach(control => { control.disabled = true; });
  try {
    await action();
    return true;
  } catch (error) {
    notifyStore(error.message, true);
    return false;
  } finally {
    restore();
    controls.forEach(control => { control.disabled = false; });
    updateCartBulkState();
    cartActionPending = false;
    if (restoreRowFocus && !button.isConnected && drawer.classList.contains("is-open") && document.activeElement === document.body) {
      const updatedRow = cartItems.querySelector(`[data-product-id="${CSS.escape(row.dataset.productId)}"]`);
      const replacement = updatedRow?.querySelector(`.${CSS.escape(button.classList[0])}:not(:disabled)`);
      (replacement || updatedRow?.querySelector(".quantity-plus") || drawer.querySelector(".cart-close")).focus({preventScroll: true});
    }
  }
}

function applyCartMutation(cart, options) {
  renderCart(cart, options);
  try {
    localStorage.setItem("paklineCartChange", String(Date.now()));
  } catch {
    // Cart state is still available in the active tab.
  }
}


drawer.querySelectorAll(".cart-item").forEach((item) => {
  cartProductQuantities[item.dataset.productId] = Number(item.querySelector(".cart-quantity span").textContent);
});

function normalizeQuantityValue(value, minimum = 1, step = 1) {
  minimum = Math.max(1, Math.floor(Number(minimum) || 1));
  step = Math.max(1, Math.floor(Number(step) || 1));
  const requested = Number(value);
  const quantity = Math.max(minimum, Number.isFinite(requested) ? Math.floor(requested) : minimum);
  return minimum + Math.ceil((quantity - minimum) / step) * step;
}

function updateCartBadges(count) {
  document.querySelectorAll("#cart-count, [data-cart-count]").forEach((badge) => {
    badge.textContent = String(count);
  });
}

function openCartDrawer() {
  window.closeStoreSideDrawers?.();
  drawer.classList.add("is-open");
  drawer.setAttribute("aria-hidden", "false");
  refreshStaleCart();
}

function closeCartDrawer() {
  drawer.classList.remove("is-open");
  drawer.setAttribute("aria-hidden", "true");
}

window.closeCartDrawer = closeCartDrawer;

function saveCheckoutDraft() {
  if (!checkoutDrawer || checkoutSubmitting) return;
  const form = checkoutDrawer.querySelector(".checkout-panel");
  storeCheckoutFormDraft(form);
  if (!window.isAuthenticated) return;
  const revision = ++checkoutRevision;
  checkoutDraftQueue = checkoutDraftQueue.then(() => syncCheckoutDraft(form, revision));
}

async function syncCheckoutDraft(form, revision) {
  if (revision !== checkoutRevision || checkoutSubmitting) return;
  const method = form?.querySelector('input[name="payment_method"]:checked')?.value || "";
  const deliveryMethod = form?.querySelector('input[name="delivery_method"]:checked')?.value || "pickup";
  const deliveryAddress = form?.querySelector('[name="delivery_address"]')?.value || "";
  const storedId = form.elements.checkout_order_id.value;
  const csrfToken = form?.querySelector('[name="csrfmiddlewaretoken"]')?.value || "";
  let response;
  let payload;
  try {
    response = await fetch("/cart/checkout/start/", {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest", "X-CSRFToken": csrfToken},
      body: JSON.stringify({payment_method: method, delivery_method: deliveryMethod, delivery_address: deliveryAddress, checkout_order_id: storedId}),
    });
    payload = await response.json().catch(() => ({}));
  } catch (error) {
    payload = {error: "Не удалось связаться с сервером. Введённые данные сохранены; проверьте соединение и повторите попытку."};
  }
  if (revision !== checkoutRevision || checkoutSubmitting) return;
  if (response?.ok && payload.checkout_order_id) {
    form.elements.checkout_order_id.value = String(payload.checkout_order_id);
    try {
      sessionStorage.setItem(checkoutOrderKey, form.elements.checkout_order_id.value);
    } catch {}
  } else if (checkoutDrawer.classList.contains("is-open")) {
    const message = form?.querySelector(".checkout-message");
    if (message) {
      message.hidden = false;
      message.classList.add("is-error");
      message.textContent = payload.error || "Не удалось обновить параметры заказа";
    }
  }
}

function storeCheckoutFormDraft(form) {
  if (!form) return;
  const draft = Object.fromEntries(
    [...new FormData(form).entries()].filter(([name]) => !["checkout_order_id", "csrfmiddlewaretoken"].includes(name)),
  );
  for (const field of form.querySelectorAll("[data-invoice-fields] input")) draft[field.name] = field.value;
  try {
    sessionStorage.setItem(checkoutDraftKey, JSON.stringify(draft));
  } catch (_) {
    // Keep the checkout functional if the browser blocks session storage.
  }
}

function restoreCheckoutFormDraft(form) {
  if (!form) return;
  let draft;
  try {
    draft = JSON.parse(sessionStorage.getItem(checkoutDraftKey) || "null");
  } catch (_) {
    sessionStorage.removeItem(checkoutDraftKey);
    return;
  }
  if (!draft || typeof draft !== "object") return;
  Object.entries(draft).forEach(([name, value]) => {
    form.querySelectorAll(`[name="${CSS.escape(name)}"]`).forEach((field) => {
      if (field.type === "radio") {
        field.checked = field.value === value;
      } else {
        field.value = value;
      }
    });
  });
}

function syncInvoiceFields(form) {
  const invoice = form.querySelector('input[name="payment_method"]:checked')?.value === "invoice";
  const fields = form.querySelector("[data-invoice-fields]");
  fields.hidden = fields.disabled = !invoice;
  form.elements.company.required = invoice;
  form.querySelector("[data-checkout-company-label]").textContent = invoice ? "Компания *" : "Компания";
}

function openCheckoutDrawer(paymentMethod = "") {
  if (!checkoutDrawer || checkoutSubmitting) {
    return;
  }

  const checkoutForm = checkoutDrawer.querySelector(".checkout-panel");
  const message = checkoutDrawer.querySelector(".checkout-message");
  const submitButton = checkoutDrawer.querySelector(".checkout-submit");

  if (message) {
    message.hidden = true;
    message.textContent = "";
    message.classList.remove("is-error");
  }

  if (submitButton) {
    submitButton.disabled = false;
    submitButton.textContent = "Отправить заказ";
  }

  if (checkoutForm) {
    restoreCheckoutFormDraft(checkoutForm);
    if (paymentMethod) {
      const option = checkoutForm.querySelector(`input[name="payment_method"][value="${paymentMethod}"]`);
      if (option) option.checked = true;
    }
    syncInvoiceFields(checkoutForm);
    try {
      const storedId = sessionStorage.getItem(checkoutOrderKey);
      if (storedId) checkoutForm.elements.checkout_order_id.value = storedId;
    } catch {}
  }

  checkoutDrawer.classList.add("is-open");
  checkoutDrawer.setAttribute("aria-hidden", "false");
  saveCheckoutDraft();
}

function closeCheckoutDrawer() {
  if (!checkoutDrawer) {
    return;
  }

  checkoutDrawer.classList.remove("is-open");
  checkoutDrawer.setAttribute("aria-hidden", "true");
}

window.openCheckoutDrawer = openCheckoutDrawer;

function updateCartBulkState() {
  const checkboxes = Array.from(drawer.querySelectorAll(".cart-select-item"));
  const selected = checkboxes.filter((checkbox) => checkbox.checked);

  if (cartBulkActions) {
    cartBulkActions.hidden = checkboxes.length === 0;
  }

  if (cartSelectAll) {
    cartSelectAll.checked = checkboxes.length > 0 && selected.length === checkboxes.length;
    cartSelectAll.indeterminate = selected.length > 0 && selected.length < checkboxes.length;
  }

  if (cartRemoveSelected) {
    cartRemoveSelected.disabled = selected.length === 0;
    cartRemoveSelected.textContent = selected.length > 0 ? `Удалить выбранные (${selected.length})` : "Удалить выбранные";
  }
}

function syncProductCards(cart) {
  const previous = cartProductQuantities;
  const quantities = Object.fromEntries(cart.items.map(item => [item.id, item.quantity]));
  cartProductQuantities = quantities;
  window.syncFavoriteCart?.();

  document.querySelectorAll(".product-card[data-product-id], .catalog-card[data-product-id], .product-modal[data-product-id]").forEach(card => {
    const productId = card.dataset.productId;
    const quantity = quantities[productId] || 0;
    if (quantity === (previous[productId] || 0)) return;
    const input = card.querySelector(".quantity-input");
    const button = card.querySelector(".add-to-cart");
    card.classList.toggle("is-in-cart", quantity > 0);
    if (input && !input.disabled) input.value = String(quantity || input.min || 1);
    if (button && !button.hasAttribute("data-purchase-disabled") && (!button.disabled || button.hasAttribute("aria-busy"))) {
      button.textContent = quantity ? "В корзине" : "В корзину";
    }
  });

  document.querySelectorAll("[data-card-remove]").forEach(button => {
    const productId = button.dataset.cardRemove || button.closest("[data-product-id]")?.dataset.productId;
    button.hidden = !quantities[productId] || button.closest("[data-cart-preview]") !== null;
  });

  document.querySelectorAll("[data-add-detail-product]:not([data-purchase-disabled])").forEach(button => {
    const productId = button.dataset.addDetailProduct;
    const quantity = quantities[productId] || 0;
    if (quantity === (previous[productId] || 0)) return;
    button.textContent = quantity ? "В корзине" : "В корзину";
    const input = button.closest(".product-detail-purchase")?.querySelector(".quantity-input");
    if (input && !input.disabled) input.value = String(quantity || input.min || 1);
  });
}

function isProductFavorite(productId) {
  if (typeof window.isProductFavorite === "function") {
    return window.isProductFavorite(productId);
  }

  return Boolean(document.querySelector(`[data-product-id="${productId}"] .favorite-button.is-active`));
}

function groupDrawerNumber(value) {
  const [integer, fraction] = String(value).split(".");
  return integer.replace(/\B(?=(\d{3})+$)/g, " ") + (fraction === undefined ? "" : "." + fraction);
}

function updateDrawerProduct(card, product) {
  card.dataset.productId = product.id;
  card.dataset.product = JSON.stringify(product);
  card.querySelector(".drawer-product-photo").src = product.image;
  const variant = card.querySelector("[data-drawer-variant]");
  variant.hidden = !product.variant_name;
  variant.querySelector("span").textContent = product.variant_name || "";
  card.querySelector("[data-drawer-specs]").replaceChildren(...product.drawer_specs.map(([label, value]) => {
    const spec = document.createElement("span");
    const name = document.createElement("strong");
    name.textContent = label;
    spec.append(name, " " + value);
    return spec;
  }));
  const oldPrice = card.querySelector("[data-drawer-old-price]");
  oldPrice.hidden = !product.old_price;
  oldPrice.textContent = product.old_price ? groupDrawerNumber(product.old_price) + " ₽" : "";
  card.querySelector("[data-drawer-price]").textContent = groupDrawerNumber(product.price) + " ₽";
  card.querySelector("[data-drawer-unit]").textContent = "/ " + product.unit;
}

function renderCart(cart, {saveDraft = true} = {}) {
  cartLastSync = Date.now();
  const snapshot = JSON.stringify(cart);
  if (snapshot === cartSnapshot) return;
  cartSnapshot = snapshot;
  const selected = new Set([...cartItems.querySelectorAll(".cart-select-item:checked")]
    .map(input => input.closest(".cart-item").dataset.productId));
  cartTitleCount.textContent = `(${groupDrawerNumber(cart.count)})`;
  cartTotal.textContent = `${groupDrawerNumber(cart.total)} ₽`;
  cartFooter.hidden = !cart.items.length;
  cartSummaryCount.textContent = groupDrawerNumber(cart.count);
  cartDiscount.hidden = !Number(cart.discount);
  cartDiscount.querySelector("strong").textContent = `${groupDrawerNumber(cart.discount)} ₽`;
  const checkoutTotal = checkoutDrawer?.querySelector("[data-checkout-total]");
  if (checkoutTotal) checkoutTotal.textContent = `${cart.total} ₽`;
  if (cartWeight) cartWeight.textContent = cart.total_weight_kg == null ? "Недостаточно данных" : `${cart.total_weight_kg} кг`;
  if (cartVolume) cartVolume.textContent = cart.total_volume_m3 == null ? "Недостаточно данных" : `${cart.total_volume_m3} м³`;
  updateCartBadges(cart.count);
  const mobileTotal = document.querySelector("[data-mobile-cart-total]");
  if (mobileTotal) {
    const [rubles, kopecks] = cart.total.split(".");
    const groupedRubles = groupDrawerNumber(rubles);
    mobileTotal.textContent = groupedRubles + (kopecks && kopecks !== "00" ? "," + kopecks : "") + " ₽";
  }
  syncProductCards(cart);

  if (!cart.items.length) {
    cartItems.replaceChildren(cartEmpty.content.cloneNode(true));
    updateCartBulkState();
    return;
  }

  cartItems.replaceChildren(...cart.items.map(item => {
    const card = cartCard.content.firstElementChild.cloneNode(true);
    updateDrawerProduct(card, item.product);
    if (item.sku) card.querySelector(".drawer-product-sku").textContent = item.sku;
    card.querySelector("h3").textContent = item.name;
    card.querySelector(".cart-select-item").checked = selected.has(item.id);
    const favorite = card.querySelector(".cart-favorite");
    const active = isProductFavorite(item.id);
    favorite.classList.toggle("is-active", active);
    favorite.setAttribute("aria-pressed", String(active));
    favorite.setAttribute("aria-label", active ? favorite.dataset.removeLabel : favorite.dataset.addLabel);
    card.querySelector(".cart-quantity span").textContent = item.quantity;
    card.querySelector(".quantity-minus").disabled = item.quantity <= item.min_quantity;
    card.querySelector(".cart-line-total").textContent = groupDrawerNumber(item.line_total) + " ₽";
    const [minimum, step] = card.querySelectorAll(".cart-min-quantity span");
    minimum.textContent = item.min_quantity;
    step.textContent = item.product.quantity_step;
    return card;
  }));
  updateCartBulkState();
  if (saveDraft && checkoutDrawer?.classList.contains("is-open") && window.isAuthenticated) {
    saveCheckoutDraft();
  }
}

function refreshCartFromApi() {
  if (cartActionPending) return;
  if (cartRefreshRequest) return cartRefreshRequest;
  const revision = cartRevision;
  cartRefreshRequest = (async () => {
    try {
      const response = await fetch("/api/cart/", {headers: {"X-Requested-With": "XMLHttpRequest"}});
      if (!response.ok) return;
      const cart = await response.json();
      if (revision === cartRevision && !cartActionPending) renderCart(cart, {saveDraft: false});
    } catch {
      // Keep the last known cart if the refresh fails.
    }
  })().finally(() => { cartRefreshRequest = null; });
  return cartRefreshRequest;
}

function refreshStaleCart() {
  if (Date.now() - cartLastSync >= 30000) refreshCartFromApi();
}

async function addProductToCart(productId, quantity, button, {replaceQuantity = false} = {}) {
  if (cartActionPending) return;
  const currentQuantity = cartProductQuantities[productId] || 0;
  if (currentQuantity && (!replaceQuantity || currentQuantity === quantity)) {
    return;
  }

  return runCartAction(button, async () => {
    const endpoint = currentQuantity ? "/cart/update/" : "/cart/add/";
    const {already_in_cart: alreadyInCart, ...cart} = await postStoreAction(endpoint, {product_id: productId, quantity, if_absent: true});
    applyCartMutation(cart);
    if (button) button.textContent = "В корзине";
    if (currentQuantity) {
      notifyStore("Количество обновлено");
    } else {
      notifyStore(alreadyInCart ? "Товар уже в корзине" : "Товар добавлен в корзину");
    }
  });
}

async function updateProductInCart(productId, quantity, button, input) {
  if (quantity > 0 && quantity === cartProductQuantities[productId]) return;
  const updated = await runCartAction(button, async () => {
    const cart = await postStoreAction("/cart/update/", {product_id: productId, quantity});
    applyCartMutation(cart);
    notifyStore(quantity ? "Количество обновлено" : "Товар удалён из корзины");
  });
  if (!updated && input) input.value = String(cartProductQuantities[productId] || input.min);
  window.syncFavoriteCart?.();
}

window.addProductToCart = addProductToCart;
window.setProductCartQuantity = updateProductInCart;
window.openCartDrawer = openCartDrawer;
window.applyRepeatedOrder = (cart) => {
  applyCartMutation(cart);
  openCartDrawer();
};
window.getProductCartQuantity = (productId) => cartProductQuantities[productId] || 0;
window.refreshCartFromApi = refreshCartFromApi;

function removeSelectedCartItems(button) {
  const productIds = [...drawer.querySelectorAll(".cart-select-item:checked")]
    .map(checkbox => checkbox.closest(".cart-item").dataset.productId);

  if (!productIds.length) return;
  return runCartAction(button, async () => {
    const cart = await postStoreAction("/cart/update/", {product_ids: productIds, quantity: 0});
    applyCartMutation(cart);
    notifyStore("Выбранные товары удалены из корзины");
  });
}

document.addEventListener("click", (event) => {
  const removeCardProduct = event.target.closest("[data-card-remove]");
  if (removeCardProduct) {
    const productId = removeCardProduct.dataset.cardRemove || removeCardProduct.closest("[data-product-id]")?.dataset.productId;
    if (productId) updateProductInCart(productId, 0, removeCardProduct);
    return;
  }
  const cartTrigger = event.target.closest(".js-cart-open");
  if (cartTrigger) {
    if (drawer.classList.contains("is-open") && cartTrigger.closest(".mobile-actions")) closeCartDrawer();
    else {
      cartTrigger.focus({preventScroll: true});
      openCartDrawer();
    }
  }

  const otherSection = event.target.closest(".mobile-actions .js-account-open, .mobile-actions .js-favorites-open");
  if (otherSection) otherSection.focus({preventScroll: true});
  if (event.target.closest(".cart-close") || (event.target === drawer && !matchMedia("(min-width: 721px)").matches)) {
    closeCartDrawer();
  }

  const cartItem = event.target.closest(".cart-item");

  if (event.target.closest(".cart-select-all")) {
    drawer.querySelectorAll(".cart-select-item").forEach((checkbox) => {
      checkbox.checked = event.target.checked;
    });
    updateCartBulkState();
    return;
  }

  if (event.target.closest(".cart-select-item")) {
    updateCartBulkState();
    return;
  }

  if (event.target.closest(".cart-remove-selected")) {
    removeSelectedCartItems(event.target.closest(".cart-remove-selected"));
    return;
  }

  const clearButton = event.target.closest(".cart-clear");
  if (clearButton) {
    runCartAction(clearButton, async () => {
      const cart = await postStoreAction("/cart/clear/", {});
      applyCartMutation(cart);
      notifyStore("Корзина очищена");
    });
    return;
  }

  if (event.target.closest(".cart-checkout, .cart-invoice")) {
    if (cartActionPending || !cartItems.querySelector(".cart-item")) {
      return;
    }

    if (!window.isAuthenticated && typeof window.openAccountDrawer === "function") {
      sessionStorage.setItem("paklinePendingCheckout", "1");
      window.openAccountDrawer("Войдите или зарегистрируйтесь, чтобы оформить заказ. Корзина сохранится.");
      return;
    }

    if (typeof window.openCheckoutDrawer === "function") {
      window.openCheckoutDrawer(event.target.closest(".cart-invoice") ? "invoice" : "");
    }

    return;
  }

  if (cartItem && event.target.closest(".cart-remove")) {
    updateProductInCart(cartItem.dataset.productId, 0, event.target.closest(".cart-remove"));
  }

  if (cartItem && event.target.closest(".cart-drawer .quantity-minus")) {
    const value = cartItem.querySelector(".cart-quantity span");
    const product = JSON.parse(cartItem.dataset.product);
    const minimum = Math.max(1, Number(product.min_quantity) || 1);
    const step = Math.max(1, Number(product.quantity_step) || 1);
    updateProductInCart(cartItem.dataset.productId, Math.max(minimum, Number(value.textContent) - step), event.target.closest(".quantity-minus"));
  }

  if (cartItem && event.target.closest(".cart-drawer .quantity-plus")) {
    const value = cartItem.querySelector(".cart-quantity span");
    const product = JSON.parse(cartItem.dataset.product);
    const step = Math.max(1, Number(product.quantity_step) || 1);
    updateProductInCart(cartItem.dataset.productId, Number(value.textContent) + step, event.target.closest(".quantity-plus"));
  }

  if (cartItem && !event.target.closest("button, input, label, .quantity-control")) {
    const product = JSON.parse(cartItem.dataset.product);

    if (typeof window.openProductDetails === "function") {
      openProductDetails(product);
    } else {
      window.location.href = `/catalog/?product=${encodeURIComponent(product.id)}`;
    }
  }
});

document.addEventListener("submit", async (event) => {
  const checkoutForm = event.target.closest(".checkout-panel");

  if (!checkoutForm) {
    return;
  }

  event.preventDefault();
  const message = checkoutForm.querySelector(".checkout-message");
  const submitButton = checkoutForm.querySelector(".checkout-submit");
  if (checkoutSubmitting || submitButton?.disabled) return;
  checkoutSubmitting = true;
  checkoutRevision++;

  if (submitButton) {
    submitButton.disabled = true;
    submitButton.textContent = "Отправляем";
  }

  let response;
  let payload;
  try {
    await checkoutDraftQueue;
    response = await fetch("/cart/checkout/", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Requested-With": "XMLHttpRequest",
        "X-CSRFToken": checkoutForm.querySelector('[name="csrfmiddlewaretoken"]')?.value || "",
      },
      body: JSON.stringify(Object.fromEntries(new FormData(checkoutForm).entries())),
    });
    payload = await response.json().catch(() => ({}));
  } catch (error) {
    payload = {error: "Не удалось связаться с сервером. Введённые данные сохранены; проверьте соединение и повторите попытку."};
  }
  checkoutSubmitting = false;
  const requestSucceeded = Boolean(response?.ok && payload.ok === true && payload.cart);

  if (message) {
    message.hidden = false;
    message.classList.toggle("is-error", !requestSucceeded);
    message.textContent = payload.message || payload.error || "Не удалось оформить заказ";
  }

  if (requestSucceeded) {
    applyCartMutation(payload.cart, {saveDraft: false});
    try {
      sessionStorage.removeItem(checkoutOrderKey);
      sessionStorage.removeItem(checkoutDraftKey);
    } catch {}
    checkoutForm.reset();
    syncInvoiceFields(checkoutForm);
    checkoutForm.elements.checkout_order_id.value = "";
    if (submitButton) {
      submitButton.textContent = "Заказ принят";
      submitButton.disabled = true;
    }
    closeCheckoutDrawer();
    closeCartDrawer();
    notifyStore(payload.message || "Заказ успешно отправлен! Наш менеджер свяжется с вами.", false, payload.delivery_url);
    if (payload.payment_url) window.location.assign(payload.payment_url);
    return;
  }

  if (submitButton) {
    submitButton.disabled = false;
    submitButton.textContent = "Отправить заказ";
  }
});

document.addEventListener("click", (event) => {
  if (event.target.closest(".checkout-close, .checkout-drawer .drawer-backdrop")) {
    closeCheckoutDrawer();
  }
});

document.addEventListener("change", (event) => {
  if (event.target.matches('.checkout-panel input[name="payment_method"]')) syncInvoiceFields(event.target.form);
  if (event.target.matches('.checkout-panel input[name="payment_method"], .checkout-panel input[name="delivery_method"], .checkout-panel input[name="delivery_address"]')) saveCheckoutDraft();
});

document.addEventListener("input", (event) => {
  const form = event.target.closest(".checkout-panel");
  if (form) storeCheckoutFormDraft(form);
});

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) refreshStaleCart();
});
window.addEventListener("storage", (event) => {
  if (event.key !== "paklineCartChange") return;
  cartLastSync = 0;
  if (!document.hidden) refreshCartFromApi();
});

updateCartBulkState();

if (window.isAuthenticated && sessionStorage.getItem("paklinePendingCheckout") === "1") {
  sessionStorage.removeItem("paklinePendingCheckout");
  openCartDrawer();
  openCheckoutDrawer();
}
