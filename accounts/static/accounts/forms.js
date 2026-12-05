const menuToggle = document.querySelector('.menu-toggle');
if (menuToggle) {
  menuToggle.hidden = false;
  menuToggle.addEventListener('click', () => {
    menuToggle.ariaExpanded = String(menuToggle.ariaExpanded !== 'true');
  });
  menuToggle.closest('header').addEventListener('keydown', event => {
    if (event.key === 'Escape' && menuToggle.ariaExpanded === 'true' && menuToggle.offsetWidth) {
      menuToggle.ariaExpanded = 'false';
      menuToggle.focus();
    }
  });
}

document.querySelectorAll(".password-toggle").forEach(button => {
  const input = document.getElementById(button.getAttribute("aria-controls"));
  button.hidden = false;
  button.setAttribute("aria-label", `Показать ${input.labels[0].textContent}`);
  button.addEventListener("click", () => {
    const visible = input.type === "password";
    input.type = visible ? "text" : "password";
    button.textContent = visible ? "Скрыть" : "Показать";
    button.setAttribute("aria-pressed", String(visible));
    button.setAttribute("aria-label", `${button.textContent} ${input.labels[0].textContent}`);
  });
});

const notices = document.querySelector('.messages');
function dismissible(notice) {
  const close = document.createElement('button');
  close.type = 'button';
  close.textContent = '×';
  close.setAttribute('aria-label', 'Закрыть уведомление');
  notice.append(close);
  let timer;
  const pause = () => clearTimeout(timer);
  const dismiss = () => { pause(); notice.remove(); };
  const resume = () => {
    pause();
    if (!notice.matches(':hover, :focus-within')) {
      timer = setTimeout(dismiss, notice.matches('.error, .warning') ? 12000 : 5000);
    }
  };
  close.addEventListener('click', dismiss);
  notice.addEventListener('mouseenter', pause);
  notice.addEventListener('mouseleave', resume);
  notice.addEventListener('focusin', pause);
  notice.addEventListener('focusout', () => requestAnimationFrame(resume));
  resume();
}

function showError(message) {
  if (!notices || !message) return;
  notices.querySelector('.validation')?.remove();
  const notice = document.createElement('div');
  notice.className = 'notice error validation';
  notice.setAttribute('role', 'alert');
  notice.textContent = message;
  notices.append(notice);
  dismissible(notice);
}

notices?.querySelectorAll('.notice').forEach(dismissible);
const errors = [...document.querySelectorAll('.errorlist li, .collection-error:not(:has(.errorlist)), [data-error]')];
if (errors.length) {
  if (!document.body.classList.contains('auth-page')) {
    const descriptions = errors.map(item => item.textContent.trim().replace(/\s+/g, ' '));
    showError([...new Set(descriptions)].join(' '));
  }
  document.querySelector('[aria-invalid="true"]')?.focus();
}

document.addEventListener('invalid', event => {
  event.preventDefault();
  const field = event.target;
  if (field === field.form?.querySelector(':invalid')) {
    field.focus();
    showError(field.validationMessage);
  }
}, true);
