(() => {
  let topics = [];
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
    const select = document.createElement('select');
    select.id = 'topic-select';
    const allOption = document.createElement('option');
    allOption.value = 'all';
    allOption.textContent = 'All Topics';
    select.appendChild(allOption);
    topics.forEach(t => {
      const opt = document.createElement('option');
      opt.value = t.id;
      opt.textContent = t.name;
      select.appendChild(opt);
    });
    els.topicSelector.appendChild(select);
  }

  async function getWordsForTopic(topicId) {
    const topic = topics.find(t => t.id === topicId);
    if (!topic) return [];
    const res = await fetch(`data/${topic.file}`);
    const data = await res.json();
    return data.words || [];
  }

  async function getAllWords() {
    const allWords = [];
    for (const topic of topics) {
      const res = await fetch(`data/${topic.file}`);
      const data = await res.json();
      allWords.push(...(data.words || []));
    }
    return allWords;
  }

  function pickRandom(words, count) {
    const available = words.filter(w => !usedWords.has(w));
    if (available.length < count) {
      usedWords.clear();
      return pickRandom(words, count);
    }
    const shuffled = available.sort(() => Math.random() - 0.5);
    const picked = shuffled.slice(0, count);
    picked.forEach(w => usedWords.add(w));
    return picked;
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
    const select = document.getElementById('topic-select');
    const topicId = select.value;
    let words;
    if (topicId === 'all') {
      words = await getAllWords();
    } else {
      words = await getWordsForTopic(topicId);
    }
    currentWords = words;
    const picked = pickRandom(currentWords, 6);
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
    const picked = pickRandom(currentWords, 6);
    renderWords(picked);
  });

  els.btnNextTurn.addEventListener('click', () => {
    usedWords.clear();
    const picked = pickRandom(currentWords, 6);
    renderWords(picked);
    startTimer();
    els.btnPause.textContent = 'Pause';
  });

  loadTopics();
})();
