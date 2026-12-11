const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

let books = [];
let notes = {};
let activeFilter = "all";
let activeView = "all";
let activeGenre = "";
let selectedBook = null;
let saveTimer = null;
let toastTimer = null;
let searchRenderTimer = null;
const sharedCollator = new Intl.Collator("ja", { numeric: true, sensitivity: "base" });
let githubConfigured = false;
let githubSettings = { repo: "", branch: "main" };
let githubPushNonce = "";
let enrichmentRunning = false;
let enrichmentStopRequested = false;
let enrichmentStatus = null;
let catalogVersion = "";
let trashItems = [];
let pendingHistoryDelete = null;
let pendingBookDeleteId = null;
let editingBookId = null;
let bookDraft = null;
let dailySalt = 0;
let statsVisible = true;
try {
  statsVisible = localStorage.getItem("book-shelf:stats-visible") !== "false";
} catch (_) {}
function updateStatsVisibility() {
  const bar = $("#stats-bar");
  if (bar) bar.hidden = !statsVisible;
}
function toggleStatsVisibility() {
  statsVisible = !statsVisible;
  try { localStorage.setItem("book-shelf:stats-visible", statsVisible ? "true" : "false"); } catch (_) {}
  updateStatsVisibility();
  const button = $("#stats-toggle");
  if (button) button.textContent = statsVisible ? "統計を非表示" : "統計を表示";
  if (window.I18n && typeof window.I18n.applyI18n === "function") window.I18n.applyI18n();
}
updateStatsVisibility();
$("#stats-toggle").addEventListener("click", toggleStatsVisibility);

const colors = ["#667e6a", "#bd8b6b", "#768a9b", "#aa8b55", "#847893", "#6c8c88", "#a56d5d", "#728b75", "#b28b69"];
const BOOK_EDIT_FIELDS = [
  { key: "title", label: "タイトル", maxlength: 500, wide: true },
  { key: "author", label: "著者", maxlength: 500 },
  { key: "genre", label: "ジャンル", maxlength: 300 },
  { key: "publisher", label: "出版社", maxlength: 300 },
  { key: "published", label: "出版日", maxlength: 50, placeholder: "2024-04-01 / 2024" },
  { key: "isbn", label: "ISBN", maxlength: 30 },
  { key: "pages", label: "ページ数", maxlength: 50 },
  { key: "language", label: "言語", maxlength: 50 },
  { key: "bought", label: "購入日", maxlength: 50, placeholder: "2024-04-01 / 2024/04/01" },
  { key: "store", label: "購入先", maxlength: 200 },
  { key: "condition", label: "本の状態", maxlength: 200 },
  { key: "amazonUrl", label: "Amazon URL", maxlength: 1000, wide: true },
];
const text = (value) => value == null ? "" : String(value);
const escapeHtml = (value) => text(value).replace(/[&<>"']/g, char => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
}[char]));
const today = () => new Date().toISOString().slice(0, 10);
const currentStatus = (book) => notes[book.id]?.readStatus || book.readStatus || "Unread";
const currentOwnership = (book) => {
  if (notes[book.id]?.ownershipStatus) return notes[book.id].ownershipStatus;
  const sourceStatus = text(book.ownership).toLocaleLowerCase();
  return ["sold", "transferred"].includes(sourceStatus) || Boolean(text(book.sold).trim()) ? "released" : "owned";
};
const currentFormat = (book) => {
  const saved = text(notes[book.id]?.format).trim();
  const source = saved || text(book.format).trim();
  if (/^(digital|ebook|kindle|電子書籍|電子|デジタル)$/i.test(source)) return "Digital";
  if (/^(physical|paper|紙|紙の本)$/i.test(source)) return "Physical";
  if (!source && /kindle|電子書籍|ebook/i.test(text(book.store))) return "Digital";
  return "Unknown";
};
const ebookKind = (book) => text(book.epub).trim() ? "EPUB" : text(book.pdf).trim() ? "PDF" : "";
const hasEbook = (book) => Boolean(ebookKind(book));
const ebookSize = (book) => ebookKind(book) === "EPUB" ? Number(book.epubSize || 0) : Number(book.pdfSize || 0);
const formatShortLabel = (book) => hasEbook(book) ? ebookKind(book) : currentFormat(book) === "Digital" ? "電子書籍" : currentFormat(book) === "Physical" ? "紙の本" : "形式未設定";
const formatBytes = (bytes) => {
  const size = Number(bytes || 0);
  if (!size) return "";
  if (size >= 1024 * 1024 * 1024) return `${(size / (1024 * 1024 * 1024)).toFixed(1)} GB`;
  if (size >= 1024 * 1024) return `${(size / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(size / 1024))} KB`;
};
const readCount = () => books.filter(book => currentStatus(book) === "Read").length;
const ownedCount = () => books.filter(book => currentOwnership(book) === "owned").length;
const releasedCount = () => books.filter(book => currentOwnership(book) === "released").length;
const ownedFormatCount = (format) => books.filter(book => currentOwnership(book) === "owned" && !hasEbook(book) && currentFormat(book) === format).length;
const ownedEbookCount = () => books.filter(book => currentOwnership(book) === "owned" && hasEbook(book)).length;

const THEME_KEY = "book-shelf:theme";
function preferredTheme() {
  try {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved === "dark" || saved === "light") return saved;
  } catch (_) {}
  return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}
function applyTheme(theme, persist = false) {
  const next = theme === "dark" ? "dark" : "light";
  document.documentElement.dataset.theme = next;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", next === "dark" ? "#1c2421" : "#f7f4ed");
  const button = $("#theme-toggle");
  if (button) {
    const dark = next === "dark";
    button.setAttribute("aria-pressed", dark ? "true" : "false");
    button.setAttribute("aria-label", dark ? "ライトモードに切り替え" : "ダークモードに切り替え");
    button.title = dark ? "ライトモードに切り替え" : "ダークモードに切り替え";
    const icon = button.querySelector(".theme-toggle-icon");
    const label = button.querySelector(".theme-toggle-label");
    if (icon) icon.textContent = dark ? "☀" : "☾";
    if (label) label.textContent = dark ? "ライト" : "ダーク";
  }
  if (persist) { try { localStorage.setItem(THEME_KEY, next); } catch (_) {} }
}
function toggleTheme() {
  applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark", true);
}
applyTheme(preferredTheme());

function hash(value) {
  let result = 0;
  for (const char of text(value)) result = (result * 31 + char.charCodeAt(0)) | 0;
  return Math.abs(result);
}

function coverMarkup(book, detail = false) {
  const entry = notes[book.id] || {};
  const uploaded = entry.cover;
  const source = uploaded || book.cover;
  const color = colors[hash(book.title) % colors.length];
  const author = book.author || book.publisher || "MY BOOK SHELF";
  const image = source ? `<img class="cover-image" src="${escapeHtml(source)}" alt="" loading="lazy" onload="this.previousElementSibling.classList.add('image-loaded')" onerror="this.remove()">` : "";
  const format = currentFormat(book);
  const kind = ebookKind(book);
  const formatBadge = (format === "Unknown" && !kind) ? "" : `<span class="format-badge format-${kind ? kind.toLowerCase() : format.toLowerCase()}">${formatShortLabel(book)}</span>`;
  return `<div class="${detail ? "detail-cover" : "cover-wrap"}" ${detail && source ? `data-preview-image="${escapeHtml(source)}"` : ""}>
    <div class="cover-placeholder" style="background:linear-gradient(150deg,${color},${colors[(hash(book.title) + 3) % colors.length]})">
      <span class="cover-author">${escapeHtml(author)}</span>
      <span class="cover-title">${escapeHtml(book.title)}</span>
      <span><i class="cover-rule"></i><span class="cover-publisher">${escapeHtml(book.publisher || "BOOKS")}</span></span>
    </div>${image}${detail ? "" : `${formatBadge}<span class="status-badge ${currentOwnership(book) === "released" ? "status-released" : "status-owned"}">${currentOwnership(book) === "released" ? "手放した" : "所蔵中"}</span>`}
  </div>`;
}

function statusLabel(status) {
  return status === "Read" ? "読了" : status === "Want to Read" ? "読みたい" : "未読";
}

function shownBooks() {
  const query = $("#search").value.trim().toLocaleLowerCase();
  let result = books.filter(book => {
    const status = currentStatus(book);
    const ownership = currentOwnership(book);
    if (["owned", "released"].includes(activeFilter)) {
      if (ownership !== activeFilter) return false;
    } else if (activeFilter === "ebook") {
      if (ownership !== "owned" || !hasEbook(book)) return false;
    } else if (["paper", "digital"].includes(activeFilter)) {
      if (ownership !== "owned" || hasEbook(book)) return false;
      if (currentFormat(book) !== (activeFilter === "paper" ? "Physical" : "Digital")) return false;
    } else if (activeFilter !== "all" && status !== activeFilter) return false;
    if (query && ![book.title, book.author, book.isbn, book.publisher, book.genre].some(value => text(value).toLocaleLowerCase().includes(query))) return false;
    if (activeGenre) {
      const genreText = text(book.genre).toLocaleLowerCase();
      const genreTarget = text(activeGenre).toLocaleLowerCase();
      if (!genreText || !genreText.includes(genreTarget)) return false;
    }
    return true;
  });
  const sort = $("#sort-select").value;
  result.sort((a, b) => sort === "author"
    ? sharedCollator.compare(a.author || "", b.author || "") || sharedCollator.compare(a.title, b.title)
    : sort === "recent"
      ? text(b.bought).localeCompare(text(a.bought)) || sharedCollator.compare(a.title, b.title)
      : sharedCollator.compare(a.title, b.title));
  return result;
}

function bookCard(book) {
  const entry = notes[book.id] || {};
  const rating = Number(entry.rating || 0);
  return `<article class="book-card" tabindex="0" role="button" data-id="${escapeHtml(book.id)}" aria-label="${escapeHtml(book.title)}の詳細">
    ${coverMarkup(book)}
    <div class="book-info">
      <h3 class="book-title">${escapeHtml(book.title)}</h3>
      <div class="book-author">${escapeHtml(book.author || book.publisher || "著者不明")}</div>
      <div class="book-meta"><span>${escapeHtml(book.genre || book.language || "—")}${ebookKind(book) ? ` <b class="pdf-badge">${ebookKind(book)}</b>` : ""}</span><span class="reading-meta">${escapeHtml(statusLabel(currentStatus(book)))} ${rating ? `<b class="book-stars">${"★".repeat(rating)}</b>` : escapeHtml(book.review || "")}</span></div>
    </div>
  </article>`;
}

