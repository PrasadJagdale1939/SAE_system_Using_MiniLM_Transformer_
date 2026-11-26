const form = document.querySelector('#exam-form');
const answers = [...form.querySelectorAll('textarea[name="answers"]')];
const revision = form.elements.revision;
const timer = document.querySelector('#exam-timer');
const clock = timer.querySelector('strong');
const status = document.querySelector('#save-status');
const submitButton = document.querySelector('#submit-exam');
const endsAt = performance.now() + (Number(timer.dataset.deadline) - Number(timer.dataset.now)) * 1000;
let debounce;
let saving = Promise.resolve();
let changed = false;
let submitting = false;

function timeLeft() {
  return Math.max(0, Math.ceil((endsAt - performance.now()) / 1000));
}

function tick() {
  const seconds = timeLeft();
  clock.textContent = String(Math.floor(seconds / 60)) + ':' + String(seconds % 60).padStart(2, '0');
  timer.classList.toggle('urgent', seconds <= 60);
  if (seconds === 0 && !submitting) {
    submitting = true;
    submitButton.disabled = true;
    submitButton.textContent = 'Finishing exam…';
    window.clearTimeout(debounce);
    saving.finally(() => HTMLFormElement.prototype.submit.call(form));
  }
}

function saveAnswers() {
  if (submitting || !changed || !timeLeft()) return;
  changed = false;
  const current = answers.map((answer) => answer.value);
  status.textContent = 'Saving answers…';
  saving = saving.then(async () => {
    try {
      const response = await fetch(form.dataset.draft, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: JSON.stringify({ revision: Number(revision.value), answers: current }),
      });
      const body = await response.json();
      if (!response.ok) {
        changed = true;
        status.textContent = typeof body.detail === 'string' ? body.detail : 'Could not save answers.';
        return;
      }
      revision.value = body.revision;
      status.textContent = changed ? 'Saving answers…' : 'Answers saved';
    } catch {
      changed = true;
      status.textContent = 'Connection lost. Reconnect to save.';
    }
  });
}

form.addEventListener('input', () => {
  changed = true;
  status.textContent = 'Saving answers…';
  window.clearTimeout(debounce);
  debounce = window.setTimeout(saveAnswers, timeLeft() <= 6 ? 0 : 750);
});

window.addEventListener('online', saveAnswers);
form.addEventListener('submit', async (event) => {
  event.preventDefault();
  if (submitting) return;
  submitting = true;
  submitButton.disabled = true;
  submitButton.textContent = 'Submitting…';
  window.clearTimeout(debounce);
  await saving;
  HTMLFormElement.prototype.submit.call(form);
});

function blockClipboard(event) {
  event.preventDefault();
  status.textContent = 'Copy, cut, and paste are disabled on this page.';
}

for (const event of ['copy', 'cut', 'paste', 'drop', 'dragstart']) {
  document.addEventListener(event, blockClipboard, true);
}
document.addEventListener('beforeinput', (event) => {
  if (['insertFromPaste', 'insertFromPasteAsQuotation', 'insertFromDrop', 'deleteByCut'].includes(event.inputType)) {
    blockClipboard(event);
  }
}, true);
document.addEventListener('keydown', (event) => {
  const key = event.key.toLowerCase();
  if (((event.ctrlKey || event.metaKey) && ['c', 'x', 'v'].includes(key))
    || (key === 'insert' && (event.shiftKey || event.ctrlKey))) {
    blockClipboard(event);
  }
}, true);

tick();
window.setInterval(tick, 400);
