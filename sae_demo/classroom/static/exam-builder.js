const questions = document.querySelector('#questions');
const template = document.querySelector('#question-template');
const addButton = document.querySelector('#add-question');
const limit = Number(questions.dataset.limit);

function updateQuestions() {
  const rows = [...questions.querySelectorAll('[data-question]')];
  rows.forEach((row, index) => {
    row.querySelector('[data-number]').textContent = String(index + 1);
    row.querySelector('[data-remove]').hidden = rows.length === 1;
  });
  addButton.disabled = rows.length >= limit;
}

addButton.addEventListener('click', () => {
  if (questions.children.length >= limit) return;
  questions.append(template.content.cloneNode(true));
  updateQuestions();
  questions.lastElementChild.querySelector('textarea').focus();
});

questions.addEventListener('click', (event) => {
  const remove = event.target.closest('[data-remove]');
  if (!remove || questions.children.length <= 1) return;
  remove.closest('[data-question]').remove();
  updateQuestions();
  addButton.focus();
});

updateQuestions();
