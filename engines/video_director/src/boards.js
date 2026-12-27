const ui = board.ui;
const byId = id => document.getElementById(id);
const all = s => Array.from(document.querySelectorAll(s));
const buttons = all('.copy-btn');
const main = byId('board');

// Do not claim success until the actual write resolves. The selected text is the
// last resort on browsers which also disable the offline copy command.
async function copyText(text, node) {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {}
  try {
    if (node.select) {
      node.focus();
      node.select();
      node.setSelectionRange(0, text.length);
    } else {
      const range = document.createRange();
      range.selectNodeContents(node);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
    }
    if (document.execCommand && document.execCommand('copy')) {
      if (!node.select) window.getSelection().removeAllRanges();
      return true;
    }
  } catch {}
  return false;
}

for (const btn of buttons) {
  const box = byId('prompt-' + btn.getAttribute('data-idx'));
  let timer;
  btn.addEventListener('click', async () => {
    clearTimeout(timer);
    btn.disabled = true;
    const ok = await copyText(box.textContent, box);
    btn.disabled = false;
    btn.textContent = ok ? ui.doneLabel : ui.manualLabel;
    if (main) {
      if (!ok) box.scrollIntoView({block:'nearest'});
      else btn.focus({preventScroll:true});
      say(ok ? ui.copied : ui.manualLabel);
    }
    timer = setTimeout(() => { btn.textContent = ui.copyLabel; }, 3600);
  });
}
if (!main) return;

