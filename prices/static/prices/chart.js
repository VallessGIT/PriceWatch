const chart = document.querySelector('[data-chart-url]');
const compact = matchMedia('(max-width: 600px)');
const image = new Image();
image.className = 'price-chart';
image.alt = 'Динамика цены. Значения приведены в таблице замеров.';
const marker = chart.querySelector('.chart-marker');
const tooltip = chart.querySelector('.chart-tooltip');
let points = [];
let index = 0;
let request;

function hidePoint() {
  marker.hidden = tooltip.hidden = true;
}

function showPoint(i) {
  if (!points.length) return;
  index = i;
  const {x, y, price, time} = points[i];
  chart.style.setProperty('--x', x * 100 + '%');
  chart.style.setProperty('--y', y * 100 + '%');
  tooltip.querySelector('strong').textContent = price + ' ₽';
  tooltip.querySelector('span').textContent = time + ' МСК';
  tooltip.classList.toggle('below', y < 0.5);
  marker.hidden = tooltip.hidden = false;
  chart.setAttribute('aria-valuenow', i + 1);
  chart.setAttribute('aria-valuetext', price + ' ₽, ' + time + ' МСК');
}

async function loadChart() {
  request?.abort();
  request = new AbortController();
  hidePoint();
  points = [];
  const url = chart.dataset.chartUrl + (compact.matches ? '&compact=1' : '');
  try {
    const response = await fetch(url + '&interactive=1', {signal: request.signal});
    if (!response.ok) throw new Error(response.status);
    const data = await response.json();
    image.src = 'data:image/png;base64,' + data.png;
    points = data.points;
  } catch (error) {
    if (error.name === 'AbortError') return;
    image.src = url;
  }
  chart.prepend(image);
  chart.tabIndex = points.length ? 0 : -1;
  if (points.length) {
    index = points.length - 1;
    chart.setAttribute('role', 'slider');
    chart.setAttribute('aria-valuemin', 1);
    chart.setAttribute('aria-valuemax', points.length);
    chart.setAttribute('aria-valuenow', points.length);
    chart.setAttribute('aria-valuetext', points[index].price + ' ₽, ' + points[index].time + ' МСК');
  } else {
    chart.removeAttribute('role');
  }
}

function nearest(event) {
  const box = chart.getBoundingClientRect();
  const x = event.clientX - box.left;
  const y = event.clientY - box.top;
  let best = -1;
  let distance = Infinity;
  points.forEach((point, i) => {
    const dx = point.x * box.width - x;
    const dy = point.y * box.height - y;
    const d = dx * dx + dy * dy;
    if (d <= distance) {
      best = i;
      distance = d;
    }
  });
  if (best >= 0 && distance < 32 ** 2) showPoint(best);
  else hidePoint();
}

chart.addEventListener('pointermove', nearest);
chart.addEventListener('pointerdown', nearest);
chart.addEventListener('pointerleave', event => {
  if (event.pointerType === 'mouse') hidePoint();
});
chart.addEventListener('focus', () => {
  if (chart.matches(':focus-visible')) showPoint(index);
});
chart.addEventListener('blur', hidePoint);
chart.addEventListener('keydown', event => {
  if (event.key === 'Escape') return hidePoint();
  const next = {
    ArrowRight: index + 1, ArrowUp: index + 1,
    ArrowLeft: index - 1, ArrowDown: index - 1,
    Home: 0, End: points.length - 1,
  }[event.key];
  if (next === undefined) return;
  event.preventDefault();
  showPoint(Math.max(0, Math.min(next, points.length - 1)));
});
compact.addEventListener('change', loadChart);
loadChart();
