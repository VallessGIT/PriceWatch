const menu = document.querySelector('.management-sidebar details');
if (menu) {
  const narrow = matchMedia('(max-width: 800px)');
  const syncMenu = () => { menu.open = !narrow.matches; };
  narrow.addEventListener('change', syncMenu);
  syncMenu();
}

function filterStores(city, store, options) {
  const selected = store.value;
  store.replaceChildren(...options.filter(o => !o.value || !city.value || o.dataset.city === city.value));
  store.value = selected;
  if (store.selectedIndex < 0) store.selectedIndex = 0;
}

const store = document.querySelector('select[name="store"]');
if (store) {
  const options = Array.from(store.options);
  const city = document.createElement('select');
  city.id = 'store-city';
  city.add(new Option('Все города', ''));
  for (const name of new Set(options.map(o => o.dataset.city).filter(Boolean))) {
    city.add(new Option(name, name));
  }
  const label = document.createElement('label');
  label.htmlFor = city.id;
  label.textContent = 'Город';
  const addressLabel = document.querySelector('label[for="id_store"]');
  const fields = document.createElement('div');
  fields.className = 'store-fields';
  addressLabel.before(fields);
  const cityField = document.createElement('div');
  const addressField = document.createElement('div');
  cityField.append(label, city);
  addressField.append(addressLabel, store);
  fields.append(cityField, addressField);
  city.value = store.selectedOptions[0]?.dataset.city || '';
  city.addEventListener('change', () => {
    filterStores(city, store, options);
    store.dispatchEvent(new Event('change'));
  });
  if (city.value) city.dispatchEvent(new Event('change'));
  const button = document.querySelector('button[form="run-now"]');
  if (button && !button.disabled) {
    const initial = store.value;
    store.addEventListener('change', () => {
      button.disabled = store.value !== initial;
      button.textContent = button.disabled ? 'Сначала сохраните адрес' : 'Запустить сейчас';
    });
  }
}

document.querySelector('.directory-sync')?.addEventListener('submit', event => {
  const button = event.currentTarget.querySelector('button');
  button.disabled = true;
  button.textContent = 'Обновляем список…';
});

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

document.querySelectorAll("[data-schedule-form]").forEach(form => {
  const update = () => {
    const daily = form.querySelector('[name="kind"]:checked')?.value === "daily";
    for (const fields of form.querySelectorAll("[data-interval-fields], [data-daily-fields]")) {
      fields.hidden = fields.hasAttribute("data-daily-fields") !== daily;
      fields.querySelectorAll("input, select").forEach(field => { field.disabled = fields.hidden; });
    }
  };
  form.querySelectorAll('[name="kind"]').forEach(input => input.addEventListener("change", update));
  update();
});
