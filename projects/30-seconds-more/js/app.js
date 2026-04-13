(() => {
  let topics = [];
  let topicWordsCache = {};
  let currentWords = [];
  let usedWords = new Set();
  let timer = null;
  let timeLeft = 30;
  let paused = false;
  let currentLang = 'nl';
  let showHints = false;

  const ui = {
    nl: { kids: 'Kids', allTopics: 'Alle Topics', start: 'Start', pause: 'Pause', resume: 'Hervatten', newWords: 'Nieuwe Woorden', nextTurn: 'Volgende Beurt', noTopics: 'Selecteer minstens één topic met genoeg woorden!', timesUp: 'Tijd is om!' },
    en: { kids: 'Kids', allTopics: 'All Topics', start: 'Start', pause: 'Pause', resume: 'Resume', newWords: 'New Words', nextTurn: 'Next Turn', noTopics: 'Select at least one topic with enough words!', timesUp: "Time's up!" },
  };

  const helpText = {
    nl: {
      title: 'Hoe werkt het?',
      intro: 'Kies de categorieën waarmee je wilt spelen. Druk op <strong>Start</strong> en beschrijf de 5 woorden die verschijnen binnen 30 seconden — zonder het woord zelf te noemen!',
      toggleTitle: 'Categorieën aan/uit',
      toggleText: 'Tik op een categorie om deze aan of uit te zetten. Actieve categorieën zijn gekleurd, inactieve zijn grijs.',
      kidsTitle: 'Kids-modus',
      kidsText: 'De <span class="help-chip kids">Kids</span> knop selecteert alleen de kindvriendelijke categorieën (gemarkeerd met een oranje rand). Ideaal voor de jongere spelers!',
      allTitle: 'Alle Topics',
      allText: 'De <span class="help-chip regular">Alle Topics</span> knop zet alle beschikbare categorieën in één keer aan.',
      hintsTitle: 'Hints',
      hintsText: 'De <span class="help-icon hints">💡</span> knop toont bij elk woord de categorie waar het bij hoort. Handig als je een zetje nodig hebt!',
      categoriesTitle: 'Categorieën',
    },
    en: {
      title: 'How does it work?',
      intro: 'Choose the categories you want to play with. Press <strong>Start</strong> and describe the 5 words that appear within 30 seconds — without saying the word itself!',
      toggleTitle: 'Toggle categories',
      toggleText: 'Tap a category to turn it on or off. Active categories are coloured, inactive ones are greyed out.',
      kidsTitle: 'Kids mode',
      kidsText: 'The <span class="help-chip kids">Kids</span> button selects only kid-friendly categories (marked with an orange border). Perfect for younger players!',
      allTitle: 'All Topics',
      allText: 'The <span class="help-chip regular">All Topics</span> button turns on every available category at once.',
      hintsTitle: 'Hints',
      hintsText: 'The <span class="help-icon hints">💡</span> button shows the category label next to each word. Useful when you need a little help!',
      categoriesTitle: 'Categories',
    },
  };

  const els = {
    topicSelector: document.getElementById('topic-selector'),
    words: document.getElementById('words'),
    timer: document.getElementById('timer'),
    btnStart: document.getElementById('btn-start'),
    btnPause: document.getElementById('btn-pause'),
    btnNewWords: document.getElementById('btn-new-words'),
    btnNextTurn: document.getElementById('btn-next-turn'),
    langToggle: document.getElementById('lang-toggle'),
    btnHints: document.getElementById('btn-hints'),
    btnHelp: document.getElementById('btn-help'),
    helpOverlay: document.getElementById('help-overlay'),
    helpClose: document.getElementById('help-close'),
    helpContent: document.getElementById('help-content'),
  };

  // ── Help modal ──
  function renderHelp() {
    const h = helpText[currentLang];
    const visible = getVisibleTopics();
    const kidsList = visible.filter(t => t.kids).map(t => `<span class="help-chip kids">${t.name[currentLang]}</span>`).join(' ');
    const otherList = visible.filter(t => !t.kids).map(t => `<span class="help-chip regular">${t.name[currentLang]}</span>`).join(' ');
    els.helpContent.innerHTML = `
      <h2>${h.title}</h2>
      <p>${h.intro}</p>
      <h3>${h.toggleTitle}</h3>
      <p>${h.toggleText}</p>
      <h3>${h.kidsTitle}</h3>
      <p>${h.kidsText}</p>
      <h3>${h.allTitle}</h3>
      <p>${h.allText}</p>
      <h3>${h.hintsTitle}</h3>
      <p>${h.hintsText}</p>
      <h3>${h.categoriesTitle}</h3>
      <p>${kidsList}</p>
      <p>${otherList}</p>
    `;
  }

  els.btnHelp.addEventListener('click', () => {
    renderHelp();
    els.helpOverlay.classList.remove('hidden');
    els.btnHelp.classList.add('active');
  });

  els.helpClose.addEventListener('click', () => {
    els.helpOverlay.classList.add('hidden');
    els.btnHelp.classList.remove('active');
  });

  els.helpOverlay.addEventListener('click', (e) => {
    if (e.target === els.helpOverlay) {
      els.helpOverlay.classList.add('hidden');
      els.btnHelp.classList.remove('active');
    }
  });

  function t(key) { return ui[currentLang][key]; }

  // ── Hints toggle ──
  els.btnHints.addEventListener('click', () => {
    showHints = !showHints;
    els.btnHints.classList.toggle('active', showHints);
    document.querySelectorAll('.word-category').forEach(el => {
      el.classList.toggle('hidden', !showHints);
    });
  });

  // ── Language toggle ──
  els.langToggle.addEventListener('click', (e) => {
    const btn = e.target.closest('.lang-btn');
    if (!btn || btn.dataset.lang === currentLang) return;
    currentLang = btn.dataset.lang;
    els.langToggle.querySelectorAll('.lang-btn').forEach(b => b.classList.toggle('selected', b === btn));
    topicWordsCache = {};
    usedWords.clear();
    els.topicSelector.innerHTML = '';
    renderTopicSelector();
    updateButtonLabels();
    els.words.innerHTML = '';
    els.timer.textContent = '30';
    clearInterval(timer);
    els.btnStart.disabled = false;
    els.btnPause.disabled = true;
    els.btnNewWords.disabled = true;
    els.btnNextTurn.disabled = true;
  });

  function updateButtonLabels() {
    els.btnStart.textContent = t('start');
    els.btnPause.textContent = paused ? t('resume') : t('pause');
    els.btnNewWords.textContent = t('newWords');
    els.btnNextTurn.textContent = t('nextTurn');
  }

  async function loadTopics() {
    const res = await fetch('data/topics.json');
    topics = await res.json();
    renderTopicSelector();
    updateButtonLabels();
    loadSelectedWords();
  }

  function getVisibleTopics() {
    return topics.filter(t => {
      const name = t.name;
      return name[currentLang] !== undefined;
    });
  }

  function renderTopicSelector() {
    const visible = getVisibleTopics();
    const wrapper = document.createElement('div');
    wrapper.className = 'topic-checkboxes';

    const kidsLabel = document.createElement('label');
    kidsLabel.className = 'topic-chip preset kids selected';
    const kidsCb = document.createElement('input');
    kidsCb.type = 'checkbox';
    kidsCb.value = 'kids';
    kidsCb.checked = true;
    kidsLabel.appendChild(kidsCb);
    kidsLabel.appendChild(document.createTextNode(' ★ ' + t('kids')));
    wrapper.appendChild(kidsLabel);

    const kidsTopics = visible.filter(t => t.kids);
    const otherTopics = visible.filter(t => !t.kids);

    kidsTopics.forEach(tp => {
      const label = document.createElement('label');
      label.className = 'topic-chip kids selected';
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.value = tp.id;
      cb.checked = true;
      label.appendChild(cb);
      label.appendChild(document.createTextNode(' ' + tp.name[currentLang]));
      wrapper.appendChild(label);
    });

    const spacer = document.createElement('div');
    spacer.className = 'topic-spacer';
    wrapper.appendChild(spacer);

    const allLabel = document.createElement('label');
    allLabel.className = 'topic-chip preset all selected';
    const allCb = document.createElement('input');
    allCb.type = 'checkbox';
    allCb.value = 'all';
    allCb.checked = true;
    allLabel.appendChild(allCb);
    allLabel.appendChild(document.createTextNode(' ★ ' + t('allTopics')));
    wrapper.appendChild(allLabel);

    otherTopics.forEach(tp => {
      const label = document.createElement('label');
      label.className = 'topic-chip selected';
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.value = tp.id;
      cb.checked = true;
      label.appendChild(cb);
      label.appendChild(document.createTextNode(' ' + tp.name[currentLang]));
      wrapper.appendChild(label);
    });

    function updatePresetStates() {
      const topicBoxes = wrapper.querySelectorAll('input:not([value="all"]):not([value="kids"])');
      const allBox = wrapper.querySelector('input[value="all"]');
      const kidsBox = wrapper.querySelector('input[value="kids"]');
      const allChecked = [...topicBoxes].every(c => c.checked);
      allBox.checked = allChecked;
      allBox.parentElement.classList.toggle('selected', allChecked);
      const kidsIds = visible.filter(t => t.kids).map(t => t.id);
      const kidsAllChecked = [...topicBoxes].filter(c => kidsIds.includes(c.value)).every(c => c.checked);
      kidsBox.checked = kidsAllChecked;
      kidsBox.parentElement.classList.toggle('selected', kidsAllChecked);
    }

    wrapper.addEventListener('change', (e) => {
      const cb = e.target;
      if (cb.value === 'all') {
        const checked = cb.checked;
        wrapper.querySelectorAll('input:not([value="all"]):not([value="kids"])').forEach(c => {
          c.checked = checked;
          c.parentElement.classList.toggle('selected', checked);
        });
        cb.parentElement.classList.toggle('selected', checked);
        updatePresetStates();
      } else if (cb.value === 'kids') {
        const kidsIds = visible.filter(t => t.kids).map(t => t.id);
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
    const cacheKey = topicId + '_' + currentLang;
    if (topicWordsCache[cacheKey]) return topicWordsCache[cacheKey];
    const topic = topics.find(t => t.id === topicId);
    if (!topic) return [];
    const res = await fetch(`data/${topic.file}`);
    const data = await res.json();
    const words = data.words[currentLang] || data.words['default'] || [];
    topicWordsCache[cacheKey] = words;
    return words;
  }

  function getSelectedTopicIds() {
    const checkboxes = els.topicSelector.querySelectorAll('input[type="checkbox"]:checked:not([value="all"]):not([value="kids"])');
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
    
    // Fisher-Yates shuffle for true randomization
    const shuffled = [...available];
    for (let i = shuffled.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [shuffled[i], shuffled[j]] = [shuffled[j], shuffled[i]];
    }
    
    // Group words by topic and calculate weights based on topic size
    const byTopic = {};
    shuffled.forEach(item => {
      if (!byTopic[item.topic]) byTopic[item.topic] = [];
      byTopic[item.topic].push(item);
    });
    
    const topicIds = Object.keys(byTopic);
    const totalWords = available.length;
    
    // Pick words with weighted random selection
    const picked = [];
    const usedTopicIndices = new Set();
    
    // First pass: try to get variety by picking from different topics
    const topicOrder = [...topicIds].sort(() => Math.random() - 0.5);
    for (const topicId of topicOrder) {
      if (picked.length >= count) break;
      const topicWords = byTopic[topicId];
      if (topicWords.length > 0) {
        const randomIndex = Math.floor(Math.random() * topicWords.length);
        picked.push(topicWords[randomIndex]);
        topicWords.splice(randomIndex, 1);
      }
    }
    
    // Second pass: fill remaining slots with weighted random selection
    while (picked.length < count && shuffled.length > 0) {
      const randomIndex = Math.floor(Math.random() * shuffled.length);
      const candidate = shuffled[randomIndex];
      if (!picked.find(p => p.word === candidate.word)) {
        picked.push(candidate);
      }
      shuffled.splice(randomIndex, 1);
    }
    
    picked.forEach(w => usedWords.add(w.word));
    return picked;
  }

  function getTopicName(topicId) {
    const topic = topics.find(t => t.id === topicId);
    if (!topic) return topicId;
    return topic.name[currentLang] || topic.name['nl'] || topicId;
  }

  function renderWords(items) {
    els.words.innerHTML = '';
    items.forEach(item => {
      const div = document.createElement('div');
      div.className = 'word-card';
      const wordSpan = document.createElement('span');
      wordSpan.className = 'word-text';
      wordSpan.textContent = item.word;
      const catSpan = document.createElement('span');
      const isKids = topics.find(t => t.id === item.topic)?.kids;
      catSpan.className = 'word-category' + (isKids ? ' kids' : '') + (showHints ? '' : ' hidden');
      catSpan.textContent = getTopicName(item.topic);
      div.appendChild(wordSpan);
      div.appendChild(catSpan);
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
          els.timer.textContent = t('timesUp');
        }
      }
    }, 1000);
  }

  async function startRound() {
    await loadSelectedWords();
    if (currentWords.length < 5) {
      alert(t('noTopics'));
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
    els.btnPause.textContent = paused ? t('resume') : t('pause');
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
    els.btnPause.textContent = t('pause');
  });

  loadTopics();
})();
