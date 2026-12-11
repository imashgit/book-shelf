/* i18n engine: translate static index.html text nodes (ja -> en) */
window.I18N_STRINGS = {
  "本棚 — My Book Shelf": "My Book Shelf",
  "本棚": "My Book Shelf",
  "すべての本": "All Books",
  "所蔵中": "Owned",
  "手放した本": "Released Books",
  "これから読む": "To Read",
  "読了した本": "Read Books",
  "読みたい本": "Want to Read",
  "ゴミ箱": "Trash",
  "読書ノート": "Reading Notes",
  "感想や気づきを残そう": "Leave notes and impressions",
  "今日も、1ページ。": "Today, one page.",
  "本との時間を、あなたらしく。": "Spend time with your books.",
  "あなたの本棚を、もっと好きに。": "Love your shelf more.",
  "ダーク": "Dark",
  "自動保存": "Auto-save",
  "蔵書を追加": "Add Book",
  "本の情報を補完": "Enrich Book Info",
  "Excelに出力": "Export to Excel",
  "ヘルプ": "Help",
  "本": "Me",
  "本棚の本": "Books on the Shelf",
  "読了率": "Read Rate",
  "PDF/EPUBを追加": "Add PDF/EPUB",
  "本を追加": "Add Book",
  "タイトル順": "Title",
  "著者順": "Author",
  "購入日が新しい順": "Newest",
  "すべて": "All",
  "紙の本": "Physical Books",
  "電子書籍": "Ebooks",
  "手放した": "Released",
  "読了": "Read",
  "未読": "Unread",
  "ライブラリの本を表示中": "Showing books in the library view",
  "ジャンルで探す": "Browse by Genre",
  "Google Books・国立国会図書館サーチの情報で、空欄を補完できます。": "Fill in missing info via Google Books / National Diet Library search.",
  "本が見つかりませんでした": "Book not found",
  "検索条件を変えて、もう一度お試しください。": "Change the search conditions and try again.",
  "小さな読書の記録を、大切に。": "Keep small reading records precious.",
  "GitHubへ蔵書データを送る": "Send book data to GitHub",
  "アプリのファイルと蔵書リスト、読書メモ、添付画像を指定したリポジトリへコミットし、PDF/EPUB本体はGitHub Releasesへ保存します。": "Commit app files, book list, reading notes, and attachment images to the specified repository; PDF/EPUB bodies are saved to GitHub Releases.",
  "送信する内容を確認してください": "Confirm what will be sent",
  "タイトル・ISBNなどの蔵書データ、感想・要約、読書記録、アップロードした画像、PDF/EPUB本体、アプリのソースコードが含まれます。個人情報を含む場合は、必ず自分だけが閲覧できる": "Includes book data (titles, ISBNs, etc.), impressions, summaries, reading records, uploaded images, PDF/EPUB bodies, and app source code. If you include personal information, make sure only you can view it.",
  "Privateリポジトリ": "Private repository",
  "を指定してください。送信は下の確認チェックを入れて「Push」を押したときだけ行われます。": "Please specify. Push is only sent after you check the confirmation.",
  "リポジトリ（owner/repository）": "Repository (owner/repository)",
  "ブランチ": "Branch",
  "Fine-grained tokenには対象リポジトリの": "The token requires access to the target repository",
  "が必要です（PDF/EPUBのReleases保存も含みます）。": "Please provide it (also includes PDF/EPUB Releases storage).",
  "GitHubでトークンを作成 ↗": "Create a token on GitHub ↗",
  "未設定": "Not set",
  "設定を保存": "Save settings",
  "連携を解除": "Disconnect",
  "上記の蔵書・読書データを": "The following book data and notes will be sent:",
  "へ送信することを確認しました。": "Please confirm that you will send it.",
  "↥ リポジトリへ Push": "Push to repository ↗",
  "ISBNかタイトルを入れて「書誌情報を取得」を押すと、著者・出版社・表紙などを自動入力できます。タイトルだけでも追加できます。": "Enter an ISBN or title and press \"Get book info\" to auto-fill author, publisher, and cover. You can also add with a title only.",
  "タイトル": "Title",
  "著者": "Author",
  "出版社": "Publisher",
  "出版日": "Publication date",
  "ページ数": "Pages",
  "言語": "Language",
  "ジャンル": "Genre",
  "形式": "Format",
  "読書状況": "Reading status",
  "読了した": "Read",
  "読みたい": "Want to Read",
  "所蔵状況": "Ownership status",
  "購入日": "Purchase date",
  "購入先": "Purchase store",
  "本の状態": "Condition",
  "メモ": "Notes",
  "追加時にGoogle Books・国立国会図書館サーチで書誌情報と表紙を自動検索する": "Automatically search Google Books / National Diet Library when adding",
  "⌕ 書誌情報を取得": "Get book info",
  "＋ 本棚に追加": "Add to shelf",
  "削除した本はここに一時保存されます。誤って削除した場合は「元に戻す」で、メモや読書履歴と一緒に復元できます。": "Deleted books are temporarily saved here. You can restore them with \"Restore\" from the detail view, together with notes and reading history.",
  "ゴミ箱は空です": "The trash is empty",
  "本の詳細画面から「この本を削除」を選ぶと、ここに移動します。": "Choose \"Delete this book\" in the detail view to move it here.",
  "統計を非表示": "Hide stats",
  "統計を表示": "Show stats",
  "閉じる": "Close",
  "ユーザー": "User",
  "言語切替": "Language",
  "ダークモードに切り替え": "Switch to dark mode",
  "ライトモードに切り替え": "Switch to light mode",
};


