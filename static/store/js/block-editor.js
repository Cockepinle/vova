(() => {
  const form = document.querySelector("[data-page-editor]");
  const dialog = document.querySelector("[data-block-preview]");
  const open = document.querySelector("[data-block-preview-open]");

  if (dialog) {
    const frame = dialog.querySelector("iframe");
    const stage = dialog.querySelector("[data-preview-viewport]");
    const previewRequest = dialog.querySelector("[data-preview-request]");
    open.addEventListener("click", () => {
      dialog.showModal();
      if (!form) {
        frame.src = frame.dataset.previewUrl;
        return;
      }
      const inputs = [];
      for (const [name, value] of new FormData(form)) {
        const input = document.createElement("input");
        input.type = "hidden";
        input.name = name;
        input.value = value;
        inputs.push(input);
      }
      previewRequest.replaceChildren(...inputs);
      previewRequest.submit();
    });
    frame.addEventListener("load", () => {
      frame.contentDocument?.addEventListener("keydown", event => {
        if (event.key === "Escape") dialog.close();
      });
      frame.contentDocument?.addEventListener("click", event => {
        if (event.target.closest("a")) event.preventDefault();
      });
    });
    dialog.addEventListener("close", () => {
      frame.src = "about:blank";
      previewRequest.replaceChildren();
      open.focus({preventScroll: true});
    });
    for (const button of dialog.querySelectorAll("[data-preview-device]")) {
      button.addEventListener("click", () => {
        stage.dataset.previewViewport = button.dataset.previewDevice;
        stage.scrollLeft = 0;
        dialog.querySelector('[aria-pressed="true"]').setAttribute("aria-pressed", "false");
        button.setAttribute("aria-pressed", "true");
      });
    }
  }

  if (!form) return;
  const lengthPattern = /^((?:\d+(?:\.\d+)?|\.\d+))(px|rem)?$/;
  const weights = ["Тонкий", "Сверхлёгкий", "Лёгкий", "Обычный", "Средний",
    "Полужирный", "Жирный", "Очень жирный", "Сверхжирный"]
    .map((label, index) => [String((index + 1) * 100), label]);
  const font = form.elements["style-font-family"];
  let weightOptions;
  function select(options, label) {
    const control = document.createElement("select");
    control.setAttribute("aria-label", label);
    for (const [value, text] of options) control.add(new Option(text, value));
    return control;
  }

  function button(text, action) {
    const control = document.createElement("button");
    control.type = "button";
    control.className = "ghost-button";
    control.textContent = text;
    control.addEventListener("click", action);
    return control;
  }

  function label(text, ...controls) {
    const wrapper = document.createElement("label");
    wrapper.append(text, ...controls);
    return wrapper;
  }

  for (const field of form.querySelectorAll("[data-block-style]")) {
    const key = field.dataset.blockStyle;
    const source = form.elements["style-" + key];
    const title = field.firstElementChild.textContent;
    source.type = "hidden";
    source.disabled = true;
    const resetFlag = document.createElement("input");
    resetFlag.type = "hidden";
    resetFlag.name = "reset-" + key;
    resetFlag.disabled = true;
    resetFlag.value = "1";
    field.append(resetFlag);

    const controls = document.createElement("div");
    controls.className = "block-style-controls";
    field.append(controls);
    const legacy = document.createElement("small");
    legacy.className = "muted";
    let renderValue;
    let validate = () => true;
    function write(value, reset = false) {
      resetFlag.disabled = !reset;
      source.disabled = !value;
      source.value = value;
      source.dispatchEvent(new Event("input", {bubbles: true}));
    }

    if (key === "color" || key.endsWith("-color")) {
      const picker = document.createElement("input");
      picker.type = "color";
      picker.setAttribute("aria-label", title + " — палитра");
      const hex = document.createElement("input");
      hex.maxLength = 9;
      hex.placeholder = "#RRGGBB";
      hex.setAttribute("aria-label", title + " — HEX");
      const swatch = document.createElement("span");
      swatch.className = "block-color-swatch";
      swatch.setAttribute("aria-hidden", "true");
      const hexPattern = /^#(?:[\da-f]{3}|[\da-f]{4}|[\da-f]{6}|[\da-f]{8})$/i;
      const displayColor = value => {
        let rgb = value.slice(1);
        if (rgb.length <= 4) rgb = [...rgb].map(digit => digit + digit).join("");
        picker.value = hexPattern.test(value) ? "#" + rgb.slice(0, 6) : "#000000";
        swatch.style.backgroundColor = "";
        swatch.style.backgroundColor = value;
        swatch.classList.toggle("transparent", value === "transparent");
      };
      renderValue = value => {
        hex.value = hexPattern.test(value) ? value : "";
        hex.setCustomValidity("");
        displayColor(value);
        return !value || hexPattern.test(value) || value === "transparent";
      };
      picker.addEventListener("input", () => { write(picker.value); renderValue(source.value); legacy.hidden = true; });
      hex.addEventListener("input", () => {
        const value = hex.value.trim();
        hex.setCustomValidity(value && !hexPattern.test(value) ? "Введите HEX-код, например #2456AA." : "");
        if (!hex.validationMessage) {
          write(value);
          displayColor(value);
          legacy.hidden = true;
        }
      });
      validate = () => hex.reportValidity();
      controls.append(picker, hex, swatch);
      if (key === "background-color") controls.append(button("Прозрачный", () => {
        write("transparent"); renderValue(source.value); legacy.hidden = true;
      }));
    } else if (key === "font-family" || key === "font-weight" || key === "text-align") {
      const control = select([["", "По умолчанию"]], title);
      if (key === "font-family") control.append(form.querySelector("[data-block-fonts]").content.cloneNode(true));
      if (key === "font-weight") {
        for (const [value, text] of weights) control.add(new Option(text, value));
        weightOptions = control;
      }
      if (key === "text-align") {
        for (const [value, text] of [["left", "По левому краю"], ["center", "По центру"],
          ["right", "По правому краю"], ["justify", "По ширине"]]) control.add(new Option(text, value));
      }
      renderValue = value => {
        const found = [...control.options].some(option => option.value === value);
        control.value = found ? value : "";
        return found;
      };
      control.addEventListener("change", () => { write(control.value, !control.value); legacy.hidden = true; });
      controls.append(control);
    } else {
      const isFont = key === "font-size";
      const number = document.createElement("input");
      number.type = "number";
      number.step = "any";
      number.placeholder = "По умолчанию";
      number.setAttribute("aria-label", title);
      const unit = select([["px", "px"], ["rem", "rem"]], "Единица · " + title);
      function updateLimits() {
        const ratio = unit.value === "px" ? 1 : 16;
        number.min = (isFont ? 12 : 0) / ratio;
        number.max = (isFont ? 64 : 32) / ratio;
      }
      function serialize() {
        updateLimits();
        write(number.value === "" ? "" : number.value + unit.value);
        legacy.hidden = true;
      }
      renderValue = value => {
        const match = value.match(lengthPattern);
        unit.value = match?.[2] ?? "px";
        updateLimits();
        number.value = match?.[1] ?? "";
        if (!number.validity.valid) number.value = "";
        return !value || number.value !== "";
      };
      validate = () => number.reportValidity();
      number.addEventListener("input", serialize);
      unit.addEventListener("change", serialize);
      controls.append(label(title, number, unit));
      const sizes = isFont ? [12, 14, 16, 18, 24, 32, 48, 64] : [0, 4, 8, 12, 16, 24, 32];
      const preset = select([["", "Готовый размер"], ...sizes.map(size => [size, size + " px"])], "Готовый размер · " + title);
      preset.addEventListener("change", () => {
        if (!preset.value) return;
        renderValue(preset.value + "px");
        serialize();
        preset.value = "";
      });
      controls.append(preset);
    }

    legacy.hidden = renderValue(source.value);
    legacy.textContent = source.value ? "Сохранённое значение: " + source.value :
      "";
    controls.append(button("Сбросить", () => {
      write("", true);
      renderValue("");
      legacy.hidden = true;
    }));
    field.append(legacy);
    controls.addEventListener("invalid", () => { field.closest("details").open = true; }, true);
    form.addEventListener("submit", event => {
      if (!validate()) {
        field.closest("details").open = true;
        field.querySelector(":invalid")?.reportValidity();
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    }, true);
  }

  function updateWeights() {
    if (!weightOptions) return;
    for (const option of weightOptions.options) {
      option.disabled = Boolean(font.value && font.value !== "monospace" && option.value
        && !["400", "700", weightOptions.value].includes(option.value));
    }
  }
  font?.addEventListener("input", updateWeights);
  weightOptions?.addEventListener("change", updateWeights);
  updateWeights();
})();