const rows = board.rows;
const realStory = board.kind === 'story';
const storageKey = 'review:' + location.pathname + ':' + board.version;
const state = {current: 0, marks: {}, notes: {}};
const format = (label, n) => label.replace('{n}', n).replace('{count}', rows.length);
const bar = byId('tools'), summary = byId('summary'), output = byId('output');
const status = byId('message'), manual = byId('manual');
let storageOK = false, notSaved = false, notice;
function say(text) {
  clearTimeout(notice);
  status.textContent = text;
  notice = setTimeout(() => { status.textContent = ''; }, 3600);
}
function remember() {
  try {
    sessionStorage.setItem(storageKey, JSON.stringify(state));
    storageOK = true;
  } catch { storageOK = false; }
  byId('storage').textContent = storageOK ? ui.saved : ui.noStorage;
}
try {
  const stored = JSON.parse(sessionStorage.getItem(storageKey));
  if (stored) {
    if (Number.isInteger(stored.current) && rows[stored.current]) state.current = stored.current;
    rows.forEach((row, i) => {
      const mark = stored.marks?.[i];
      if ((realStory && ['keep','revise'].includes(mark)) || (!realStory && mark === 'ready' && !row.done)) {
        state.marks[i] = mark;
      }
      const note = stored.notes?.[i];
      if (realStory && typeof note === 'string') state.notes[i] = note;
    });
  }
} catch {}
function pending(row, i) { return !row.done && !state.marks[i]; }
function collect() {
  const lines = [];
  rows.forEach((row, i) => {
    if (realStory) {
      const note = (state.notes[i] || '').trim(), choice = state.marks[i];
      if (note || choice) lines.push([row.name + ' · ' + row.time + ' · ' + (ui[choice] || ui.keepNote),
                                     note].filter(Boolean).join('\n'));
    } else if (pending(row, i)) {
      lines.push([row.name + (row.urgent ? ' · ' + ui.priority : ''), row.purpose, row.prompt,
                  row.extra, row.target].filter(Boolean).join('\n'));
    }
  });
  if (!lines.length) return '';
  return [[board.title, realStory ? ui.feedback : ui.captureRequest].filter(Boolean).join(' · '),
          ...lines, realStory ? ui.proof : ui.disclaimer].join('\n\n');
}
function refresh(edited = false) {
  if (edited) {
    notSaved = true;
    manual.textContent = '';
  }
  const count = rows.filter(pending).length;
  byId('progress').value = rows.length - count;
  byId('count').textContent = realStory ? format(ui.reviewed, rows.length - count) : format(ui.captureCount, count);
  const text = collect();
  output.value = text || (realStory ? ui.noNotes : ui.noRest);
  for (const key of ['copy','save','again']) byId(key).disabled = !text;
  remember();
}
function reveal() {
  summary.hidden = false;
  byId('show').setAttribute('aria-expanded','true');
  bar.hidden = true;
  summary.scrollIntoView({block:'nearest'});
  byId('close').focus({preventScroll:true});
}
function hide() {
  manual.textContent = '';
  summary.hidden = true;
  bar.hidden = false;
  byId('show').setAttribute('aria-expanded','false');
  byId('show').focus({preventScroll:true});
}
byId('show').onclick = reveal;
byId('close').onclick = hide;
async function exportNotes(event) {
  const text = collect();
  if (!text) return;
  const button = event.currentTarget;
  button.disabled = true;
  // A temporary node keeps the summary collapsed on success.
  const temp = document.createElement('textarea');
  temp.value = text;
  temp.readOnly = true;
  temp.className = 'copy-buffer';
  document.body.append(temp);
  try {
    const ok = await copyText(text, temp);
    if (collect() !== text) { say(ui.changed); return; }
    if (ok) {
      notSaved = false;
      manual.textContent = '';
      say(ui.copied);
    } else {
      clearTimeout(notice);
      status.textContent = '';
      manual.textContent = ui.manual;
      reveal();
      output.focus({preventScroll:true});
      output.setSelectionRange(0, text.length, 'backward');
      output.scrollTop = 0;
      summary.scrollIntoView({block:'start'});
    }
  } finally {
    temp.remove();
    button.disabled = !collect();
    if (!button.disabled && document.activeElement !== output) button.focus({preventScroll:true});
  }
}
byId('copy').onclick = byId('again').onclick = exportNotes;
byId('save').onclick = () => {
  const link = document.createElement('a');
  const file = new Blob([output.value], {type:'text/plain;charset=utf-8'});
  const url = URL.createObjectURL(file);
  link.href = url;
  link.download = (realStory ? ui.feedback : ui.outro) + '.txt';
  try {
    document.body.append(link);
    link.click();
    say(ui.download);
  } finally { link.remove(); setTimeout(() => URL.revokeObjectURL(url), 30000); }
};
window.addEventListener('beforeunload', e => {
  if (!storageOK && notSaved) {
    e.preventDefault();
    e.returnValue = '';
  }
});
if (!rows.length) {
  bar.hidden = true;
  byId('progress').hidden = true;
  return;
}

