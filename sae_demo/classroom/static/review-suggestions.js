const form = document.querySelector('#model-suggestions-form');
if (form) {
  form.addEventListener('submit', () => {
    const button = form.querySelector('button');
    button.disabled = true;
    button.textContent = 'Generating suggested marks…';
    document.querySelector('#model-suggestions-status').textContent = button.textContent;
  }, { once: true });
  form.requestSubmit();
}
