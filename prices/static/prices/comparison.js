const picker = document.querySelector('#shop-picker');
if (picker) {
  const search = picker.querySelector('input[type="search"]');
  const boxes = picker.querySelectorAll('input[name="point"]');
  const submit = picker.querySelector('button[type="submit"]');
  const status = picker.querySelector('[role="status"]');
  picker.querySelector('.shop-tools').hidden = false;

  function updateSelection() {
    const count = picker.querySelectorAll('input[name="point"]:checked').length;
    submit.disabled = count < 2;
    status.textContent = count < 2 ? 'Выберите хотя бы два магазина' : `Выбрано · ${count}`;
  }

  function filterShops() {
    const words = search.value.toLowerCase().trim().split(/\s+/);
    for (const group of picker.querySelectorAll('fieldset')) {
      const city = group.querySelector('legend').textContent;
      for (const label of group.querySelectorAll('label')) {
        const text = `${city} ${label.textContent} ${label.dataset.address}`.toLowerCase();
        label.hidden = !words.every(word => text.includes(word));
      }
      group.hidden = !group.querySelector('label:not([hidden])');
    }
    picker.querySelector('#no-shops').hidden = !!picker.querySelector('fieldset:not([hidden])');
  }

  search.addEventListener('input', filterShops);
  picker.addEventListener('change', updateSelection);
  picker.querySelector('#clear-shops').addEventListener('click', () => {
    boxes.forEach(box => { box.checked = false; });
    search.value = '';
    filterShops();
    updateSelection();
    search.focus();
  });
  updateSelection();
}