function renderBooks() {
  const list = shownBooks();
  $("#shown-count").textContent = `${list.length.toLocaleString("ja-JP")}冊`;
  if (activeFilter === "owned") {
    const groups = [
      { label: "紙の本", caption: "PAPER BOOKS", books: list.filter(book => !hasEbook(book) && currentFormat(book) === "Physical") },
      { label: "電子書籍（Kindleなど）", caption: "DIGITAL BOOKS", books: list.filter(book => !hasEbook(book) && currentFormat(book) === "Digital") },
      { label: "PDF/EPUB", caption: "PDF / EPUB BOOKS", books: list.filter(book => hasEbook(book)) },
      { label: "形式未設定", caption: "UNCLASSIFIED", books: list.filter(book => !hasEbook(book) && currentFormat(book) === "Unknown") },
    ].filter(group => group.books.length);
    $("#book-grid").innerHTML = groups.map(group => `<div class="book-group-heading">
      <div><span>${group.caption}</span><strong>${group.label}</strong></div>
      <b>${group.books.length.toLocaleString("ja-JP")}冊</b>
    </div>${group.books.map(bookCard).join("")}`).join("");
  } else {
    $("#book-grid").innerHTML = list.map(bookCard).join("");
  }
  $("#empty-state").hidden = list.length > 0;
  $("#book-grid").hidden = list.length === 0;
  renderGenreChips();
  updateDailyRecommendationVisibility();
  refreshStats();
}

function genreOptions() {
  const counts = new Map();
  books.forEach(book => {
    const genre = text(book.genre).trim();
    if (!genre) return;
    const key = genre.toLocaleLowerCase();
    const entry = counts.get(key) || { label: genre, count: 0 };
    entry.count += 1;
    counts.set(key, entry);
  });
  return Array.from(counts.values()).sort((a, b) => b.count - a.count || a.label.localeCompare(b.label, "ja"));
}

let lastGenreChipsKey = "";
function renderGenreChips() {
  const host = $("#genre-chips");
  if (!host) return;
  const query = text($("#genre-search")?.value).trim().toLocaleLowerCase();
  const options = genreOptions().filter(option => !query || option.label.toLocaleLowerCase().includes(query));
  const activeGenreKey = text(activeGenre).toLocaleLowerCase();
  const key = JSON.stringify({ query, options, activeGenreKey });
  if (key !== lastGenreChipsKey || !host.children.length) {
    lastGenreChipsKey = key;
    if (!options.length) {
      host.innerHTML = `<div class="daily-empty">該当するジャンルがありません。</div>`;
    } else {
      host.innerHTML = options.map(option => `<button type="button" class="filter-chip${activeGenre && option.label.toLocaleLowerCase() === activeGenre.toLocaleLowerCase() ? " selected" : ""}" data-genre="${escapeHtml(option.label)}"><span>${escapeHtml(option.label)}</span><span class="chip-count">${option.count.toLocaleString("ja-JP")}</span></button>`).join("");
    }
  }
  host.hidden = false;
  const baseLabel = { all: "すべての本", owned: "所蔵中", paper: "所蔵中の紙の本", digital: "所蔵中の電子書籍", ebook: "所蔵中のPDF/EPUB", released: "手放した本", Read: "読了した本", Unread: "これから読む", "Want to Read": "読みたい本" }[activeFilter] || "すべての本";
  const label = activeGenre ? `${baseLabel} / ジャンル ${activeGenre}` : baseLabel;
  $("#crumb-label").textContent = label;
  $("#section-title").childNodes[0].textContent = label;
}

const DAILY_RECOMMENDATION_STORAGE_KEY = "book-shelf:daily-recommendations";
const DAILY_RECOMMENDATION_COUNT_STORAGE_KEY = "book-shelf:daily-recommendation-count";
const DAILY_RECOMMENDATION_DEFAULT_COUNT = 9;
const DAILY_RECOMMENDATION_MIN_COUNT = 1;
const DAILY_RECOMMENDATION_MAX_COUNT = 30;
let dailyRecommendationCount = readDailyRecommendationCount();
let dailyAutoTimer = null;

function clampDailyRecommendationCount(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return DAILY_RECOMMENDATION_DEFAULT_COUNT;
  return Math.max(DAILY_RECOMMENDATION_MIN_COUNT, Math.min(DAILY_RECOMMENDATION_MAX_COUNT, Math.round(number)));
}

function readDailyRecommendationCount() {
  try {
    const raw = window.localStorage.getItem(DAILY_RECOMMENDATION_COUNT_STORAGE_KEY);
    if (raw == null || raw === "") return DAILY_RECOMMENDATION_DEFAULT_COUNT;
    return clampDailyRecommendationCount(raw);
  } catch (_) {
    return DAILY_RECOMMENDATION_DEFAULT_COUNT;
  }
}

function saveDailyRecommendationCount(value) {
  try {
    window.localStorage.setItem(DAILY_RECOMMENDATION_COUNT_STORAGE_KEY, String(value));
  } catch (_) {}
}

function saveDailyRecommendationBatch(bookIds) {
  try {
    window.localStorage.setItem(DAILY_RECOMMENDATION_STORAGE_KEY, JSON.stringify({ date: today(), bookIds }));
  } catch (_) {}
}

function dailyBookPool() {
  const candidates = books.filter(book => currentOwnership(book) === "owned");
  return candidates.length ? candidates : books;
}

function seededRandom(seed) {
  let state = (Number(seed) || 0) >>> 0;
  return () => {
    state = (state * 1664525 + 1013904223) >>> 0;
    return state / 4294967296;
  };
}

function dailyBatchFor(salt) {
  const pool = dailyBookPool();
  if (!pool.length) return [];
  const seedSource = `${today()}|${salt}|${pool.map(book => `${book.id}:${book.title}`).join(",")}`;
  const rng = seededRandom(hash(seedSource));
  const shuffled = [...pool];
  // Fisher–Yates shuffle so recommendations are random across the full
  // library instead of contiguous slices in catalog/genre order.
  for (let i = shuffled.length - 1; i > 0; i--) {
    const j = Math.floor(rng() * (i + 1));
    [shuffled[i], shuffled[j]] = [shuffled[j], shuffled[i]];
  }
  return shuffled.slice(0, Math.min(dailyRecommendationCount, shuffled.length));
}

function dailyRecommendedBooks(salt = dailySalt) {
  const batch = dailyBatchFor(salt);
  saveDailyRecommendationBatch(batch.map(book => String(book.id)));
  return batch;
}

function dailyCardMarkup(book) {
  const color = colors[hash(book.title) % colors.length];
  const author = book.author || book.publisher || "MY BOOK SHELF";
  const image = book.cover ? `<img class="cover-image" src="${escapeHtml(book.cover)}" alt="" loading="lazy" onload="this.previousElementSibling.classList.add('image-loaded')" onerror="this.remove()">` : "";
  return `<button type="button" class="daily-card" data-daily-open="${escapeHtml(book.id)}" aria-label="${escapeHtml(book.title)}の詳細を開く">
    <div class="daily-card-content">
      <div class="daily-cover"><div class="cover-wrap"><div class="cover-placeholder" style="background:linear-gradient(150deg,${color},${colors[(hash(book.title) + 3) % colors.length]})"><span class="cover-author">${escapeHtml(author)}</span><span class="cover-title">${escapeHtml(book.title)}</span><span><i class="cover-rule"></i><span class="cover-publisher">${escapeHtml(book.publisher || "BOOKS")}</span></span></div>${image}</div></div>
      <div class="daily-title">${escapeHtml(book.title)}</div>
      <div class="daily-author">${escapeHtml(book.author || book.publisher || "著者不明")}</div>
    </div>
  </button>`;
}

function syncDailyCarousel() {
  const track = $("#daily-recommendation .daily-track");
  if (!track) return;
  const cards = $$(".daily-card", track);
  if (!cards.length) return;
  const center = track.scrollLeft + track.clientWidth / 2;
  let bestIndex = -1;
  let bestDist = Infinity;
  cards.forEach((card, index) => {
    const cardCenter = card.offsetLeft + card.offsetWidth / 2;
    const dist = Math.abs(center - cardCenter);
    if (dist < bestDist) {
      bestDist = dist;
      bestIndex = index;
    }
  });
  // The scroll-snap area is stable; scaling happens inside `.daily-card-content`.
  const centeredIndex = bestIndex;
  cards.forEach((card, index) => card.classList.toggle("is-center", index === centeredIndex));
}

function scrollDailyToIndex(index, behavior = "smooth") {
  const track = $("#daily-recommendation .daily-track");
  if (!track) return;
  const cards = $$(".daily-card", track);
  if (!cards.length) return;
  const card = cards[(index + cards.length) % cards.length];
  const left = card.offsetLeft - (track.clientWidth - card.offsetWidth) / 2;
  track.scrollTo({ left: Math.max(0, left), behavior });
}

function normalizeDailyLoopScroll(track, perCopyCount) {
  if (!track || perCopyCount < 1) return;
  const cards = $$(".daily-card", track);
  if (cards.length < perCopyCount * 3) return;
  const setWidth = cards[perCopyCount].offsetLeft - cards[0].offsetLeft;
  if (!setWidth) return;
  // Three identical sets are rendered. Keep scrolling inside the middle set,
  // jumping one full set when either edge is reached so the list can rotate.
  if (track.scrollLeft <= 1) {
    track.scrollLeft += setWidth;
  } else if (track.scrollLeft >= setWidth * 2 - 1) {
    track.scrollLeft -= setWidth;
  }
  syncDailyCarousel();
}

function currentDailySnappedIndex() {
  const track = $("#daily-recommendation .daily-track");
  if (!track) return 0;
  const cards = $$(".daily-card", track);
  if (!cards.length) return 0;
  const center = track.scrollLeft + track.clientWidth / 2;
  let current = 0;
  let bestDist = Infinity;
  cards.forEach((card, i) => {
    const dist = Math.abs((card.offsetLeft + card.offsetWidth / 2) - center);
    if (dist < bestDist) { bestDist = dist; current = i; }
  });
  return current;
}

function moveDailyCarousel(delta) {
  scrollDailyToIndex(currentDailySnappedIndex() + delta);
}

function startDailyAutoRotate() {
  clearInterval(dailyAutoTimer);
  dailyAutoTimer = setInterval(() => {
    const host = $("#daily-recommendation");
    const track = host?.querySelector(".daily-track");
    if (!host || host.hidden || !track) return;
    if (host.matches(":hover")) return;
    if (track.contains(document.activeElement)) return; // don't fight keyboard/focus navigation
    const cards = $$(".daily-card", track);
    if (cards.length < 2) return;
    moveDailyCarousel(1);
  }, 4200);
}

function shouldShowDailyRecommendation() {
  const query = text($("#search")?.value).trim();
  return activeView === "all"
    && activeFilter === "all"
    && !query
    && !activeGenre;
}

function updateDailyRecommendationVisibility() {
  const host = $("#daily-recommendation");
  if (!host) return;
  const hasRenderedCarousel = Boolean(host.querySelector(".daily-track"));
  host.hidden = !shouldShowDailyRecommendation() || !hasRenderedCarousel;
}

