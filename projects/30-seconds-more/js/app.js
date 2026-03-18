(() => {
  let topics = [];
  let topicWordsCache = {};
  let currentWords = [];
  let usedWords = new Set();
  let timer = null;
  let timeLeft = 30;
  let paused = false;

  const els = {
    topicSelector: document.getElementById('topic-selector'),
    words: document.getElementById('words'),
    timer: document.getElementById('timer'),
    btnStart: document.getElementById('btn-start'),
    btnPause: document.getElementById('btn-pause'),
    btnNewWords: document.getElementById('btn-new-words'),
    btnNextTurn: document.getElementById('btn-next-turn'),
  };

  async function loadTopics() {
    const res = await fetch('data/topics.json');
    topics = await res.json();
    renderTopicSelector();
  }

  function renderTopicSelector() {
    const wrapper = document.createElement('div');
    wrapper.className = 'topic-checkboxes';

    const kidsLabel = document.createElement('label');
    kidsLabel.className = 'topic-chip kids selected';
    const kidsCb = document.createElement('input');
    kidsCb.type = 'checkbox';
    kidsCb.value = 'kids';
    kidsCb.checked = true;
    kidsLabel.appendChild(kidsCb);
    kidsLabel.appendChild(document.createTextNode(' Kids'));
    wrapper.appendChild(kidsLabel);

    const kidsTopics = topics.filter(t => t.kids);
    const otherTopics = topics.filter(t => !t.kids);

    kidsTopics.forEach(t => {
      const label = document.createElement('label');
      label.className = 'topic-chip kids selected';
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.value = t.id;
      cb.checked = true;
      label.appendChild(cb);
      label.appendChild(document.createTextNode(' ' + t.name));
      wrapper.appendChild(label);
    });

    const spacer = document.createElement('div');
    spacer.className = 'topic-spacer';
    wrapper.appendChild(spacer);

    const allLabel = document.createElement('label');
    allLabel.className = 'topic-chip';
    const allCb = document.createElement('input');
    allCb.type = 'checkbox';
    allCb.value = 'all';
    allCb.checked = false;
    allLabel.appendChild(allCb);
    allLabel.appendChild(document.createTextNode(' Alle Topics'));
    wrapper.appendChild(allLabel);

    otherTopics.forEach(t => {
      const label = document.createElement('label');
      label.className = 'topic-chip';
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.value = t.id;
      cb.checked = false;
      label.appendChild(cb);
      label.appendChild(document.createTextNode(' ' + t.name));
      wrapper.appendChild(label);
    });

    function updatePresetStates() {
      const topicBoxes = wrapper.querySelectorAll('input:not([value="all"]):not([value="kids"])');
      const allBox = wrapper.querySelector('input[value="all"]');
      const kidsBox = wrapper.querySelector('input[value="kids"]');
      const allChecked = [...topicBoxes].every(c => c.checked);
      allBox.checked = allChecked;
      allBox.parentElement.classList.toggle('selected', allChecked);
      const kidsIds = topics.filter(t => t.kids).map(t => t.id);
      const kidsAllChecked = [...topicBoxes].filter(c => kidsIds.includes(c.value)).every(c => c.checked);
      const nonKidsAllUnchecked = [...topicBoxes].filter(c => !kidsIds.includes(c.value)).every(c => !c.checked);
      kidsBox.checked = kidsAllChecked && nonKidsAllUnchecked;
      kidsBox.parentElement.classList.toggle('selected', kidsBox.checked);
    }

    wrapper.addEventListener('change', (e) => {
      const cb = e.target;
      if (cb.value === 'all') {
        const checked = cb.checked;
        wrapper.querySelectorAll('input[type="checkbox"]').forEach(c => {
          c.checked = checked;
          c.parentElement.classList.toggle('selected', checked);
        });
      } else if (cb.value === 'kids') {
        const kidsIds = topics.filter(t => t.kids).map(t => t.id);
        const checked = cb.checked;
        wrapper.querySelectorAll('input:not([value="all"]):not([value="kids"])').forEach(c => {
          if (checked) {
            c.checked = kidsIds.includes(c.value);
          } else {
            if (kidsIds.includes(c.value)) c.checked = false;
          }
          c.parentElement.classList.toggle('selected', c.checked);
        });
        cb.parentElement.classList.toggle('selected', checked);
        updatePresetStates();
      } else {
        cb.parentElement.classList.toggle('selected', cb.checked);
        updatePresetStates();
      }
      loadSelectedWords();
    });

    els.topicSelector.appendChild(wrapper);
  }

  async function getWordsForTopic(topicId) {
    if (topicWordsCache[topicId]) return topicWordsCache[topicId];
    const topic = topics.find(t => t.id === topicId);
    if (!topic) return [];
    const res = await fetch(`data/${topic.file}`);
    const data = await res.json();
    topicWordsCache[topicId] = data.words || [];
    return topicWordsCache[topicId];
  }

  function getSelectedTopicIds() {
    const checkboxes = els.topicSelector.querySelectorAll('input[type="checkbox"]:checked:not([value="all"])');
    return [...checkboxes].map(cb => cb.value);
  }

  async function loadSelectedWords() {
    const selectedIds = getSelectedTopicIds();
    const taggedWords = [];
    for (const id of selectedIds) {
      const words = await getWordsForTopic(id);
      words.forEach(w => taggedWords.push({ word: w, topic: id }));
    }
    currentWords = taggedWords;
    usedWords.clear();
  }

  function pickRandom(taggedWords, count) {
    const available = taggedWords.filter(w => !usedWords.has(w.word));
    if (available.length < count) {
      usedWords.clear();
      return pickRandom(taggedWords, count);
    }
    const shuffled = available.sort(() => Math.random() - 0.5);
    const picked = [];
    const usedTopics = new Set();
    for (const item of shuffled) {
      if (picked.length >= count) break;
      if (!usedTopics.has(item.topic)) {
        picked.push(item);
        usedTopics.add(item.topic);
      }
    }
    // If not enough unique topics, fill remaining from any topic
    if (picked.length < count) {
      for (const item of shuffled) {
        if (picked.length >= count) break;
        if (!picked.includes(item)) {
          picked.push(item);
        }
      }
    }
    picked.forEach(w => usedWords.add(w.word));
    return picked.map(w => w.word);
  }

  function renderWords(words) {
    els.words.innerHTML = '';
    words.forEach(w => {
      const div = document.createElement('div');
      div.className = 'word-card';
      div.textContent = w;
      els.words.appendChild(div);
    });
  }

  function startTimer() {
    clearInterval(timer);
    timeLeft = 30;
    paused = false;
    els.timer.textContent = timeLeft;
    timer = setInterval(() => {
      if (!paused) {
        timeLeft--;
        els.timer.textContent = timeLeft;
        if (timeLeft <= 0) {
          clearInterval(timer);
          els.timer.textContent = "Time's up!";
        }
      }
    }, 1000);
  }

  async function startRound() {
    await loadSelectedWords();
    if (currentWords.length < 5) {
      alert('Selecteer minstens één topic met genoeg woorden!');
      return;
    }
    const picked = pickRandom(currentWords, 5);
    renderWords(picked);
    startTimer();
    els.btnStart.disabled = true;
    els.btnPause.disabled = false;
    els.btnNewWords.disabled = false;
    els.btnNextTurn.disabled = false;
  }

  els.btnStart.addEventListener('click', startRound);

  els.btnPause.addEventListener('click', () => {
    paused = !paused;
    els.btnPause.textContent = paused ? 'Resume' : 'Pause';
  });

  els.btnNewWords.addEventListener('click', () => {
    const picked = pickRandom(currentWords, 5);
    renderWords(picked);
  });

  els.btnNextTurn.addEventListener('click', () => {
    usedWords.clear();
    const picked = pickRandom(currentWords, 5);
    renderWords(picked);
    startTimer();
    els.btnPause.textContent = 'Pause';
  });

  loadTopics();
})();