if (realStory) {
  const indexed = all('.item'), parts = all('.part');
  const current = byId('current'), note = byId('note'), filter = byId('filter');
  const pair = (label, info) => {
    if (!info) return;
    const key = document.createElement('dt'), value = document.createElement('dd');
    key.textContent = label;
    value.textContent = info;
    byId('details').append(key, value);
  };
  function renderIndex() {
    let visible = 0;
    rows.forEach((row, i) => {
      const mark = state.marks[i] || 'pending';
      const match = filter.value === 'all' || filter.value === mark ||
                    (['fx','host'].includes(filter.value) && row[filter.value]);
      indexed[i].hidden = !match;
      if (match) visible++;
      const status = ui[mark] + (state.notes[i]?.trim() ? ' · ' + ui.hasNote : '');
      indexed[i].querySelector('.flag').textContent = status;
      for (const el of [indexed[i], parts[i]]) {
        el.setAttribute('aria-current', String(state.current === i));
        el.dataset.mark = mark;
      }
      parts[i].setAttribute('aria-label', [row.name, row.time, status].join(' · '));
    });
    byId('no-results').hidden = !!visible;
    for (const key of ['keep','revise']) byId(key).setAttribute('aria-pressed', String(state.marks[state.current] === key));
    byId('clear').disabled = !state.marks[state.current];
  }
  function choose(i, jump = false) {
    if (!rows[i]) return;
    state.current = i;
    const r = rows[i];
    byId('shot').textContent = r.name;
    byId('clock').textContent = r.time + ' · ' + r.seconds;
    byId('jump').value = String(i);
    byId('prev').disabled = i === 0;
    byId('next').disabled = i === rows.length - 1;
    byId('visual').textContent = r.visual;
    byId('step').textContent = r.label;
    byId('stage').dataset.kind = r.stage;
    byId('aim').textContent = r.gain || r.label;
    byId('voice').textContent = r.text || ui.defaultLine;
    note.value = state.notes[i] || '';
    byId('details').replaceChildren();
    pair(ui.picture, [r.visual, r.effect, r.cut, r.focus].filter(Boolean).join(' · '));
    pair(ui.sound, r.sound);
    pair(ui.frame, r.format);
    pair(ui.subtitle, [r.captions, r.sample].filter(Boolean).join(' · '));
    pair(ui.guest, r.role);
    renderIndex();
    refresh();
    if (jump) {
      parts[i].parentElement.scrollLeft = parts[i].offsetLeft - parts[i].parentElement.clientWidth / 2;
      if (!indexed[i].hidden) {
        const group = indexed[i].parentElement;
        group.scrollTop = indexed[i].offsetTop - group.clientHeight / 2;
      }
      const pos = current.getBoundingClientRect();
      if (pos.top < 0 || pos.top > innerHeight * .48) current.scrollIntoView({block:'start'});
    }
  }
  all('[data-jump]').forEach(button => button.onclick = () => choose(Number(button.dataset.jump), true));
  byId('jump').onchange = e => choose(Number(e.target.value), true);
  filter.onchange = renderIndex;
  byId('prev').onclick = () => choose(state.current - 1, true);
  byId('next').onclick = () => choose(state.current + 1, true);
  for (const key of ['keep','revise','clear']) byId(key).onclick = () => {
    if (key === 'clear') delete state.marks[state.current];
    else state.marks[state.current] = key;
    renderIndex();
    refresh(true);
  };
  note.oninput = () => {
    state.notes[state.current] = note.value;
    renderIndex();
    refresh(true);
  };
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !summary.hidden) { hide(); return; }
    if (e.isComposing || e.metaKey || e.altKey || e.ctrlKey || e.shiftKey ||
        e.target.closest('textarea,input,select,[contenteditable],summary') || !summary.hidden) return;
    if (!['ArrowLeft','ArrowRight'].includes(e.key)) return;
    e.preventDefault();
    choose(state.current + (e.key === 'ArrowLeft' ? -1 : 1), true);
  });
  choose(state.current);
} else {
  let filter = 'all';
  const items = all('.tasks article');
  function draw(edited = false) {
    let visible = 0;
    items.forEach((card, i) => {
      const ready = !pending(rows[i], i);
      const check = card.querySelector('input');
      if (check) check.checked = ready;
      card.classList.toggle('ready', ready);
      card.hidden = !({all:true, todo:!ready, priority:!ready && rows[i].urgent, ready})[filter];
      if (!card.hidden) visible++;
    });
    byId('no-results').hidden = !!visible;
    all('[data-filter]').forEach(btn => btn.setAttribute('aria-pressed', String(btn.dataset.filter === filter)));
    refresh(edited);
  }
  all('[data-filter]').forEach(btn => btn.onclick = () => { filter = btn.dataset.filter; draw(); });
  all('[data-mark]').forEach(input => input.onchange = () => {
    if (input.checked) state.marks[input.dataset.mark] = 'ready';
    else delete state.marks[input.dataset.mark];
    draw(true);
    if (input.closest('article').hidden) {
      (byId('no-results').hidden ? document.querySelector('[data-filter][aria-pressed=true]') :
        byId('reset')).focus({preventScroll:true});
    }
  });
  byId('reset').onclick = () => { filter = 'all'; draw(); };
  draw();
}
