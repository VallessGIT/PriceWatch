function filterStores(city, store, options) {
  const selected = store.value;
  store.replaceChildren(...options.filter(o => !o.value || !city.value || o.dataset.city === city.value));
  store.value = selected;
  if (store.selectedIndex < 0) store.selectedIndex = 0;
}

document.querySelectorAll("select:not([multiple])").forEach(select => {
  const control = document.createElement("div");
  control.className = "select-control";
  const value = document.createElement("span");
  value.className = "select-value";
  value.setAttribute("aria-hidden", "true");
  select.before(control);
  control.append(select, value);
  const update = () => {
    value.textContent = select.selectedOptions[0]?.textContent.trim() || "";
    select.title = value.textContent;
  };
  select.addEventListener("change", update);
  select.form?.addEventListener("reset", () => requestAnimationFrame(update));
  update();
});

document.addEventListener("error", event => {
  const image = event.target;
  if (image instanceof HTMLImageElement && image.matches(".product-thumb, .product-photo") && !image.dataset.fallbackUsed) {
    image.dataset.fallbackUsed = "true";
    image.src = "/static/prices/product-placeholder.svg";
  }
}, true);

document.querySelectorAll("[data-loading-form]").forEach(form => {
  const clearSelect = select => {
    select.value = "";
    select.dispatchEvent(new Event("change", { bubbles: true }));
  };
  const city = form.querySelector('select[name="city"]');
  const point = form.querySelector('select[name="point"]');
  if (city && point) {
    const options = Array.from(point.options);
    filterStores(city, point, options);
    city.addEventListener("change", () => {
      filterStores(city, point, options);
      clearSelect(point);
    });
    point.addEventListener("change", () => {
      const mode = point.selectedOptions[0]?.dataset.mode;
      if (mode) form.querySelectorAll('[name="fulfillment"]').forEach(input => {
        input.checked = input.value === mode;
      });
    });
  }
  form.querySelectorAll('[name="fulfillment"]').forEach(input => {
    input.addEventListener("change", () => {
      if (point) clearSelect(point);
    });
  });
  const series = form.querySelector('select[name="series"]');
  if (point && series) point.addEventListener("change", () => {
    clearSelect(series);
  });
  form.addEventListener("submit", () => {
    const button = form.querySelector('button[type="submit"]');
    if (button) {
      button.disabled = true;
      button.textContent = "Загрузка…";
    }
    form.setAttribute("aria-busy", "true");
  });
});

window.addEventListener("pageshow", event => {
  if (event.persisted) window.location.reload();
});