function renderDailyRecommendation(salt = dailySalt) {
  const host = $("#daily-recommendation");
  if (!host) return;
  if (!shouldShowDailyRecommendation()) {
    host.hidden = true;
    return;
  }
  const batch = dailyRecommendedBooks(salt);
  if (!batch.length) {
    host.hidden = true;
    host.innerHTML = "";
    return;
  }
  const perCopyCount = batch.length;
  const cardsHtml = batch.map(book => dailyCardMarkup(book)).join("");
  // Render three identical sets; scroll listener rewinds by one set at the
  // boundaries, producing a seamless rotating carousel in both directions.
  const loopedCardsHtml = `${cardsHtml}${cardsHtml}${cardsHtml}`;
  host.innerHTML = `
    <div class="daily-head">
      <div>
        <span class="daily-eyebrow">DAILY RECOMMENDATION</span>
        <h3 class="daily-heading">今日のおすすめの本</h3>
      </div>
      <div class="daily-head-actions">
        <div class="daily-sub">左右キー（ホバーでも可）· スクロール · 端から回転</div>
        <label class="daily-count-label" for="daily-count">表示
          <input id="daily-count" data-daily-count type="number" min="${DAILY_RECOMMENDATION_MIN_COUNT}" max="${DAILY_RECOMMENDATION_MAX_COUNT}" step="1" value="${dailyRecommendationCount}" aria-label="おすすめ表示冊数">冊
        </label>
        <button type="button" id="daily-refresh" class="daily-refresh-btn" data-daily-refresh title="おすすめを更新（Rキー / F5）">更新 <kbd>R</kbd></button>
      </div>
    </div>
    <div class="daily-track" tabindex="0" role="region" aria-roledescription="carousel" aria-label="今日のおすすめ。左右キーで1冊ずつ移動できます">${loopedCardsHtml}</div>`;
  host.hidden = false;
  const track = host.querySelector(".daily-track");
  track.addEventListener("scroll", () => {
    normalizeDailyLoopScroll(track, perCopyCount);
    window.requestAnimationFrame(syncDailyCarousel);
  }, { passive: true });
  window.requestAnimationFrame(() => {
    syncDailyCarousel();
    // Start in the middle set; either direction has a full copy to scroll.
    if (perCopyCount > 2) scrollDailyToIndex(perCopyCount + Math.min(2, Math.floor(perCopyCount / 2)), "auto");
    else if (perCopyCount > 0) scrollDailyToIndex(perCopyCount, "auto");
    else syncDailyCarousel();
  });
  startDailyAutoRotate();
}

function advanceDailyRecommendation() {
  if (!shouldShowDailyRecommendation()) {
    updateDailyRecommendationVisibility();
    return dailySalt;
  }
  dailySalt += 1;
  renderDailyRecommendation();
  return dailySalt;
}

function refreshStats() {
  const read = readCount();
  const owned = ownedCount();
  const released = releasedCount();
  const total = books.length;
  // Released books are not part of the current shelf, so they do not count
  // toward the reading rate.
  const readOwned = books.filter(book => currentOwnership(book) === "owned" && currentStatus(book) === "Read").length;
  $("#stat-total").textContent = total.toLocaleString("ja-JP");
  $("#stat-owned").textContent = owned.toLocaleString("ja-JP");
  $("#stat-released").textContent = released.toLocaleString("ja-JP");
  const rate = $("#stat-rate");
  rate.innerHTML = `${owned ? (readOwned / owned * 100).toFixed(2) : "0.00"}<small>%</small>`;
  rate.title = `所蔵中の${owned.toLocaleString("ja-JP")}冊のうち読了${readOwned.toLocaleString("ja-JP")}冊（手放した本は除く）`;
  $("#all-count").textContent = total.toLocaleString("ja-JP");
  $("#unread-count").textContent = books.filter(book => currentStatus(book) === "Unread").length.toLocaleString("ja-JP");
  $("#read-count").textContent = read.toLocaleString("ja-JP");
  $("#owned-count").textContent = owned.toLocaleString("ja-JP");
  $("#released-count").textContent = released.toLocaleString("ja-JP");
  $("#chip-all").textContent = total.toLocaleString("ja-JP");
  $("#chip-owned").textContent = owned.toLocaleString("ja-JP");
  $("#chip-paper").textContent = ownedFormatCount("Physical").toLocaleString("ja-JP");
  $("#chip-digital").textContent = ownedFormatCount("Digital").toLocaleString("ja-JP");
  $("#chip-ebook").textContent = ownedEbookCount().toLocaleString("ja-JP");
  $("#ebook-count").textContent = ownedEbookCount().toLocaleString("ja-JP");
  $("#shown-count").textContent = `${shownBooks().length.toLocaleString("ja-JP")}冊`;
}

function setView(view) {
  activeView = view;
  activeFilter = view === "all" ? "all" : view;
  activeGenre = "";
  $$(".nav-item").forEach(button => button.classList.toggle("active", button.dataset.view === view));
  $$(".filters > .filter-chip").forEach(button => button.classList.toggle("selected", button.dataset.filter === activeFilter));
  const labels = { all: "すべての本", owned: "所蔵中", paper: "所蔵中の紙の本", digital: "所蔵中の電子書籍", ebook: "所蔵中のPDF/EPUB", released: "手放した本", Unread: "これから読む", Read: "読了した本", "Want to Read": "読みたい本" };
  $("#crumb-label").textContent = labels[view] || labels.all;
  $("#section-title").childNodes[0].textContent = labels[view] || labels.all;
  renderBooks();
}

function showToast(message) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("show"), 2500);
}

function markSaving(state) {
  const element = $("#save-state");
  element.classList.toggle("saving", state === "saving");
  element.classList.toggle("error", state === "error");
  element.lastChild.textContent = state === "saving" ? "保存中…" : state === "error" ? "保存できません" : "自動保存";
}

function queueSave() {
  markSaving("saving");
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveNotes, 450);
}