(function () {
  const STRINGS = window.I18N_STRINGS || {};
  let currentLanguage = "ja";
  const originals = new WeakMap();
  try {
    const saved = localStorage.getItem("book-shelf:lang");
    if (saved === "en") currentLanguage = "en";
    else if (saved === "ja") currentLanguage = "ja";
    else if (navigator.language && navigator.language.toLowerCase().startsWith("en")) currentLanguage = "en";
  } catch (_) {}
  function textNodes(root) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    return nodes;
  }
  const attrOriginals = new WeakMap();
  function translateAttrs() {
    const attrs = ["aria-label", "title", "placeholder"];
    const els = document.querySelectorAll("[aria-label],[title],[placeholder]");
    els.forEach(el => {
      let store = attrOriginals.get(el);
      if (!store) { store = {}; attrOriginals.set(el, store); }
      attrs.forEach(attr => {
        if (!el.hasAttribute(attr)) return;
        const val = el.getAttribute(attr);
        if (!(attr in store)) {
          if (Object.prototype.hasOwnProperty.call(STRINGS, val)) store[attr] = val;
          else return;
        }
        let jaVal = store[attr];
        const enVal = STRINGS[jaVal];
        if (val !== jaVal && Object.prototype.hasOwnProperty.call(STRINGS, val)) {
          store[attr] = val;
          jaVal = val;
        } else if (val !== jaVal && val !== enVal) {
          delete store[attr];
          if (Object.prototype.hasOwnProperty.call(STRINGS, val)) { store[attr] = val; jaVal = val; }
          else return;
        }
        if (currentLanguage === "en" && Object.prototype.hasOwnProperty.call(STRINGS, jaVal)) {
          el.setAttribute(attr, STRINGS[jaVal]);
        } else {
          el.setAttribute(attr, jaVal);
        }
      });
    });
  }
  function applyI18n() {
    const nodes = textNodes(document.body);
    nodes.forEach(node => {
      const raw = node.nodeValue || "";
      const text = raw.trim();
      if (originals.has(node)) {
        const orig = originals.get(node);
        let jaText = (orig || "").trim();
        const enVal = STRINGS[jaText];
        // If app manually changed the node to a different known JA key, refresh original
        if (text !== jaText && Object.prototype.hasOwnProperty.call(STRINGS, text)) {
          originals.set(node, raw);
          jaText = text;
        } else if (text !== jaText && text !== enVal) {
          // Unknown dynamic text; drop stale mapping
          originals.delete(node);
          if (Object.prototype.hasOwnProperty.call(STRINGS, text)) {
            originals.set(node, raw);
            jaText = text;
          } else {
            return;
          }
        }
        const currentOrig = originals.get(node) || raw;
        if (currentLanguage === "en" && Object.prototype.hasOwnProperty.call(STRINGS, jaText)) {
          node.nodeValue = currentOrig.replace(jaText, STRINGS[jaText]);
        } else {
          node.nodeValue = currentOrig;
        }
        return;
      }
      if (Object.prototype.hasOwnProperty.call(STRINGS, text)) {
        originals.set(node, raw);
        if (currentLanguage === "en") node.nodeValue = raw.replace(text, STRINGS[text]);
      }
    });
    translateAttrs();
  }
  function setLanguage(lang) {
    if (lang !== "ja" && lang !== "en") return;
    if (currentLanguage === lang) return;
    currentLanguage = lang;
    try { localStorage.setItem("book-shelf:lang", lang); } catch (_) {}
    applyI18n();
  }
  function getLanguage() { return currentLanguage; }
  window.I18n = { setLanguage: setLanguage, getLanguage: getLanguage, applyI18n: applyI18n };
  try {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", () => { try { applyI18n(); } catch (_) {} });
    } else {
      applyI18n();
    }
  } catch (_) {}
})();
