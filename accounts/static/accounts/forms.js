document.querySelectorAll('.password-toggle').forEach((button) => {
    const input = document.getElementById(button.getAttribute('aria-controls'));
    button.hidden = false;
    button.setAttribute('aria-label', `Показать ${input.labels[0].textContent}`);
    button.addEventListener('click', () => {
        const visible = input.type === 'password';
        input.type = visible ? 'text' : 'password';
        button.textContent = visible ? 'Скрыть' : 'Показать';
        button.setAttribute('aria-pressed', String(visible));
        button.setAttribute('aria-label', `${button.textContent} ${input.labels[0].textContent}`);
    });
});

document.querySelector('input[aria-invalid="true"]')?.focus();