async function saveNotes() {
  clearTimeout(saveTimer);
  try {
    const response = await fetch("/api/notes", {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(notes)
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(result.error || "保存できませんでした。アプリを起動した状態でお試しください。");
    }
    markSaving("saved");
    return true;
  } catch (error) {
    markSaving("error");
    showToast(error.message);
    return false;
  }
}

function getEntry(book) {
  if (!notes[book.id]) notes[book.id] = { history: [], attachments: [] };
  const entry = notes[book.id];
  if (!Array.isArray(entry.history)) entry.history = [];
  if (!Array.isArray(entry.attachments)) entry.attachments = [];
  return entry;
}

function infoField(label, value) {
  return `<div class="field"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value || "—")}</strong></div>`;
}

function editFieldMarkup(field, draft) {
  return `<label class="add-field${field.wide ? " wide" : ""}"><span>${escapeHtml(field.label)}</span><input type="text" data-edit-field="${field.key}" value="${escapeHtml(draft[field.key] || "")}" maxlength="${field.maxlength}" placeholder="${escapeHtml(field.placeholder || "")}" autocomplete="off" spellcheck="false"></label>`;
}

function bookInfoMarkup(book, editing) {
  if (!editing) {
    return `<div class="detail-fields">
      ${infoField("出版社", book.publisher)}
      ${infoField("出版日", book.published)}
      ${infoField("ISBN", book.isbn)}
      ${infoField("ページ数", book.pages)}
      ${infoField("言語", book.language)}
      ${infoField("購入日", book.bought)}
      ${infoField("購入先", book.store)}
      ${infoField("本の状態", book.condition)}
      ${book.sold ? infoField("売却記録", book.sold) : ""}
      ${ebookKind(book) ? infoField(ebookKind(book), `${formatBytes(ebookSize(book))}・アプリ内に保存`) : ""}
    </div>`;
  }
  return `<div class="edit-grid">${BOOK_EDIT_FIELDS.map(field => editFieldMarkup(field, bookDraft)).join("")}</div>
    <p class="edit-hint">変更は「変更を保存」を押し、確認したうえで保存されます。</p>
    <div class="edit-actions">
      <button type="button" class="edit-save" data-save-book>変更を保存</button>
      <button type="button" class="edit-cancel" data-cancel-book>キャンセル</button>
    </div>
    <div class="edit-confirm" id="edit-confirm" hidden>
      <span>この内容で保存しますか？</span>
      <button type="button" class="edit-confirm-save" data-confirm-save-book>保存する</button>
      <button type="button" class="edit-confirm-back" data-close-edit-confirm>編集に戻る</button>
    </div>`;
}

function historyItemMarkup(item) {
  const pending = pendingHistoryDelete === item._index;
  const actions = pending
    ? `<div class="history-confirm"><span>この記録を削除しますか？</span><button type="button" class="history-confirm-delete" data-confirm-history="${item._index}">削除する</button><button type="button" class="history-cancel" data-cancel-history>キャンセル</button></div>`
    : `<button type="button" class="history-remove" data-remove-history="${item._index}" aria-label="この読書記録を削除" title="この記録を削除">×</button>`;
  return `<li class="history-item${pending ? " confirming" : ""}"><time>${escapeHtml(item.date)}</time><span>${escapeHtml(item.note || "読了")}</span>${actions}</li>`;
}

function renderDetail(book) {
  if (selectedBook?.id !== book.id) {
    pendingHistoryDelete = null;
    pendingBookDeleteId = null;
    editingBookId = null;
    bookDraft = null;
  }
  selectedBook = book;
  const editing = editingBookId === book.id && Boolean(bookDraft);
  const entry = getEntry(book);
  const history = entry.history.map((item, index) => ({ ...item, _index: index })).sort((a, b) => text(b.date).localeCompare(text(a.date)));
  const googleUrl = `https://www.google.com/search?q=${encodeURIComponent([book.title, book.author].filter(Boolean).join(" "))}`;
  const booksUrl = book.googleBooksUrl || `https://books.google.com/books?vid=ISBN${encodeURIComponent(book.isbn || "")}&hl=ja`;
  const amazonUrl = book.amazonUrl || `https://www.amazon.co.jp/s?k=${encodeURIComponent([book.title, book.author].filter(Boolean).join(" "))}`;
  const status = currentStatus(book);
  const ownership = currentOwnership(book);
  const format = currentFormat(book);
  const rating = Number(entry.rating || 0);
  const kind = ebookKind(book);
  const ebookActions = !kind ? "" : kind === "EPUB" ? `<div class="pdf-actions">
          <button type="button" class="pdf-open-btn" data-read-epub="${escapeHtml(book.id)}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h7a3 3 0 0 1 3 3v11a2 2 0 0 0-2-2H4z"/><path d="M20 5h-5a3 3 0 0 0-3 3v11a2 2 0 0 1 2-2h6z"/></svg><span><strong>EPUBを読む</strong><small>アプリ内で表示</small></span></button>
          <a class="pdf-browser-link" href="/api/books/${encodeURIComponent(book.id)}/ebook?download=1">ダウンロード</a>
          <span class="pdf-size">${formatBytes(ebookSize(book))}</span>
        </div>` : `<div class="pdf-actions">
          <button type="button" class="pdf-open-btn" data-open-ebook="${escapeHtml(book.id)}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h8l4 4v14H6z"/><path d="M14 3v5h5"/><path d="M9 13h6M9 17h4"/></svg><span><strong>PDFを開く</strong><small>PCのビューアで表示</small></span></button>
          <a class="pdf-browser-link" href="/api/books/${encodeURIComponent(book.id)}/ebook" target="_blank" rel="noopener noreferrer">ブラウザで表示</a>
          <span class="pdf-size">${formatBytes(ebookSize(book))}</span>
        </div>`;
  $("#detail-content").innerHTML = `<div class="detail-content">
    <div class="detail-top">
      ${coverMarkup(book, true)}
      <div class="detail-heading">
        <div class="eyebrow"><span></span> BOOK DETAILS</div>
        <h2 id="detail-title">${escapeHtml(book.title)}</h2>
        <p class="detail-author">${escapeHtml(book.author || "著者不明")}</p>
        <div class="detail-tags">${book.genre ? `<span class="detail-tag">${escapeHtml(book.genre)}</span>` : ""}<span class="detail-tag ${ownership === "released" ? "ownership-released" : "ownership-owned"}">${ownership === "released" ? "手放した" : "所蔵中"}</span><span class="detail-tag muted">${escapeHtml(statusLabel(status))}</span>${format !== "Unknown" || kind ? `<span class="detail-tag format-tag">${escapeHtml(formatShortLabel(book))}</span>` : ""}</div>
        <div class="external-links">
          <a href="${escapeHtml(amazonUrl)}" target="_blank" rel="noopener noreferrer">↗ Amazonで見る</a>
          <a href="${escapeHtml(googleUrl)}" target="_blank" rel="noopener noreferrer">⌕ Googleで検索</a>
          ${book.isbn ? `<a href="https://search.worldcat.org/search?q=${encodeURIComponent(book.isbn)}" target="_blank" rel="noopener noreferrer">↗ ISBNで探す</a>` : ""}
          ${book.isbn || book.googleBooksUrl ? `<a href="${escapeHtml(booksUrl)}" target="_blank" rel="noopener noreferrer">↗ Google Books</a>` : ""}
          ${book.ndlUrl ? `<a href="${escapeHtml(book.ndlUrl)}" target="_blank" rel="noopener noreferrer">↗ 国会図書館</a>` : ""}
        </div>
        ${ebookActions}
        <div class="pdf-actions">
          <button type="button" class="pdf-open-btn" data-fix-ebook="${escapeHtml(book.id)}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 4h12a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z"/><path d="M12 10v6M9 13h6"/></svg><span><strong>PDF/EPUBを再取得して修正</strong><small>PDF/EPUB内の情報を再読込</small></span></button>
        </div>
      </div>
    </div>
    <div class="detail-columns">
      <section>
        <div class="detail-block">
          <div class="detail-label"><span>▤</span>本の情報${editing ? '<small class="edit-mode-badge">編集中</small>' : '<span class="detail-label-actions"><button type="button" class="detail-enrich-btn" data-enrich-book>⟳ 内容を検索して補完</button><button type="button" class="detail-edit-btn" data-edit-book>✎ 編集</button></span>'}</div>
          ${bookInfoMarkup(book, editing)}
          ${book.description || book.raw?.["Information Source"] ? `<div class="book-description">${book.description ? `<strong>内容紹介</strong><p>${escapeHtml(book.description)}</p>` : ""}<small>出典：${escapeHtml(book.raw?.["Information Source"] || book.coverProvider || "書誌データ")}</small></div>` : ""}
        </div>
        <div class="detail-block">
          <div class="detail-label"><span>◷</span>読書の記録<small>読んだ日や、そのときの気づきを記録</small></div>
          <ul class="history-list">${history.length ? history.map(historyItemMarkup).join("") : ""}</ul>
          ${history.length ? "" : '<p class="history-empty">まだ記録はありません。</p>'}
          <form id="history-form" class="history-form">
            <input class="history-date" name="date" type="date" value="${today()}" aria-label="読んだ日">
            <input class="history-note" name="note" maxlength="250" placeholder="読書メモをひとこと…" aria-label="読書メモ">
            <button class="history-add" type="submit">記録</button>
          </form>
        </div>
      </section>
      <section>
        <div class="detail-block">
          <div class="detail-label"><span>✎</span>読書ノート</div>
          <div class="field" style="margin-bottom:8px"><span>読書状況</span>
            <select class="status-select" id="detail-status">
              <option value="Unread" ${status === "Unread" ? "selected" : ""}>これから読む</option>
              <option value="Read" ${status === "Read" ? "selected" : ""}>読了した</option>
              <option value="Want to Read" ${status === "Want to Read" ? "selected" : ""}>読みたい</option>
            </select>
          </div>
          <div class="field" style="margin-bottom:8px"><span>所蔵状況</span>
            <select class="status-select" id="ownership-status">
              <option value="owned" ${ownership === "owned" ? "selected" : ""}>所蔵中</option>
              <option value="released" ${ownership === "released" ? "selected" : ""}>手放した</option>
            </select>
          </div>
          <div class="field" style="margin-bottom:8px"><span>本の形式</span>
            <select class="status-select" id="detail-format">
              <option value="Physical" ${format === "Physical" ? "selected" : ""}>紙の本</option>
              <option value="Digital" ${format === "Digital" ? "selected" : ""}>電子書籍（Kindleなど）</option>
              ${format === "Unknown" ? '<option value="" selected>形式未設定</option>' : ""}
            </select>
          </div>
          <div class="detail-label" style="margin:13px 0 5px"><span>★</span>お気に入り度</div>
          <div class="rating-row" aria-label="お気に入り度">${[1, 2, 3, 4, 5].map(number => `<button class="rating-star ${number <= rating ? "on" : ""}" data-rating="${number}" aria-label="${number}つ星">★</button>`).join("")}</div>
        </div>
        <div class="detail-block">
          <div class="detail-label"><span>✧</span>要約・印象に残ったこと</div>
          <textarea id="summary-input" class="memo-input" placeholder="本の要約や、心に残った言葉を書き留めておきましょう…">${escapeHtml(entry.summary || "")}</textarea>
        </div>
        <div class="detail-block">
          <div class="detail-label"><span>♡</span>感想・メモ</div>
          <textarea id="notes-input" class="memo-input" placeholder="読んで感じたことや、あとで見返したいメモ…">${escapeHtml(entry.notes ?? book.notes ?? "")}</textarea>
        </div>
        <div class="detail-block">
          <div class="detail-label"><span>▧</span>写真・画像を添付<small>本の写真やメモを貼り付け</small></div>
          <div class="attachments">${entry.attachments.map((url, index) => `<div class="attachment"><img src="${escapeHtml(url)}" alt="添付画像 ${index + 1}" data-preview-image="${escapeHtml(url)}"><button type="button" data-remove-image="${index}" aria-label="画像を削除">×</button></div>`).join("")}</div>
          <label class="upload-label">＋ 画像を選ぶ<input id="image-upload" type="file" accept="image/*" multiple></label>
          <p class="paste-hint">画像をコピーして、このウィンドウで Ctrl + V でも貼り付けできます。</p>
        </div>
      </section>
    </div>
    <div class="detail-footer">
      ${pendingBookDeleteId === book.id ? `<div class="delete-book-confirm">
        <div class="delete-book-message"><strong>この本をゴミ箱に移動しますか？</strong><span>「${escapeHtml(book.title)}」は、あとからサイドバーの「ゴミ箱」で元に戻せます。</span></div>
        <div class="delete-book-actions"><button type="button" class="delete-book-confirm-btn" data-confirm-delete-book="${escapeHtml(book.id)}">ゴミ箱へ移動</button><button type="button" class="delete-book-cancel" data-cancel-delete-book>キャンセル</button></div>
      </div>` : `<button type="button" class="delete-book-btn" data-delete-book="${escapeHtml(book.id)}">⌫ この本を削除（ゴミ箱へ）</button>`}
    </div>
  </div>`;
  $("#modal-backdrop").hidden = false;
  document.body.style.overflow = "hidden";
}

function closeDetail() {
  $("#modal-backdrop").hidden = true;
  document.body.style.overflow = "";
  selectedBook = null;
  pendingHistoryDelete = null;
  pendingBookDeleteId = null;
  editingBookId = null;
  bookDraft = null;
}

function openImagePreview(url) {
  const imagePreview = $("#image-preview-backdrop");
  if (!imagePreview || !url) return;
  const image = $("#image-preview-img");
  if (image) {
    image.src = url;
    image.alt = text(selectedBook?.title || "本の画像") + "の添付画像";
  }
  $("#modal-backdrop").hidden = true;
  imagePreview.hidden = false;
  document.body.style.overflow = "hidden";
}
function closeImagePreview() {
  const imagePreview = $("#image-preview-backdrop");
  if (!imagePreview || imagePreview.hidden) return;
  imagePreview.hidden = true;
  $("#modal-backdrop").hidden = false;
  document.body.style.overflow = "";
}

function renderHelpContent() {
  const container = $("#help-content");
  if (!container) return;
  let lang = "ja";
  try {
    if (window.I18n && typeof window.I18n.getLanguage === "function") lang = window.I18n.getLanguage();
  } catch (_) {}
  const help = window.HELP_TEXT || (typeof HELP_TEXT !== "undefined" ? HELP_TEXT : null);
  container.innerHTML = (help && (help[lang] || help.ja)) || "";
}
function openHelp() {
  renderHelpContent();
  const helpBackdrop = $("#help-backdrop");
  if (helpBackdrop) helpBackdrop.hidden = false;
  document.body.style.overflow = "hidden";
}
function closeHelp() {
  const helpBackdrop = $("#help-backdrop");
  if (helpBackdrop) helpBackdrop.hidden = true;
  document.body.style.overflow = "";
}

function startBookEdit(book) {
  if (!book) return;
  editingBookId = book.id;
  bookDraft = Object.fromEntries(BOOK_EDIT_FIELDS.map(field => [field.key, text(book[field.key])]));
  renderDetail(book);
}

function cancelBookEdit() {
  editingBookId = null;
  bookDraft = null;
  if (selectedBook) renderDetail(selectedBook);
}

async function saveBookEdits() {
  if (!selectedBook || !bookDraft || editingBookId !== selectedBook.id) return;
  const button = $("[data-confirm-save-book]");
  if (button) {
    button.disabled = true;
    button.textContent = "保存中…";
  }
  try {
    const response = await fetch(`/api/books/${encodeURIComponent(selectedBook.id)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(bookDraft),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "本の詳細を保存できませんでした");
    const index = books.findIndex(book => book.id === result.book.id);
    if (index >= 0) books[index] = result.book;
    selectedBook = result.book;
    editingBookId = null;
    bookDraft = null;
    renderDetail(result.book);
    renderBooks();
    refreshEnrichmentStatus();
    showToast("本の詳細を保存しました");
  } catch (error) {
    showToast(error.message || "本の詳細を保存できませんでした");
    if (button) {
      button.disabled = false;
      button.textContent = "保存する";
    }
  }
}

async function enrichSelectedBook() {
  if (!selectedBook) return;
  const bookId = selectedBook.id;
  const button = $("[data-enrich-book]");
  if (button) {
    button.disabled = true;
    button.textContent = "検索中…";
  }
  try {
    const response = await fetch(`/api/books/${encodeURIComponent(bookId)}/enrich`, { method: "POST" });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || "情報を検索できませんでした");
    const index = books.findIndex(book => String(book.id) === String(result.book.id));
    if (index >= 0) books[index] = result.book;
    if (selectedBook && String(selectedBook.id) === String(result.book.id)) selectedBook = result.book;
    renderDetail(result.book);
    renderBooks();
    refreshEnrichmentStatus();
    const labels = {
      title: "タイトル", author: "著者", genre: "ジャンル", pages: "ページ数",
      language: "言語", publisher: "出版社", published: "出版日", isbn: "ISBN",
      description: "内容紹介", cover: "表紙", googleBooksUrl: "Google Books", ndlUrl: "国会図書館",
    };
    const applied = Array.isArray(result.applied) ? result.applied : [];
    if (applied.length) {
      showToast(`${applied.map(key => labels[key] || key).join("・")}を補完しました`);
    } else if (result.state && result.state.status === "error") {
      showToast(`検索できませんでした：${result.state.error || "通信エラー"}`);
    } else if (result.state && result.state.status === "matched") {
      showToast("新しい情報は見つかりませんでした（補完済みです）");
    } else {
      showToast("この本の内容は見つかりませんでした");
    }
  } catch (error) {
    showToast(error.message || "情報を検索できませんでした");
    if (button) {
      button.disabled = false;
      button.textContent = "⟳ 内容を検索して補完";
    }
  }
}

function removeHistory(index) {
  if (!selectedBook) return;
  const entry = getEntry(selectedBook);
  const item = entry.history[index];
  if (!item) return;
  entry.history.splice(index, 1);
  pendingHistoryDelete = null;
  queueSave();
  renderDetail(selectedBook);
  showToast("読書の記録を削除しました");
}

function setTrashResult(message, isError = false) {
  const label = $("#trash-result");
  label.textContent = message;
  label.classList.toggle("error", isError);
}

function renderTrash(items) {
  trashItems = items;
  $("#trash-count").textContent = String(items.length);
  $("#trash-list").innerHTML = items.map(item => {
    const book = item.book || {};
    const title = book.title || "タイトル不明";
    const author = book.author || book.publisher || "著者不明";
    const deletedAt = text(item.deletedAt).replace("T", " ").slice(0, 16);
    const cover = book.cover
      ? `<img src="${escapeHtml(book.cover)}" alt="" loading="lazy" onerror="this.remove()">`
      : escapeHtml(title.slice(0, 1));
    return `<div class="trash-item">
      <div class="trash-cover">${cover}</div>
      <div class="trash-info"><strong>${escapeHtml(title)}</strong><span>${escapeHtml(author)}${deletedAt ? ` · ${escapeHtml(deletedAt)} に削除` : ""}</span></div>
      <div class="trash-actions">
        <button type="button" class="trash-restore" data-restore-trash="${escapeHtml(item.trashId)}">元に戻す</button>
        <button type="button" class="trash-purge" data-purge-trash="${escapeHtml(item.trashId)}">完全に削除</button>
      </div>
    </div>`;
  }).join("");
  $("#trash-list").hidden = items.length === 0;
  $("#trash-empty").hidden = items.length > 0;
}

async function refreshTrash(render = false) {
  try {
    const response = await fetch("/api/trash");
    if (!response.ok) return null;
    const data = await response.json();
    $("#trash-count").textContent = String(data.count || 0);
    if (render || !$("#trash-backdrop").hidden) renderTrash(data.items || []);
    return data;
  } catch (_) {
    return null;
  }
}

async function openTrash() {
  setTrashResult("");
  $("#trash-backdrop").hidden = false;
  document.body.style.overflow = "hidden";
  $("#trash-list").innerHTML = "";
  $("#trash-list").hidden = false;
  $("#trash-empty").hidden = true;
  try {
    const response = await fetch("/api/trash");
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "ゴミ箱を読み込めませんでした");
    renderTrash(data.items || []);
  } catch (error) {
    setTrashResult(error.message, true);
  }
}

function closeTrash() {
  $("#trash-backdrop").hidden = true;
  document.body.style.overflow = "";
}

async function reloadLibraryData() {
  const [catalogResponse, notesResponse] = await Promise.all([fetch("/api/books"), fetch("/api/notes")]);
  if (catalogResponse.ok) books = (await catalogResponse.json()).books;
  if (notesResponse.ok) notes = await notesResponse.json();
  renderBooks();
}

async function deleteBook(bookId) {
  const book = books.find(item => item.id === bookId);
  if (!book) return;
  try {
    const response = await fetch(`/api/books/${encodeURIComponent(bookId)}`, { method: "DELETE" });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "本を削除できませんでした");
    delete notes[bookId];
    pendingBookDeleteId = null;
    closeDetail();
    await reloadLibraryData();
    await refreshTrash(true);
    refreshEnrichmentStatus();
    showToast(`「${book.title}」をゴミ箱に移動しました`);
  } catch (error) {
    showToast(error.message);
  }
}

async function restoreTrash(trashId) {
  setTrashResult("復元しています…");
  try {
    const response = await fetch(`/api/trash/${encodeURIComponent(trashId)}/restore`, { method: "POST" });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "本を復元できませんでした");
    await reloadLibraryData();
    await refreshTrash(true);
    refreshEnrichmentStatus();
    setTrashResult(`「${result.book.title}」を元に戻しました。`);
    showToast(`「${result.book.title}」を元に戻しました`);
  } catch (error) {
    setTrashResult(error.message, true);
  }
}

async function purgeTrash(trashId) {
  const item = trashItems.find(entry => entry.trashId === trashId);
  const title = item?.book?.title || "この本";
  if (!window.confirm(`「${title}」をゴミ箱から完全に削除しますか？\n\nこの操作は元に戻せません。`)) return;
  setTrashResult("完全に削除しています…");
  try {
    const response = await fetch(`/api/trash/${encodeURIComponent(trashId)}`, { method: "DELETE" });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "完全に削除できませんでした");
    await refreshTrash(true);
    setTrashResult(`「${title}」を完全に削除しました。`);
    showToast("ゴミ箱から完全に削除しました");
  } catch (error) {
    setTrashResult(error.message, true);
  }
}

function updateGitHubControls() {
  const sameTarget = $("#github-repo").value.trim() === githubSettings.repo &&
    $("#github-branch").value.trim() === githubSettings.branch;
  $("#consent-repo").textContent = githubSettings.repo || "未設定";
  $("#github-push").disabled = !githubConfigured || !sameTarget || !$("#github-consent").checked;
}

async function openGitHubSettings() {
  $("#github-result").textContent = "";
  $("#github-result").classList.remove("error");
  $("#github-consent").checked = false;
  try {
    const response = await fetch("/api/github/status");
    const result = await response.json();
    if (!response.ok) throw new Error("状態を読み込めませんでした");
    githubConfigured = result.configured;
    githubPushNonce = result.pushNonce || "";
    githubSettings = { repo: result.repo || "", branch: result.branch || "main" };
    $("#github-repo").value = githubSettings.repo;
    $("#github-branch").value = githubSettings.branch;
    $("#github-token").value = "";
    $("#github-token").required = !githubConfigured;
    $("#github-token").placeholder = githubConfigured ? "保存済み（変更しない場合は空欄）" : "github_pat_…";
    $("#github-config-state").textContent = githubConfigured
      ? `連携済み：${githubSettings.repo} / ${githubSettings.branch}（トークンはこのPCにのみ保存）`
      : "未設定です。先にリポジトリとトークンを保存してください。";
    $("#github-config-state").classList.toggle("configured", githubConfigured);
    $("#github-remove").hidden = !githubConfigured;
    updateGitHubControls();
  } catch (error) {
    $("#github-config-state").textContent = "連携設定を読み込めませんでした。";
  }
  $("#github-backdrop").hidden = false;
  document.body.style.overflow = "hidden";
}

function closeGitHubSettings() {
  $("#github-backdrop").hidden = true;
  document.body.style.overflow = "";
}

function setEntryValue(key, value) {
  if (!selectedBook) return;
  const entry = getEntry(selectedBook);
  entry[key] = value;
  queueSave();
}

let epubBook = null;
let epubRendition = null;

function closeEpubReader() {
  if (epubRendition) {
    try { epubRendition.destroy(); } catch (error) { /* already destroyed */ }
  }
  if (epubBook) {
    try { epubBook.destroy(); } catch (error) { /* already destroyed */ }
  }
  epubRendition = null;
  epubBook = null;
  $("#epub-viewer").innerHTML = "";
  $("#epub-reader-backdrop").hidden = true;
  $("#epub-reader-loading").hidden = true;
  document.body.classList.remove("reader-open");
}

async function openEpubReader(bookId) {
  const book = books.find(item => String(item.id) === String(bookId));
  if (!book || ebookKind(book) !== "EPUB") {
    showToast("EPUBが見つかりません");
    return;
  }
  closeEpubReader();
  $("#epub-reader-title").textContent = book.title;
  $("#epub-location").textContent = "—";
  $("#epub-reader-loading").textContent = "読み込み中…";
  $("#epub-reader-loading").hidden = false;
  $("#epub-reader-backdrop").hidden = false;
  document.body.classList.add("reader-open");
  try {
    epubBook = ePub(`/api/books/${encodeURIComponent(book.id)}/ebook`, { openAs: "epub" });
    epubRendition = epubBook.renderTo("epub-viewer", {
      width: "100%",
      height: "100%",
      flow: "paginated",
      spread: "auto",
    });
    epubRendition.on("relocated", location => {
      const displayed = location?.start?.displayed;
      $("#epub-location").textContent = displayed?.total
        ? `${displayed.page} / ${displayed.total}`
        : (location?.start?.href || "").split("/").pop() || "";
    });
    await epubRendition.display();
    $("#epub-reader-loading").hidden = true;
  } catch (error) {
    console.error(error);
    $("#epub-reader-loading").textContent = `EPUBを開けませんでした: ${error.message || error}`;
  }
}

async function openBookEbook(bookId) {
  const book = books.find(item => String(item.id) === String(bookId));
  const kind = book ? ebookKind(book) : "PDF/EPUB";
  try {
    const response = await fetch(`/api/books/${encodeURIComponent(bookId)}/open-ebook`, { method: "POST" });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "PDF/EPUBを開けませんでした");
    showToast(`${kind}をPCのビューアで開きました`);
  } catch (error) {
    showToast(error.message || "PDF/EPUBを開けませんでした");
  }
}

async function fixBookEbook(bookId) {
  const book = books.find(item => String(item.id) === String(bookId));
  try {
    const response = await fetch(`/api/books/${encodeURIComponent(bookId)}/fix-ebook`, { method: "POST" });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "PDF/EPUBの情報取得に失敗しました");
    if (result.changed && result.changed.length) {
      showToast(`${result.book.title}をPDF/EPUB情報で修正しました`);
      renderBooks();
      refreshStats();
      if (selectedBook?.id === String(bookId)) renderDetail(result.book);
    } else {
      showToast(`${result.book.title}の情報は最新です`);
    }
  } catch (error) {
    showToast(error.message || "PDF/EPUBの情報取得に失敗しました");
  }
}

async function addImage(file) {
  if (!selectedBook || !file || !file.type.startsWith("image/")) return;
  if (file.size > 12_000_000) {
    showToast("画像は12MB以下にしてください。");
    return;
  }
  try {
    const response = await fetch("/api/images", { method: "POST", headers: { "Content-Type": file.type }, body: file });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "upload failed");
    getEntry(selectedBook).attachments.push(result.url);
    queueSave();
    renderDetail(selectedBook);
    showToast("画像を追加しました");
  } catch (error) {
    showToast(error.message || "画像を追加できませんでした");
  }
}

async function loadApp() {
  try {
    const [catalogResponse, notesResponse] = await Promise.all([fetch("/api/books"), fetch("/api/notes")]);
    if (!catalogResponse.ok || !notesResponse.ok) throw new Error("Could not load library data");
    const catalog = await catalogResponse.json();
    books = catalog.books;
    notes = await notesResponse.json();
    setView("all");
    renderDailyRecommendation();
    refreshEnrichmentStatus();
    refreshTrash();
  } catch (error) {
    $("#book-grid").innerHTML = `<div class="empty-state"><strong>本棚を読み込めませんでした</strong><p>READMEの手順でアプリを起動してから、もう一度開いてください。</p></div>`;
  }
}

function renderEnrichmentStatus(status, message = "") {
  enrichmentStatus = status;
  const label = $("#enrich-status");
  const button = $("#enrich-btn");
  const remaining = status?.remaining ?? books.length;
  const retryable = (status?.notFound || 0) + (status?.errors || 0);
  if (enrichmentRunning) {
    label.textContent = message || `検索中：${status.checked} / ${status.total}冊を確認 · ${status.matched}冊で情報を取得しました`;
    label.className = "enrichment-status active";
    button.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 7h10v10H7z"/></svg><span>このバッチの後で停止</span>';
    button.disabled = false;
    return;
  }
  if (status.checked) {
    label.textContent = message || `確認済み ${status.checked} / ${status.total}冊 · 書誌一致 ${status.matched}冊 · 項目補完 ${status.enriched}冊 · Google表紙 ${status.googleCovers}点 · 未検索 ${remaining}冊 · エラー ${status.errors}`;
    label.className = `enrichment-status ${remaining ? "" : "complete"}`;
  } else {
    label.textContent = message || "Google Books・国立国会図書館サーチの情報で、空欄を補完できます。";
    label.className = "enrichment-status";
  }
  button.disabled = remaining === 0 && retryable === 0;
  button.innerHTML = remaining > 0
    ? '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.8" cy="10.8" r="6.8"/><path d="m16 16 4 4M10.8 7v7m-3.5-3.5h7"/></svg><span>本の情報を補完</span>'
    : '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 11a8 8 0 0 0-14-5L4 8m0-5v5h5M4 13a8 8 0 0 0 14 5l2-2m0 5v-5h-5"/></svg><span>未取得分を再検索</span>';
}

async function refreshEnrichmentStatus() {
  try {
    const response = await fetch("/api/enrichment/status");
    if (!response.ok) return;
    const status = await response.json();
    const changed = !catalogVersion || catalogVersion !== status.catalogVersion;
    catalogVersion = status.catalogVersion || catalogVersion;
    if (changed && !enrichmentRunning) {
      const catalogResponse = await fetch("/api/books");
      if (catalogResponse.ok) {
        books = (await catalogResponse.json()).books;
        renderBooks();
      }
    }
    renderEnrichmentStatus(status);
  } catch (_) {}
}

async function runEnrichment() {
  if (enrichmentRunning) {
    enrichmentStopRequested = true;
    $("#enrich-btn").disabled = true;
    $("#enrich-status").textContent = "実行中の検索が終わった後に停止します…";
    return;
  }
  enrichmentRunning = true;
  enrichmentStopRequested = false;
  const retryFailed = enrichmentStatus && enrichmentStatus.remaining === 0 &&
    (enrichmentStatus.notFound > 0 || enrichmentStatus.errors > 0);
  renderEnrichmentStatus(enrichmentStatus || {
    checked: 0, total: books.length, matched: 0, enriched: 0, googleCovers: 0, remaining: books.length
  });
  let firstBatch = true;
  let lastMessage = "";
  try {
    while (!enrichmentStopRequested) {
      const response = await fetch("/api/enrich", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ limit: 12, retryFailed: firstBatch && retryFailed })
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "情報の検索に失敗しました");
      firstBatch = false;
      renderEnrichmentStatus(result);
      if (result.processed === 0 || result.remaining === 0) break;
      if (result.rateLimited) {
        lastMessage = "検索元のアクセス制限に達しました。時間をおいて「未取得分を再検索」してください。";
        break;
      }
    }
    const catalogResponse = await fetch("/api/books");
    if (catalogResponse.ok) {
      books = (await catalogResponse.json()).books;
      renderBooks();
    }
  } catch (error) {
    lastMessage = error.message;
  } finally {
    enrichmentRunning = false;
    await refreshEnrichmentStatus();
    if (lastMessage) {
      $("#enrich-status").textContent = lastMessage;
      $("#enrich-status").className = "enrichment-status error";
    }
    if (enrichmentStopRequested && !lastMessage) {
      $("#enrich-status").textContent = "途中で停止しました。続きは「本の情報を補完」から再開できます。";
      $("#enrich-status").className = "enrichment-status";
    }
  }
}

const addFields = {
  title: "#add-title-input",
  author: "#add-author",
  isbn: "#add-isbn",
  publisher: "#add-publisher",
  published: "#add-published",
  pages: "#add-pages",
  language: "#add-language",
  genre: "#add-genre",
  format: "#add-format",
  readStatus: "#add-read-status",
  ownership: "#add-ownership",
  bought: "#add-bought",
  store: "#add-store",
  condition: "#add-condition",
  notes: "#add-notes"
};
let addLookup = { identity: "", cover: "", description: "", values: {} };

function addIdentity() {
  const title = $("#add-title-input").value.trim().toLocaleLowerCase();
  const isbn = $("#add-isbn").value.replace(/[^0-9Xx]/g, "").toUpperCase();
  return `${title}|${isbn}`;
}

function resetAddLookup() {
  addLookup = { identity: "", cover: "", description: "", values: {} };
}

function invalidateAddLookup() {
  if (!addLookup.identity || addLookup.identity === addIdentity()) return;
  for (const [key, value] of Object.entries(addLookup.values)) {
    if (key === "title" || key === "isbn") continue;
    const input = $(addFields[key]);
    if (input && input.value === value) input.value = "";
  }
  resetAddLookup();
  setAddResult("入力が変わったため、自動入力した書誌情報をクリアしました。必要なら「書誌情報を取得」を押してください。");
}

function setAddResult(message, isError = false) {
  const label = $("#add-result");
  label.textContent = message;
  label.classList.toggle("error", isError);
}

function setAddBusy(busy, message = "") {
  $("#add-lookup-btn").disabled = busy;
  $("#add-save").disabled = busy;
  $("#add-save").textContent = busy ? (message || "処理中…") : "＋ 本棚に追加";
}

function collectAddPayload() {
  const lookupCurrent = addLookup.identity && addLookup.identity === addIdentity();
  const payload = {
    cover: lookupCurrent ? addLookup.cover : "",
    description: lookupCurrent ? addLookup.description : "",
    lookup: $("#add-lookup").checked
  };
  for (const [key, selector] of Object.entries(addFields)) payload[key] = $(selector).value.trim();
  return payload;
}

function fillAddForm(book) {
  const filled = [];
  for (const [key, selector] of Object.entries(addFields)) {
    const input = $(selector);
    if (input.value.trim() || !book[key]) continue;
    const value = text(book[key]);
    if (input.tagName === "SELECT" && ![...input.options].some(option => option.value === value)) continue;
    input.value = value;
    filled.push(key);
  }
  return filled;
}

function openAddBook() {
  $("#add-form").reset();
  resetAddLookup();
  setAddResult("");
  setAddBusy(false);
  $("#add-backdrop").hidden = false;
  document.body.style.overflow = "hidden";
  $("#add-title-input").focus();
}

function closeAddBook() {
  $("#add-backdrop").hidden = true;
  document.body.style.overflow = "";
}

async function lookupAddBook() {
  const payload = collectAddPayload();
  if (!payload.title && !payload.isbn) {
    setAddResult("ISBNかタイトルを入力してください。", true);
    $("#add-title-input").focus();
    return;
  }
  setAddBusy(true, "検索中…");
  setAddResult("Google Books・国立国会図書館サーチで検索しています…");
  try {
    const response = await fetch("/api/lookup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "書誌情報を検索できませんでした");
    const book = result.book || {};
    const filled = fillAddForm(book);
    addLookup = {
      identity: addIdentity(),
      cover: book.cover || "",
      description: book.description || "",
      values: Object.fromEntries(filled.map(key => [key, $(addFields[key]).value]))
    };
    if (result.found) {
      const fields = { title: "タイトル", author: "著者", publisher: "出版社", published: "出版日", pages: "ページ数", language: "言語", genre: "ジャンル", isbn: "ISBN" };
      const names = filled.map(key => fields[key]).filter(Boolean);
      const coverNote = addLookup.cover ? "・表紙" : "";
      setAddResult(`書誌情報を取得しました（${result.source || "書誌データ"}）。${names.length || coverNote ? `補完：${names.join("・")}${coverNote}` : "入力内容を確認してください。"}`);
    } else {
      setAddResult(result.state?.error
        ? `検索中にエラーが発生しました：${result.state.error}`
        : "書誌情報は見つかりませんでした。入力した内容のまま追加できます。", Boolean(result.state?.error));
    }
  } catch (error) {
    setAddResult(error.message, true);
  } finally {
    setAddBusy(false);
  }
}

async function submitAddBook(event) {
  event.preventDefault();
  const payload = collectAddPayload();
  if (!payload.title && !payload.isbn) {
    setAddResult("タイトルかISBNを入力してください。", true);
    $("#add-title-input").focus();
    return;
  }
  setAddBusy(true, "追加中…");
  setAddResult(payload.lookup ? "書誌情報を確認して追加しています…" : "本棚に追加しています…");
  try {
    const response = await fetch("/api/books", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "蔵書を追加できませんでした");
    const catalogResponse = await fetch("/api/books");
    if (catalogResponse.ok) books = (await catalogResponse.json()).books;
    closeAddBook();
    activeFilter = "all";
    activeView = "all";
    $("#search").value = "";
    setView("all");
    refreshEnrichmentStatus();
    const added = books.find(book => book.id === result.book.id) || result.book;
    showToast(`「${added.title}」を本棚に追加しました`);
    renderDetail(added);
  } catch (error) {
    setAddResult(error.message, true);
    setAddBusy(false);
  }
}

$("#book-grid").addEventListener("click", event => {
  const card = event.target.closest(".book-card");
  if (card) {
    const book = books.find(item => item.id === card.dataset.id);
    if (book) renderDetail(book);
  }
});
$("#book-grid").addEventListener("keydown", event => {
  if (event.key !== "Enter" && event.key !== " ") return;
  const card = event.target.closest(".book-card");
  if (card) {
    event.preventDefault();
    const book = books.find(item => item.id === card.dataset.id);
    if (book) renderDetail(book);
  }
});
$("#modal-close").addEventListener("click", closeDetail);
$("#help-open-btn").addEventListener("click", openHelp);
$("#help-close").addEventListener("click", closeHelp);
$("#help-backdrop").addEventListener("click", event => {
  if (event.target === $("#help-backdrop")) closeHelp();
});
$("#image-preview-close").addEventListener("click", closeImagePreview);
$("#image-preview-backdrop").addEventListener("click", event => {
  if (event.target === $("#image-preview-backdrop")) closeImagePreview();
});
$("#modal-backdrop").addEventListener("click", event => {
  if (event.target === $("#modal-backdrop")) closeDetail();
});
document.addEventListener("keydown", event => {
  if (!$("#epub-reader-backdrop").hidden) {
    if (event.key === "Escape") closeEpubReader();
    else if (event.key === "ArrowLeft") epubRendition?.prev();
    else if (event.key === "ArrowRight") epubRendition?.next();
    return;
  }
  if (event.key === "Escape" && !$("#image-preview-backdrop").hidden) closeImagePreview();
  if (event.key === "Escape" && !$("#help-backdrop").hidden) closeHelp();
  if (event.key === "Escape" && !$("#modal-backdrop").hidden) closeDetail();
  if (event.key === "Escape" && !$("#github-backdrop").hidden) closeGitHubSettings();
  if (event.key === "Escape" && !$("#add-backdrop").hidden) closeAddBook();
  if (event.key === "Escape" && !$("#trash-backdrop").hidden) closeTrash();
  if (event.key === "/" && $("#modal-backdrop").hidden && $("#add-backdrop").hidden && $("#github-backdrop").hidden && $("#trash-backdrop").hidden && !["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)) {
    event.preventDefault();
    $("#search").focus();
  }
});

$$(".nav-item").forEach(button => button.addEventListener("click", () => setView(button.dataset.view)));
$$(".filters > .filter-chip").forEach(button => button.addEventListener("click", () => {
  if (button.dataset.filter == null) return;
  activeFilter = button.dataset.filter;
  activeGenre = "";
  activeView = ["owned", "paper", "digital"].includes(activeFilter) ? "owned"
    : activeFilter === "ebook" ? "ebook"
      : ["released", "Read", "Unread", "Want to Read"].includes(activeFilter) ? activeFilter
        : "all";
  const filterLabels = { all: "すべての本", owned: "所蔵中", paper: "所蔵中の紙の本", digital: "所蔵中の電子書籍", ebook: "所蔵中のPDF/EPUB", released: "手放した本", Read: "読了した本", Unread: "これから読む", "Want to Read": "読みたい本" };
  const label = filterLabels[activeFilter] || "すべての本";
  $("#crumb-label").textContent = label;
  $("#section-title").childNodes[0].textContent = label;
  $$(".nav-item").forEach(item => item.classList.toggle("active", item.dataset.view === activeView));
  $$(".filters > .filter-chip").forEach(item => item.classList.toggle("selected", item === button));
  renderBooks();
}));
$("#genre-chips").addEventListener("click", event => {
  const chip = event.target.closest(".filter-chip");
  if (!chip || !chip.dataset.genre) return;
  if (activeGenre && chip.dataset.genre.toLocaleLowerCase() === activeGenre.toLocaleLowerCase()) {
    activeGenre = "";
  } else {
    activeGenre = chip.dataset.genre;
  }
  $$("#genre-chips .filter-chip").forEach(item => item.classList.toggle("selected", item === chip));
  renderBooks();
});
$("#daily-recommendation").addEventListener("click", event => {
  if (event.target.closest("[data-daily-refresh]")) {
    advanceDailyRecommendation();
    return;
  }
  const openButton = event.target.closest("[data-daily-open]");
  if (!openButton) return;
  const book = books.find(item => String(item.id) === openButton.dataset.dailyOpen);
  if (book) renderDetail(book);
});
function isDailyKeyboardTargetEditable(target) {
  const tag = target?.tagName;
  return (tag && ["INPUT", "TEXTAREA", "SELECT"].includes(tag)) || Boolean(target?.isContentEditable);
}

document.addEventListener("keydown", event => {
  if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
  if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
  const host = $("#daily-recommendation");
  const track = host?.querySelector(".daily-track");
  if (!host || host.hidden || !track) return;
  const keyboardActive = host.matches(":hover") || host.contains(document.activeElement);
  if (!keyboardActive) return;
  if (isDailyKeyboardTargetEditable(event.target) || isDailyKeyboardTargetEditable(document.activeElement)) return;
  event.preventDefault();
  moveDailyCarousel(event.key === "ArrowLeft" ? -1 : 1);
});
$("#daily-recommendation").addEventListener("change", event => {
  const countInput = event.target.closest("[data-daily-count]");
  if (!countInput) return;
  dailyRecommendationCount = clampDailyRecommendationCount(countInput.valueAsNumber ?? countInput.value);
  saveDailyRecommendationCount(dailyRecommendationCount);
  renderDailyRecommendation();
});
document.addEventListener("keydown", event => {
  if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
  const active = document.activeElement;
  const activeTag = active?.tagName;
  if (activeTag && ["INPUT", "TEXTAREA", "SELECT"].includes(activeTag)) return;
  if (active?.isContentEditable) return;
  const key = event.key;
  if (key === "r" || key === "R" || key === "F5") {
    event.preventDefault();
    if (shouldShowDailyRecommendation()) advanceDailyRecommendation();
  }
});
$("#genre-search").addEventListener("input", () => renderGenreChips());
$("#search").addEventListener("input", () => {
  updateDailyRecommendationVisibility();
  clearTimeout(searchRenderTimer);
  searchRenderTimer = setTimeout(renderBooks, 120);
});
$("#sort-select").addEventListener("change", renderBooks);
$("#view-toggle").addEventListener("click", () => $("#book-grid").classList.toggle("list-view"));

$("#detail-content").addEventListener("input", event => {
  const editInput = event.target.closest("[data-edit-field]");
  if (editInput && bookDraft) {
    bookDraft[editInput.dataset.editField] = editInput.value;
    const confirmation = $("#edit-confirm");
    if (confirmation) confirmation.hidden = true;
    return;
  }
  if (event.target.id === "summary-input") setEntryValue("summary", event.target.value);
  if (event.target.id === "notes-input") setEntryValue("notes", event.target.value);
});
$("#detail-content").addEventListener("change", event => {
  if (event.target.id === "detail-status") {
    setEntryValue("readStatus", event.target.value);
    renderBooks();
    refreshStats();
  }
  if (event.target.id === "ownership-status") {
    setEntryValue("ownershipStatus", event.target.value);
    renderBooks();
    refreshStats();
  }
  if (event.target.id === "detail-format") {
    setEntryValue("format", event.target.value);
    renderBooks();
    refreshStats();
    renderDetail(selectedBook);
  }
  if (event.target.id === "image-upload") [...event.target.files].forEach(addImage);
});
$("#detail-content").addEventListener("click", event => {
  const previewImage = event.target.closest("[data-preview-image]");
  if (previewImage) {
    openImagePreview(previewImage.dataset.previewImage);
    return;
  }
  const readEpubButton = event.target.closest("[data-read-epub]");
  if (readEpubButton) {
    openEpubReader(readEpubButton.dataset.readEpub);
    return;
  }
  const openEbookButton = event.target.closest("[data-open-ebook]");
  if (openEbookButton) {
    openBookEbook(openEbookButton.dataset.openEbook);
    return;
  }
  const fixEbookButton = event.target.closest("[data-fix-ebook]");
  if (fixEbookButton) {
    fixBookEbook(fixEbookButton.dataset.fixEbook);
    return;
  }
  const enrichBookButton = event.target.closest("[data-enrich-book]");
  if (enrichBookButton) {
    enrichSelectedBook();
    return;
  }
  const editBookButton = event.target.closest("[data-edit-book]");
  if (editBookButton) {
    startBookEdit(selectedBook);
    return;
  }
  const cancelEditButton = event.target.closest("[data-cancel-book]");
  if (cancelEditButton) {
    cancelBookEdit();
    return;
  }
  const saveEditButton = event.target.closest("[data-save-book]");
  if (saveEditButton) {
    const confirmation = $("#edit-confirm");
    if (confirmation) confirmation.hidden = false;
    return;
  }
  const closeEditConfirmButton = event.target.closest("[data-close-edit-confirm]");
  if (closeEditConfirmButton) {
    const confirmation = $("#edit-confirm");
    if (confirmation) confirmation.hidden = true;
    return;
  }
  const confirmSaveButton = event.target.closest("[data-confirm-save-book]");
  if (confirmSaveButton) {
    saveBookEdits();
    return;
  }
  const cancelHistoryButton = event.target.closest("[data-cancel-history]");
  if (cancelHistoryButton) {
    pendingHistoryDelete = null;
    renderDetail(selectedBook);
    return;
  }
  const confirmHistoryButton = event.target.closest("[data-confirm-history]");
  if (confirmHistoryButton) {
    removeHistory(Number(confirmHistoryButton.dataset.confirmHistory));
    return;
  }
  const removeHistoryButton = event.target.closest("[data-remove-history]");
  if (removeHistoryButton) {
    pendingHistoryDelete = Number(removeHistoryButton.dataset.removeHistory);
    renderDetail(selectedBook);
    return;
  }
  const cancelDeleteButton = event.target.closest("[data-cancel-delete-book]");
  if (cancelDeleteButton) {
    pendingBookDeleteId = null;
    renderDetail(selectedBook);
    return;
  }
  const confirmDeleteButton = event.target.closest("[data-confirm-delete-book]");
  if (confirmDeleteButton) {
    deleteBook(confirmDeleteButton.dataset.confirmDeleteBook);
    return;
  }
  const deleteButton = event.target.closest("[data-delete-book]");
  if (deleteButton) {
    pendingBookDeleteId = deleteButton.dataset.deleteBook;
    renderDetail(selectedBook);
    return;
  }
  const ratingButton = event.target.closest("[data-rating]");
  if (ratingButton) {
    setEntryValue("rating", Number(ratingButton.dataset.rating));
    renderDetail(selectedBook);
    return;
  }
  const removeButton = event.target.closest("[data-remove-image]");
  if (removeButton) {
    getEntry(selectedBook).attachments.splice(Number(removeButton.dataset.removeImage), 1);
    queueSave();
    renderDetail(selectedBook);
  }
});
$("#detail-content").addEventListener("submit", event => {
  if (event.target.id !== "history-form") return;
  event.preventDefault();
  const form = new FormData(event.target);
  const date = text(form.get("date"));
  const note = text(form.get("note")).trim();
  if (!date) return showToast("日付を入力してください");
  const entry = getEntry(selectedBook);
  pendingHistoryDelete = null;
  entry.history.push({ date, note });
  entry.readStatus = "Read";
  queueSave();
  renderDetail(selectedBook);
  renderBooks();
  showToast("読書の記録を保存しました");
});
$("#detail-content").addEventListener("paste", event => {
  const item = [...(event.clipboardData?.items || [])].find(clip => clip.type.startsWith("image/"));
  if (!item) return;
  const file = item.getAsFile();
  if (file) {
    event.preventDefault();
    addImage(file);
  }
});
$("#detail-content").addEventListener("dragover", event => {
  if ([...event.dataTransfer.types].includes("Files")) event.preventDefault();
});
$("#detail-content").addEventListener("drop", event => {
  if (!event.dataTransfer.files.length) return;
  event.preventDefault();
  [...event.dataTransfer.files].filter(file => file.type.startsWith("image/")).forEach(addImage);
});

async function importEbookFiles(files) {
  if (!files.length) return;
  const button = $("#ebook-add-btn");
  const original = button.innerHTML;
  button.disabled = true;
  button.innerHTML = "<span>…</span>読み込み中";
  let added = 0;
  const errors = [];
  try {
    for (const file of files) {
      const isEpub = /\.epub$/i.test(file.name) || file.type === "application/epub+zip";
      const isPdf = /\.pdf$/i.test(file.name) || file.type === "application/pdf";
      if (!isEpub && !isPdf) {
        errors.push(`${file.name}: PDF/EPUBではありません`);
        continue;
      }
      if (file.size > 250_000_000) {
        errors.push(`${file.name}: 250MBを超えています`);
        continue;
      }
      showToast(`「${file.name}」から書誌情報を読み取っています…`);
      try {
        const response = await fetch("/api/ebooks/import", {
          method: "POST",
          headers: {
            "Content-Type": file.type || (isEpub ? "application/epub+zip" : "application/pdf"),
            "X-Ebook-Name": encodeURIComponent(file.name),
          },
          body: file,
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || "PDF/EPUBを追加できませんでした");
        books.push(result.book);
        if (result.cover) {
          notes[result.book.id] = { ...(notes[result.book.id] || {}), cover: result.cover };
        }
        added += 1;
      } catch (error) {
        errors.push(`${file.name}: ${error.message}`);
      }
    }
    if (added) {
      renderBooks();
      refreshStats();
      refreshEnrichmentStatus();
      showToast(`PDF/EPUBを${added}冊追加しました`);
    }
    if (errors.length) {
      showToast(errors[0]);
      console.error(errors);
    }
  } finally {
    button.innerHTML = original;
    button.disabled = false;
  }
}

$("#ebook-add-btn").addEventListener("click", () => $("#ebook-file-input").click());
$("#ebook-file-input").addEventListener("change", event => {
  const files = [...event.target.files];
  event.target.value = "";
  importEbookFiles(files);
});
$("#enrich-btn").addEventListener("click", runEnrichment);
$("#add-open-btn").addEventListener("click", openAddBook);
$("#section-add-btn").addEventListener("click", openAddBook);
$("#add-close").addEventListener("click", closeAddBook);
$("#add-backdrop").addEventListener("click", event => {
  if (event.target === $("#add-backdrop")) closeAddBook();
});
$("#add-lookup-btn").addEventListener("click", lookupAddBook);
$("#add-form").addEventListener("submit", submitAddBook);
$("#add-title-input").addEventListener("input", invalidateAddLookup);
$("#add-isbn").addEventListener("input", invalidateAddLookup);
$("#trash-open-btn").addEventListener("click", openTrash);
$("#trash-close").addEventListener("click", closeTrash);
$("#trash-backdrop").addEventListener("click", event => {
  if (event.target === $("#trash-backdrop")) closeTrash();
});
$("#trash-list").addEventListener("click", event => {
  const restoreButton = event.target.closest("[data-restore-trash]");
  if (restoreButton) {
    restoreTrash(restoreButton.dataset.restoreTrash);
    return;
  }
  const purgeButton = event.target.closest("[data-purge-trash]");
  if (purgeButton) purgeTrash(purgeButton.dataset.purgeTrash);
});
$("#epub-prev").addEventListener("click", () => epubRendition?.prev());
$("#epub-next").addEventListener("click", () => epubRendition?.next());
$("#epub-close").addEventListener("click", closeEpubReader);
$("#epub-reader-backdrop").addEventListener("click", event => {
  if (event.target === $("#epub-reader-backdrop")) closeEpubReader();
});
window.addEventListener("resize", () => {
  if (epubRendition) epubRendition.resize();
});
$("#github-open-btn").addEventListener("click", openGitHubSettings);
$("#github-close").addEventListener("click", closeGitHubSettings);
$("#github-backdrop").addEventListener("click", event => {
  if (event.target === $("#github-backdrop")) closeGitHubSettings();
});
$("#github-consent").addEventListener("change", updateGitHubControls);
$("#github-repo").addEventListener("input", updateGitHubControls);
$("#github-branch").addEventListener("input", updateGitHubControls);
$("#github-form").addEventListener("submit", async event => {
  event.preventDefault();
  const saveButton = $("#github-save");
  saveButton.disabled = true;
  saveButton.textContent = "保存中…";
  $("#github-result").textContent = "";
  try {
    const response = await fetch("/api/github/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        repo: $("#github-repo").value.trim(),
        branch: $("#github-branch").value.trim(),
        token: $("#github-token").value.trim()
      })
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "設定を保存できませんでした");
    githubConfigured = true;
    githubSettings = { repo: result.repo, branch: result.branch };
    $("#github-consent").checked = false;
    $("#github-token").value = "";
    $("#github-token").required = false;
    $("#github-token").placeholder = "保存済み（変更しない場合は空欄）";
    $("#github-config-state").textContent = `連携済み：${result.repo} / ${result.branch}（トークンはこのPCにのみ保存）`;
    $("#github-config-state").classList.add("configured");
    $("#github-remove").hidden = false;
    $("#github-result").textContent = "設定を保存しました。Push前に送信内容をご確認ください。";
    updateGitHubControls();
  } catch (error) {
    $("#github-result").textContent = error.message;
    $("#github-result").classList.add("error");
  } finally {
    saveButton.disabled = false;
    saveButton.textContent = "設定を保存";
  }
});
$("#github-remove").addEventListener("click", async () => {
  if (!window.confirm("保存したGitHubトークンとリポジトリ設定をこのPCから削除しますか？")) return;
  const response = await fetch("/api/github/settings", { method: "DELETE" });
  if (!response.ok) {
    showToast("連携設定を削除できませんでした");
    return;
  }
  githubConfigured = false;
  githubSettings = { repo: "", branch: "main" };
  $("#github-repo").value = "";
  $("#github-token").value = "";
  $("#github-config-state").textContent = "連携設定を削除しました。";
  $("#github-config-state").classList.remove("configured");
  $("#github-remove").hidden = true;
  $("#github-consent").checked = false;
  updateGitHubControls();
});
$("#github-push").addEventListener("click", async () => {
  if (!githubConfigured || !$("#github-consent").checked) return;
  const button = $("#github-push");
  button.disabled = true;
  button.textContent = "GitHubへ送信中…";
  $("#github-result").classList.remove("error");
  $("#github-result").textContent = "蔵書データ・Excel・PDF/EPUBをGitHubへ送信しています。PDF/EPUBの容量によっては数分かかります。";
  try {
    // Save pending note edits first so the pushed snapshot matches the screen.
    const saved = await saveNotes();
    if (!saved) throw new Error("最新の読書記録を保存できなかったため、Pushを中止しました。");
    const response = await fetch("/api/github/push", {
      method: "POST",
      headers: { "X-Book-Shelf-Token": githubPushNonce }
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "GitHubへの送信に失敗しました");
    const ebookResult = result.ebooks || result.pdfs;
    const ebookSummary = ebookResult && ebookResult.total
      ? ` · PDF/EPUB ${ebookResult.uploaded}件更新 / ${ebookResult.skipped}件は送信済み${ebookResult.release ? ` <a href="${escapeHtml(ebookResult.release)}" target="_blank" rel="noopener noreferrer">PDF/EPUB一覧 ↗</a>` : ""}`
      : "";
    $("#github-result").innerHTML = `Pushしました：<b>${escapeHtml(result.repo)} / ${escapeHtml(result.branch)}</b> · ${escapeHtml(result.commit.slice(0, 7))} · ${escapeHtml(result.excel || "Booklist_export.xlsx")}${ebookSummary}${result.url ? ` <a href="${escapeHtml(result.url)}" target="_blank" rel="noopener noreferrer">コミットを見る ↗</a>` : ""}`;
    $("#github-consent").checked = false;
    showToast("GitHubへ蔵書データ・Excel・PDF/EPUBをPushしました");
  } catch (error) {
    $("#github-result").textContent = error.message;
    $("#github-result").classList.add("error");
  } finally {
    button.textContent = "↥ リポジトリへ Push";
    updateGitHubControls();
  }
});

$("#theme-toggle")?.addEventListener("click", toggleTheme);

function syncLangToggle() {
  const button = $("#lang-toggle");
  if (!button) return;
  const isEn = I18n.getLanguage() === "en";
  button.textContent = isEn ? "日本語" : "EN";
  button.setAttribute("aria-pressed", isEn ? "true" : "false");
  button.setAttribute("aria-label", isEn ? "Switch to Japanese" : "Switch to English");
  button.title = isEn ? "日本語に切り替え" : "Switch to English";
}
$("#lang-toggle")?.addEventListener("click", () => {
  I18n.setLanguage(I18n.getLanguage() === "ja" ? "en" : "ja");
  syncLangToggle();
  renderHelpContent();
});
syncLangToggle();

$("#export-btn").addEventListener("click", async () => {
  const button = $("#export-btn");
  button.disabled = true;
  button.textContent = "準備中…";
  try {
    await saveNotes();
    const response = await fetch("/api/export", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(notes)
    });
    if (!response.ok) throw new Error("export failed");
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "Booklist_export.xlsx";
    link.click();
    URL.revokeObjectURL(url);
    showToast("Excelファイルを出力しました");
  } catch (error) {
    showToast("Excelの出力に失敗しました");
  } finally {
    button.disabled = false;
    button.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m0 0 4-4m-4 4-4-4M5 17v3h14v-3"/></svg>Excelに出力';
  }
});

loadApp();
window.setInterval(() => {
  if (document.visibilityState === "visible" && !enrichmentRunning) refreshEnrichmentStatus();
}, 15000);
