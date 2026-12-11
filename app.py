from __future__ import annotations

import json
import mimetypes
import os
import base64
import difflib
import hashlib
import html
import io
import posixpath
import re
import secrets
import shutil
import stat
import subprocess
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse
from xml.sax.saxutils import escape
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
UPLOADS = DATA / "uploads"
PDF_DIR = DATA / "pdfs"
EPUB_DIR = DATA / "epubs"
EBOOK_FORMATS = {
    "pdf": {"extension": ".pdf", "mime": "application/pdf", "label": "PDF", "directory": PDF_DIR},
    "epub": {"extension": ".epub", "mime": "application/epub+zip", "label": "EPUB", "directory": EPUB_DIR},
}
EBOOK_RELEASE_TAG = "book-shelf-pdfs"
EBOOK_RELEASE_NAME = "Book Shelf PDF/EPUB Library"
EBOOK_RELEASE_BODY = "Book Shelf アプリで取り込んだPDF/EPUB本体のバックアップです。"
NOTES_FILE = DATA / "notes.json"
GITHUB_FILE = DATA / "github.json"
ENRICHMENT_FILE = DATA / "enrichment.json"
TRASH_FILE = DATA / "trash.json"
PUSH_NONCE = secrets.token_urlsafe(32)
ENRICHMENT_LOCK = threading.Lock()
ATTEMPTS_LOCK = threading.Lock()
CATALOG_LOCK = threading.Lock()
NOTES_LOCK = threading.Lock()
TRASH_LOCK = threading.Lock()
GOOGLE_RATE_LOCK = threading.Lock()
GITHUB_PUSH_LOCK = threading.Lock()
GOOGLE_PAUSED_UNTIL = 0
GOOGLE_FEED_URL = "https://www.google.com/books/feeds/volumes"
GOOGLE_FEED_NAMESPACES = {
    "atom": "http://www.w3.org/2005/Atom",
    "dc": "http://purl.org/dc/terms",
}
ENRICHMENT_HEADERS = [
    "Book Description", "Cover Image URL", "Google Books URL",
    "NDL Search URL", "Information Source",
]

# Fields that a single-book "search and complete" may fill in.
# Only empty fields are written, so existing user data is never overwritten.
ENRICH_MERGE_FIELDS = (
    ("title", "Title"),
    ("author", "Author"),
    ("genre", "Genre"),
    ("pages", "Length"),
    ("language", "Language"),
    ("publisher", "Publisher"),
    ("published", "Publication Year/Month/Day"),
    ("isbn", "ISBN"),
    ("description", "Book Description"),
    ("cover", "Cover Image URL"),
    ("googleBooksUrl", "Google Books URL"),
    ("ndlUrl", "NDL Search URL"),
)


NOTES_BACKUP_DIR = DATA / "notes-backups"
NOTES_BACKUP_LIMIT = 100

CATALOG_BACKUP_DIR = DATA / "catalog-backups"
CATALOG_BACKUP_LIMIT = 30


class NotesConflictError(Exception):
    pass


def notes_entry_active(value):
    if not isinstance(value, dict):
        return False
    for key in (
        "history", "attachments", "cover", "readStatus", "ownershipStatus",
        "format", "rating", "memo", "review", "interest", "condition", "sold",
    ):
        item = value.get(key)
        if item not in (None, "", [], {}, 0, False):
            return True
    return False


def backup_notes_file():
    if not NOTES_FILE.exists():
        return
    try:
        NOTES_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        destination = NOTES_BACKUP_DIR / f"notes-{stamp}.json"
        destination.write_bytes(NOTES_FILE.read_bytes())
        os.chmod(destination, stat.S_IRUSR | stat.S_IWUSR)
        for old in sorted(NOTES_BACKUP_DIR.glob("notes-*.json"))[:-NOTES_BACKUP_LIMIT]:
            old.unlink(missing_ok=True)
    except OSError:
        pass


def write_notes(notes):
    backup_notes_file()
    save_private_json(NOTES_FILE, notes)


def read_notes():
    if not NOTES_FILE.exists():
        return {}
    try:
        return json.loads(NOTES_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def read_trash():
    if not TRASH_FILE.exists():
        return {"items": []}
    try:
        value = json.loads(TRASH_FILE.read_text(encoding="utf-8"))
        if not isinstance(value, dict) or not isinstance(value.get("items"), list):
            return {"items": []}
        return value
    except (json.JSONDecodeError, OSError):
        return {"items": []}


class GitHubError(Exception):
    def __init__(self, message, status=400, detail=""):
        super().__init__(message)
        self.status = status
        self.detail = detail


def read_github_settings():
    if not GITHUB_FILE.exists():
        return {}
    try:
        settings = json.loads(GITHUB_FILE.read_text(encoding="utf-8"))
        return settings if isinstance(settings, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def github_request(token, method, path, payload=None):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        "https://api.github.com" + path,
        data=body,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "Book-Shelf-Local-App",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            content = response.read()
            return json.loads(content) if content else {}
    except urllib.error.HTTPError as error:
        try:
            payload = json.loads(error.read())
            detail = payload.get("message", "GitHub API error")
        except (json.JSONDecodeError, AttributeError, ValueError):
            detail = "GitHub API error"
        messages = {
            401: "GitHubトークンが無効か、期限切れです。トークンを再発行して設定し直してください。",
            403: "GitHubへの書き込み権限がありません。対象リポジトリの Contents: Read and write を確認してください。",
            404: "リポジトリまたはブランチが見つかりません。リポジトリ名とアクセス権を確認してください。",
        }
        message = messages.get(error.code)
        if message is None:
            message = f"GitHub APIエラー ({error.code}): {detail}"
        elif detail and detail.lower() not in message.lower():
            message = f"{message}（GitHub: {detail}）"
        raise GitHubError(message, error.code, detail=detail) from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise GitHubError(f"GitHubに接続できませんでした: {error}", 502) from error


def ebook_info_for_book(book):
    """Return kind/path/mime metadata for a locally stored PDF or EPUB."""
    if not isinstance(book, dict):
        return None
    for kind, spec in EBOOK_FORMATS.items():
        value = str(book.get(kind) or "").strip()
        if not value:
            continue
        try:
            path = (ROOT / value).resolve()
            root = spec["directory"].resolve()
        except OSError:
            continue
        if path.is_relative_to(root):
            return {"kind": kind, "path": path, **spec}
    return None


def ebook_path_for_book(book):
    """Return the local PDF/EPUB for a book, only if it lives inside the app."""
    info = ebook_info_for_book(book)
    return info["path"] if info else None


def ebook_kind_for_book(book):
    info = ebook_info_for_book(book)
    return info["kind"] if info else ""


def ebook_asset_name(book):
    info = ebook_info_for_book(book)
    suffix = info["extension"] if info else ".pdf"
    return f"book-{book.get('id', '')}{suffix}"


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ebook_manifest_data():
    catalog = read_catalog()
    items = []
    for book in catalog.get("books", []):
        info = ebook_info_for_book(book)
        if info is None or not info["path"].is_file():
            continue
        path = info["path"]
        items.append({
            "bookId": str(book.get("id", "")),
            "title": book.get("title", ""),
            "kind": info["kind"],
            "file": path.name,
            "path": path.relative_to(ROOT).as_posix(),
            "asset": ebook_asset_name(book),
            "mime": info["mime"],
            "size": path.stat().st_size,
            "sha256": sha256_file(path),
        })
    return {"releaseTag": EBOOK_RELEASE_TAG, "items": items}


def ebook_manifest_bytes():
    return (json.dumps(ebook_manifest_data(), ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def open_book_ebook(book_id):
    book_id = str(book_id)
    with CATALOG_LOCK:
        catalog = read_catalog()
        book = next((item for item in catalog.get("books", []) if str(item.get("id")) == book_id), None)
    if book is None:
        raise ValueError("本が見つかりません。")
    info = ebook_info_for_book(book)
    if info is None or not info["path"].is_file():
        raise ValueError("この本にはPDF/EPUBが保存されていません。")
    kind = info["kind"]
    path = info["path"]
    if kind == "pdf":
        candidates = ["papers", "evince", "okular", "xdg-open"]
    else:
        candidates = ["foliate", "ebook-viewer", "calibre-ebook-viewer", "okular"]
    command = None
    for candidate in candidates:
        executable = shutil.which(candidate)
        if executable:
            command = [executable, str(path)]
            break
    if command is None:
        if kind == "epub":
            raise ValueError("EPUBを開けるPCのビューアが見つかりません。アプリ内の「EPUBを読む」を使ってください。")
        raise ValueError("PDFを開くアプリ（xdg-open / gio）が見つかりません。")
    subprocess.Popen(
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    return {"opened": True, "file": path.name, "kind": kind}


def github_upload_asset(token, upload_url, name, content, content_type="application/pdf"):
    url = upload_url + "?name=" + urllib.parse.quote(name)
    request = urllib.request.Request(
        url,
        data=content,
        method="POST",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "Book-Shelf-Local-App",
            "Content-Type": content_type,
            "Content-Length": str(len(content)),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=900) as response:
            payload = response.read()
            return json.loads(payload) if payload else {}
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read()).get("message", "GitHub API error")
        except (json.JSONDecodeError, AttributeError, ValueError):
            detail = "GitHub API error"
        raise GitHubError(f"PDF/EPUBをGitHub Releasesへ送信できませんでした（{error.code}）: {detail}", error.code) from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise GitHubError(f"PDF/EPUBをGitHub Releasesへ送信できませんでした: {error}", 502) from error


def github_ebook_release(token, repo_path):
    try:
        release = github_request(token, "GET", repo_path + "/releases/tags/" + urllib.parse.quote(EBOOK_RELEASE_TAG))
    except GitHubError as error:
        if error.status != 404:
            raise
        return github_request(token, "POST", repo_path + "/releases", {
            "tag_name": EBOOK_RELEASE_TAG,
            "name": EBOOK_RELEASE_NAME,
            "body": EBOOK_RELEASE_BODY,
        })
    if release.get("name") != EBOOK_RELEASE_NAME:
        release = github_request(token, "PATCH", repo_path + "/releases/" + urllib.parse.quote(str(release.get("id", ""))), {
            "name": EBOOK_RELEASE_NAME,
            "body": EBOOK_RELEASE_BODY,
        })
    return release


def sync_ebook_release(token, repo_path):
    """Upload book PDFs and EPUBs as release assets (repo blobs are capped at 100 MB)."""
    manifest = ebook_manifest_data()
    items = manifest["items"]
    if not items:
        return {"total": 0, "uploaded": 0, "skipped": 0, "release": ""}
    release = github_ebook_release(token, repo_path)
    assets = {asset.get("name"): asset for asset in release.get("assets", [])}
    upload_url = str(release.get("upload_url", "")).split("{", 1)[0]
    if not upload_url:
        raise GitHubError("GitHub Releasesのアップロード先を取得できませんでした。", 502)
    uploaded = 0
    skipped = 0
    for item in items:
        path = ROOT / item["path"]
        content = path.read_bytes()
        digest = "sha256:" + hashlib.sha256(content).hexdigest()
        asset = assets.get(item["asset"])
        same_digest = asset and asset.get("digest") == digest
        same_size = asset and not asset.get("digest") and int(asset.get("size") or -1) == len(content)
        if same_digest or same_size:
            skipped += 1
            continue
        if asset:
            github_request(
                token,
                "DELETE",
                repo_path + "/releases/assets/" + urllib.parse.quote(str(asset.get("id", ""))),
            )
        uploaded_asset = github_upload_asset(token, upload_url, item["asset"], content, item.get("mime", "application/pdf"))
        assets[item["asset"]] = uploaded_asset
        uploaded += 1
    return {
        "total": len(items),
        "uploaded": uploaded,
        "skipped": skipped,
        "release": release.get("html_url", ""),
    }


def github_files():
    files = [
        "README.md",
        "app.py",
        "index.html",
        "start.sh",
        "launch.sh",
        "install-desktop.sh",
        "static/app.js",
        "static/style.css",
        "static/icon.svg",
        "static/library-background.svg",
        "static/vendor/epub.min.js",
        "static/vendor/jszip.min.js",
        "data/catalog.json",
        "data/enrichment.json",
    ]
    file_data = {}
    for relative in files:
        path = ROOT / relative
        if path.is_file():
            file_data[relative] = path.read_bytes()
    # Snapshot the catalog and notes together so the pushed JSON and the
    # generated Excel file describe the same library state.
    with CATALOG_LOCK, NOTES_LOCK:
        catalog_bytes = (DATA / "catalog.json").read_bytes()
        catalog = json.loads(catalog_bytes)
        notes_bytes = NOTES_FILE.read_bytes() if NOTES_FILE.exists() else b"{}\n"
        notes = read_notes()
    file_data["data/catalog.json"] = catalog_bytes
    file_data["data/notes.json"] = notes_bytes
    file_data["Booklist_export.xlsx"] = build_xlsx(notes, catalog)
    if UPLOADS.exists():
        for path in sorted(UPLOADS.rglob("*")):
            if path.is_file():
                file_data[path.relative_to(ROOT).as_posix()] = path.read_bytes()
    # PDFs and EPUBs are backed up as GitHub Release assets, not repository
    # blobs, so large technical books do not hit the 100 MB per-blob limit.
    if PDF_DIR.exists() or EPUB_DIR.exists():
        manifest = ebook_manifest_bytes()
        file_data["data/ebooks/manifest.json"] = manifest
        # Keep the legacy path in sync for older checkouts of this app.
        file_data["data/pdfs/manifest.json"] = manifest
    total = sum(len(content) for content in file_data.values())
    if total > 40_000_000:
        raise GitHubError("送信するファイルの合計が40MBを超えています。画像を減らしてから再試行してください。", 413)
    if any(len(content) > 20_000_000 for content in file_data.values()):
        raise GitHubError("20MBを超えるファイルはGitHub APIで送れません。大きな添付画像を小さくしてください。", 413)
    return file_data


class GoogleBooksPage(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = {}
        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta":
            key = attrs.get("property") or attrs.get("name")
            if key and attrs.get("content"):
                self.meta[key.lower()] = attrs["content"]
        elif tag == "tr" and "metadata_row" in attrs.get("class", ""):
            self.row = []
        elif tag == "td" and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag == "td" and self.cell is not None:
            self.row.append(" ".join(" ".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if len(self.row) >= 2:
                self.rows.append((self.row[0], self.row[1]))
            self.row = None
            self.cell = None


def clean_isbn(value):
    return re.sub(r"[^0-9Xx]", "", str(value or "")).upper()


def valid_isbn(value):
    digits = clean_isbn(value)
    if len(digits) == 10:
        total = 0
        for index, char in enumerate(digits):
            if char == "X":
                if index != 9:
                    return False
                digit = 10
            elif char.isdigit():
                digit = int(char)
            else:
                return False
            total += (10 - index) * digit
        return total % 11 == 0
    if len(digits) == 13:
        if not digits.startswith(("978", "979")):
            return False
        total = sum(
            (1 if index % 2 == 0 else 3) * int(char)
            for index, char in enumerate(digits)
        )
        return total % 10 == 0
    return False


def isbn10_to_13(value):
    digits = clean_isbn(value)
    if len(digits) != 10:
        return ""
    core = "978" + digits[:9]
    total = sum((1 if index % 2 == 0 else 3) * int(digit) for index, digit in enumerate(core))
    return core + str((10 - total % 10) % 10)


def isbn13_to_10(value):
    digits = clean_isbn(value)
    if len(digits) != 13 or not digits.startswith("978"):
        return ""
    core = digits[3:12]
    total = sum((10 - index) * int(digit) for index, digit in enumerate(core))
    check = (11 - total % 11) % 11
    return core + ("X" if check == 10 else str(check))


def isbn_variants(value):
    digits = clean_isbn(value)
    if not valid_isbn(digits):
        return []
    if len(digits) == 10:
        variants = [digits, isbn10_to_13(digits)]
    else:
        variants = [digits, isbn13_to_10(digits)]
    return [item for item in dict.fromkeys(variants) if item]


def isbn_matches(left, right):
    return bool(set(isbn_variants(left)) & set(isbn_variants(right)))


def normalized(value):
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    # Match hiragana/katakana and small kana variants when comparing titles.
    value = value.translate({code: code + 0x60 for code in range(0x3041, 0x3097)})
    value = value.replace("ヵ", "カ").replace("ヶ", "ケ")
    return "".join(char for char in value if char.isalnum())


def similarity(left, right):
    left_norm, right_norm = normalized(left), normalized(right)
    if not left_norm or not right_norm:
        return 0
    score = difflib.SequenceMatcher(None, left_norm, right_norm).ratio()
    if left_norm in right_norm or right_norm in left_norm:
        score = max(score, min(len(left_norm), len(right_norm)) / max(len(left_norm), len(right_norm)))
    return score


TITLE_EDITION_SUFFIXES = (
    "kindle版", "kindle", "電子書籍版", "電子書籍", "オンデマンド版",
    "文庫版", "新書版", "単行本", "大型本", "ハードカバー", "ペーパーバック",
    "新装版", "改訂版", "増補版", "完全版", "愛蔵版",
)
TITLE_TRAILING_GROUP = re.compile(r"\s*[\(（\[【〈《][^\)）\]】〉》]*[\)）\]】〉》]\s*$")
AUTHOR_ROLE = re.compile(
    r"[\(（\[【]?\s*(?:監訳|翻訳|監修|編集|著|編|訳|author|editor|translator|ed\.?|trans\.?)\s*[\)）\]】]?",
    re.IGNORECASE,
)


def title_variants(value):
    """Return useful title search keys, from the full title down to its main part."""
    title = " ".join(str(value or "").split())
    if not title:
        return []
    variants = [title]
    stripped = re.sub(r"^\s*[\[（(【][^\]）)】]{1,40}[\]）)】]\s*", "", title).strip()
    if stripped and stripped != title:
        variants.append(stripped)
    for suffix in TITLE_EDITION_SUFFIXES:
        cleaned = re.sub(r"[\s　]*" + re.escape(suffix) + r"\s*$", "", title, flags=re.IGNORECASE).strip()
        if cleaned and cleaned != title:
            variants.append(cleaned)
    for separator in (":", "：", "―", "—", "〈", "《", "[", "【", "(", "（"):
        if separator in title:
            head = title.split(separator, 1)[0].strip()
            if len(head) >= 2:
                variants.append(head)
    cleaned = TITLE_TRAILING_GROUP.sub("", title).strip()
    if cleaned and cleaned != title:
        variants.append(cleaned)
    return list(dict.fromkeys(variant for variant in variants if variant))


def author_variants(value):
    text = " ".join(str(value or "").split())
    if not text:
        return []
    cleaned = AUTHOR_ROLE.sub("", text)
    # Drop an unclosed trailing role marker such as "(翻訳" or "(翻".
    cleaned = re.sub(r"[\(（\[【][^\)）\]】]*$", "", cleaned).strip()
    cleaned = re.sub(
        r"[\(（\[【]\s*(?:著|編|訳|監修|監訳|編集|翻訳|author|editor|translator|ed\.?|trans\.?)[^\)）\]】]*$",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,，、;/")
    parts = [part.strip() for part in re.split(r"[,，、;/]", cleaned) if len(part.strip()) >= 2]
    variants = parts + [cleaned or text]
    compact = re.sub(r"\s+", "", cleaned)
    if compact and compact != cleaned:
        variants.append(compact)
    return list(dict.fromkeys(variant for variant in variants if variant))


def publisher_variants(value):
    text = " ".join(str(value or "").split())
    if not text:
        return []
    cleaned = TITLE_TRAILING_GROUP.sub("", text).strip()
    variants = [cleaned or text]
    compact = re.sub(r"\s+", "", cleaned)
    if compact and compact != cleaned:
        variants.append(compact)
    return list(dict.fromkeys(variant for variant in variants if variant))


def match_meta(book, candidate):
    full_title_score = similarity(book.get("title", ""), candidate.get("title", ""))
    title_score = full_title_score
    author_score = max(
        (similarity(variant, candidate.get("author", "")) for variant in author_variants(book.get("author", ""))),
        default=0,
    )
    publisher_score = max(
        (similarity(variant, candidate.get("publisher", "")) for variant in publisher_variants(book.get("publisher", ""))),
        default=0,
    )
    matched_isbn = isbn_matches(book.get("isbn", ""), candidate.get("isbn", ""))
    # A main-title variant (before a subtitle/series marker) can still identify the
    # book, but only when the author or publisher also supports the match.
    variant_score = max(
        (similarity(variant, candidate.get("title", "")) for variant in title_variants(book.get("title", ""))),
        default=0,
    )
    if variant_score > title_score and variant_score >= 0.55 and (
        author_score >= 0.35 or publisher_score >= 0.35
    ):
        title_score = variant_score
    return {
        "score": title_score + author_score * 0.45 + publisher_score * 0.2 + (2.0 if matched_isbn else 0.0),
        "title": title_score,
        "author": author_score,
        "publisher": publisher_score,
        "isbn": matched_isbn,
    }


def match_acceptable(meta, book):
    if meta["isbn"]:
        return True
    if not normalized(book.get("title", "")):
        return (meta["author"] >= 0.45 and meta["publisher"] >= 0.3) or meta["author"] >= 0.7
    has_author = bool(normalized(book.get("author", "")))
    has_publisher = bool(normalized(book.get("publisher", "")))
    corroborated = meta["author"] >= 0.35 or meta["publisher"] >= 0.35
    if meta["title"] >= 0.72:
        return True
    if meta["title"] >= 0.5 and corroborated:
        return True
    if meta["title"] >= 0.32 and not has_author and not has_publisher:
        return True
    if meta["title"] >= 0.32 and corroborated:
        return True
    return False


def match_strong(meta):
    return meta["isbn"] or meta["title"] >= 0.9 or (
        meta["title"] >= 0.72 and (meta["author"] >= 0.35 or meta["publisher"] >= 0.35)
    )


def escape_query(value):
    return re.sub(r'["\\]', " ", str(value or "")).strip()


def extract_google_isbns(value):
    return list(dict.fromkeys(
        clean_isbn(found)
        for found in re.findall(
            r"(?:97[89][\dXx -]{10,}|(?<!\d)\d{9}[\dXx](?!\d))", str(value or "")
        )
        if valid_isbn(found)
    ))


def google_books_page(isbn, expected_title=""):
    global GOOGLE_PAUSED_UNTIL
    variants = isbn_variants(isbn)
    if not variants:
        return {}
    digits = variants[0]
    with GOOGLE_RATE_LOCK:
        if time.time() < GOOGLE_PAUSED_UNTIL:
            raise RuntimeError("Google Books access is paused briefly after a rate limit")
    url = f"https://books.google.com/books?vid=ISBN{urllib.parse.quote(digits)}&hl=ja"
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 BookShelf/1.0",
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=16) as response:
            document = response.read(2_000_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        if error.code == 429:
            with GOOGLE_RATE_LOCK:
                GOOGLE_PAUSED_UNTIL = time.time() + 300
            raise RuntimeError("Google Books access is rate-limited (429)") from error
        if error.code == 404:
            return {}
        raise
    parser = GoogleBooksPage()
    parser.feed(document)
    fields = {}
    for label, value in parser.rows:
        label = label.strip().rstrip(":：")
        if label and value:
            fields[label] = value
    found_isbns = extract_google_isbns(fields.get("ISBN", ""))
    page_title = parser.meta.get("og:title", "")
    candidate_title = page_title or fields.get("書籍名", "")
    if not (set(variants) & set(found_isbns)) and (
        not expected_title or similarity(expected_title, candidate_title) < 0.35
    ):
        return {}
    publisher = fields.get("出版社", "")
    published = ""
    year = re.search(r"\b(1[5-9]\d{2}|20\d{2})\b", publisher)
    if year:
        published = year.group(1)
        publisher = re.sub(r"[,， ]*\b" + re.escape(published) + r"\b.*$", "", publisher).strip(" ,，")
    page_value = fields.get("ページ数", "")
    page_count = re.search(r"\d[\d,]*", page_value)
    genre = next((fields[key] for key in ("ジャンル", "主題", "分類", "カテゴリ") if fields.get(key)), "")
    return {
        "title": candidate_title,
        "author": fields.get("著者") or fields.get("作者") or fields.get("Author", ""),
        "publisher": publisher,
        "published": published,
        "pages": page_count.group(0).replace(",", "") if page_count else "",
        "isbn": next((value for value in found_isbns if len(value) == 13), found_isbns[0] if found_isbns else ""),
        "description": parser.meta.get("description", ""),
        "genre": genre,
        "cover": parser.meta.get("og:image", "").replace("&amp;", "&"),
        "url": parser.meta.get("og:url", url).replace("&amp;", "&"),
        "source": "Google Books",
    }


def google_feed_queries(book, thorough=True):
    """Build Google Books search queries from every field the user has entered."""
    queries = []
    isbns = isbn_variants(book.get("isbn", ""))
    titles = title_variants(book.get("title", ""))
    main_title = titles[1] if len(titles) > 1 else (titles[0] if titles else "")
    authors = author_variants(book.get("author", ""))
    publishers = publisher_variants(book.get("publisher", ""))
    for isbn in isbns[:2]:
        queries.append(f"isbn:{isbn}")
    if main_title and authors:
        queries.append(f'intitle:"{escape_query(main_title)}" inauthor:"{escape_query(authors[0])}"')
    if main_title and publishers:
        queries.append(f'intitle:"{escape_query(main_title)}" inpublisher:"{escape_query(publishers[0])}"')
    if main_title:
        queries.append(f'intitle:"{escape_query(main_title)}"')
    if titles and titles[0] != main_title:
        queries.append(f'intitle:"{escape_query(titles[0])}"')
    if authors and publishers:
        queries.append(f'inauthor:"{escape_query(authors[0])}" inpublisher:"{escape_query(publishers[0])}"')
    elif authors:
        queries.append(f'inauthor:"{escape_query(authors[0])}"')
    return list(dict.fromkeys(queries))[:6 if thorough else 4]


def google_feed_entries(query):
    global GOOGLE_PAUSED_UNTIL
    with GOOGLE_RATE_LOCK:
        if time.time() < GOOGLE_PAUSED_UNTIL:
            raise RuntimeError("Google Books access is paused briefly after a rate limit")
    params = urllib.parse.urlencode({"q": query, "max-results": "5"})
    url = GOOGLE_FEED_URL + "?" + params
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 BookShelf/1.0",
            "Accept": "application/atom+xml,application/xml,text/xml",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=16) as response:
            document = response.read(2_000_000)
    except urllib.error.HTTPError as error:
        if error.code == 429:
            with GOOGLE_RATE_LOCK:
                GOOGLE_PAUSED_UNTIL = time.time() + 300
            raise RuntimeError("Google Books access is rate-limited (429)") from error
        if error.code in {400, 404}:
            return []
        raise
    try:
        root = ET.fromstring(document)
    except ET.ParseError:
        return []
    return root.findall("atom:entry", GOOGLE_FEED_NAMESPACES)


def google_feed_record(entry):
    def text(tag):
        return (entry.findtext(tag, default="", namespaces=GOOGLE_FEED_NAMESPACES) or "").strip()

    title = text("dc:title") or text("atom:title")
    authors = [
        (node.text or "").strip()
        for node in entry.findall("dc:creator", GOOGLE_FEED_NAMESPACES)
        if (node.text or "").strip()
    ]
    identifiers = [
        (node.text or "").strip()
        for node in entry.findall("dc:identifier", GOOGLE_FEED_NAMESPACES)
        if (node.text or "").strip()
    ]
    isbns = [
        clean_isbn(item.split(":", 1)[1])
        for item in identifiers
        if item.upper().startswith("ISBN:")
    ]
    isbns = [item for item in dict.fromkeys(isbns) if valid_isbn(item)]
    isbn = next((item for item in isbns if len(item) == 13), isbns[0] if isbns else "")
    volume_id = next(
        (item for item in identifiers
         if not item.upper().startswith("ISBN:") and not item.upper().startswith("PKEY:")),
        "",
    )
    cover = ""
    url = ""
    for link in entry.findall("atom:link", GOOGLE_FEED_NAMESPACES):
        rel = link.attrib.get("rel", "")
        href = link.attrib.get("href", "")
        if not href:
            continue
        if rel.endswith("/thumbnail") and not cover:
            cover = href.replace("http://", "https://", 1)
            cover = cover.replace("zoom=5", "zoom=1").replace("&edge=curl", "")
        if (rel.endswith("/info") or rel == "alternate") and not url:
            url = href.replace("http://", "https://", 1)
    if not cover and volume_id:
        cover = (
            "https://books.google.com/books/content?id="
            + urllib.parse.quote(volume_id)
            + "&printsec=frontcover&img=1&zoom=1"
        )
    pages = ""
    for value in (node.text or "" for node in entry.findall("dc:format", GOOGLE_FEED_NAMESPACES)):
        match = re.search(r"(\d[\d,]*)\s*pages?", value, re.IGNORECASE)
        if match:
            pages = match.group(1).replace(",", "")
            break
    language = text("dc:language")
    language = {
        "ja": "日本語", "jpn": "日本語", "en": "英語", "eng": "英語",
        "zh": "中国語", "chi": "中国語", "ko": "韓国語", "kor": "韓国語",
    }.get(language.lower(), language)
    return {
        "title": title,
        "author": "、".join(dict.fromkeys(authors)),
        "publisher": text("dc:publisher"),
        "published": text("dc:date"),
        "pages": pages,
        "isbn": isbn,
        "language": language,
        "description": text("dc:description"),
        "cover": cover,
        "url": url,
        "source": "Google Books",
    }


def google_books_search(book, thorough=True):
    """Search Google Books by ISBN, title, author and publisher, then pick the best match."""
    best = {}
    best_meta = None
    seen = set()
    for query in google_feed_queries(book, thorough=thorough):
        for entry in google_feed_entries(query):
            candidate = google_feed_record(entry)
            if not candidate.get("title"):
                continue
            key = candidate.get("isbn") or candidate.get("url") or normalized(candidate.get("title"))
            if key in seen:
                continue
            seen.add(key)
            meta = match_meta(book, candidate)
            if not match_acceptable(meta, book):
                continue
            if best_meta is None or meta["score"] > best_meta["score"]:
                best, best_meta = candidate, meta
        if best and match_strong(best_meta):
            break
    return best


def ndl_record(record_data):
    if record_data is None or not record_data.text:
        return {}
    try:
        record = ET.fromstring(record_data.text)
    except ET.ParseError:
        return {}
    material = next(
        (node for node in record.iter()
         if node.tag.endswith("BibResource") and "#material" in node.attrib.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about", "")),
        record,
    )

    def values(local):
        return [
            (node.text or "").strip()
            for node in material.iter()
            if node.tag.rsplit("}", 1)[-1] == local and (node.text or "").strip()
        ]

    title = next(iter(values("title")), "")
    authors = []
    for node in material.iter():
        if node.tag.startswith("{http://purl.org/dc/terms/}creator"):
            for child in node.iter():
                if child.tag.endswith("name") and (child.text or "").strip():
                    author = child.text.strip()
                    author = re.sub(r",\s*(?:1[5-9]\d{2}|20\d{2})-?$", "", author)
                    authors.append(author)
    # dc:creator entries carry roles such as 著・編・訳 and are more useful than authority forms.
    role_authors = [
        (node.text or "").strip() for node in material.iter()
        if node.tag == "{http://purl.org/dc/elements/1.1/}creator"
        and (node.text or "").strip()
    ]
    author = "、".join(dict.fromkeys(role_authors or authors))
    publisher = ""
    for node in material.iter():
        if node.tag.endswith("publisher"):
            publisher = next(
                ((child.text or "").strip() for child in node.iter()
                 if child.tag.endswith("name") and (child.text or "").strip()),
                "",
            )
            if publisher:
                break
    identifiers = []
    for node in material.iter():
        if node.tag.endswith("identifier"):
            datatype = node.attrib.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}datatype", "")
            value = (node.text or "").strip()
            normalized_isbn = clean_isbn(value)
            if ("ISBN" in datatype.upper() or len(normalized_isbn) in {10, 13}) and valid_isbn(normalized_isbn):
                identifiers.append(normalized_isbn)
    issued = next(iter(values("issued")), "") or next(iter(values("date")), "")
    extent = next(iter(values("extent")), "")
    page_count = re.search(r"(\d[\d,]*)\s*[p頁]", extent, re.I)
    language = next(iter(values("language")), "")
    language = {"jpn": "日本語", "eng": "英語", "chi": "中国語", "kor": "韓国語"}.get(language.lower(), language)
    ndc_code = next(
        (node.attrib.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource", "").rsplit("/", 1)[-1]
         for node in material.iter()
         if node.tag.endswith("subject")
         and "/ndc" in node.attrib.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource", "").lower()),
        "",
    )
    ndc_labels = {
        "0": "総記", "1": "哲学", "2": "歴史", "3": "社会科学", "4": "自然科学",
        "5": "技術・工学", "6": "産業", "7": "芸術", "8": "言語", "9": "文学",
    }
    genre = f"{ndc_labels.get(ndc_code[:1], '図書')}（NDC {ndc_code}）" if ndc_code else ""
    about = next(
        (node.attrib.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about", "")
         for node in record.iter()
         if node.tag.endswith("BibAdminResource") and node.attrib.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about")),
        "",
    ).split("#", 1)[0]
    return {
        "title": title,
        "author": author,
        "publisher": publisher,
        "published": issued,
        "pages": page_count.group(1).replace(",", "") if page_count else "",
        "isbn": next((value for value in identifiers if len(value) == 13), identifiers[0] if identifiers else ""),
        "language": language,
        "genre": genre,
        "url": about,
        "source": "国立国会図書館サーチ",
    }


def ndl_queries(book, thorough=True):
    """Build NDL Search queries from ISBN, title, author and publisher."""
    queries = []
    for isbn in isbn_variants(book.get("isbn", ""))[:2]:
        queries.append(f"isbn={isbn}")
    titles = title_variants(book.get("title", ""))
    main_title = titles[1] if len(titles) > 1 else (titles[0] if titles else "")
    authors = author_variants(book.get("author", ""))
    publishers = publisher_variants(book.get("publisher", ""))
    if main_title and authors:
        queries.append(f'title="{escape_query(main_title)}" and creator="{escape_query(authors[0])}"')
    if main_title and publishers:
        queries.append(f'title="{escape_query(main_title)}" and publisher="{escape_query(publishers[0])}"')
    if main_title:
        queries.append(f'title="{escape_query(main_title)}"')
    if titles and titles[0] != main_title:
        queries.append(f'title="{escape_query(titles[0])}"')
    if authors and publishers:
        queries.append(f'creator="{escape_query(authors[0])}" and publisher="{escape_query(publishers[0])}"')
    elif authors:
        queries.append(f'creator="{escape_query(authors[0])}"')
    return list(dict.fromkeys(queries))[:6 if thorough else 4]


def ndl_search(book, thorough=True):
    best = {}
    best_meta = None
    seen = set()
    for query in ndl_queries(book, thorough=thorough):
        params = urllib.parse.urlencode({
            "operation": "searchRetrieve",
            "query": query,
            "maximumRecords": "8",
            "recordSchema": "dcndl",
        })
        url = "https://ndlsearch.ndl.go.jp/api/sru?" + params
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "BookShelf/1.0 (personal library metadata lookup)", "Accept": "application/xml"},
        )
        try:
            with urllib.request.urlopen(request, timeout=18) as response:
                root = ET.fromstring(response.read(4_000_000))
        except urllib.error.HTTPError as error:
            if error.code == 400:
                continue
            raise
        for record_data in root.findall(".//{*}recordData"):
            candidate = ndl_record(record_data)
            if not candidate or not candidate.get("title"):
                continue
            key = candidate.get("isbn") or candidate.get("url") or normalized(candidate.get("title"))
            if key in seen:
                continue
            seen.add(key)
            meta = match_meta(book, candidate)
            if not match_acceptable(meta, book):
                continue
            if best_meta is None or meta["score"] > best_meta["score"]:
                best, best_meta = candidate, meta
        if best and match_strong(best_meta):
            break
    return best


def enrich_book(book, thorough=True):
    google = {}
    ndl = {}
    errors = []
    tried_isbns = set()

    def try_google_page(isbn, expected_title):
        nonlocal google
        for variant in isbn_variants(isbn)[:2]:
            if variant in tried_isbns:
                continue
            tried_isbns.add(variant)
            try:
                page = google_books_page(variant, expected_title)
            except Exception as error:
                errors.append(f"Google Books: {error}")
                page = {}
            if page:
                google = {**google, **{key: value for key, value in page.items() if value}}
                return True
        return False

    # 1. Google Books by ISBN (the page has the richest description and cover).
    if isbn_variants(book.get("isbn", "")):
        try_google_page(book.get("isbn", ""), book.get("title", ""))

    # 2. Google Books search by every entered field (ISBN, title, author, publisher).
    if not google or not google.get("description") or not google.get("publisher"):
        try:
            feed = google_books_search(book, thorough=thorough)
        except Exception as error:
            errors.append(f"Google Books search: {error}")
            feed = {}
        if feed:
            google = {**feed, **{key: value for key, value in google.items() if value}}
            if not google.get("description") and google.get("isbn"):
                try_google_page(google["isbn"], google.get("title", book.get("title", "")))

    # 3. NDL Search by every entered field.
    try:
        ndl = ndl_search(book, thorough=thorough)
    except Exception as error:
        errors.append(f"NDL Search: {error}")

    # 4. If Google Books still found nothing, use the NDL result's ISBN/title/author/publisher.
    if not google and ndl:
        if isbn_variants(ndl.get("isbn", "")):
            try_google_page(ndl.get("isbn", ""), ndl.get("title", book.get("title", "")))
        if not google:
            merged_book = dict(book)
            for key in ("title", "author", "publisher", "isbn"):
                if ndl.get(key):
                    merged_book[key] = ndl[key]
            try:
                google = google_books_search(merged_book, thorough=thorough)
            except Exception as error:
                errors.append(f"Google Books search: {error}")
                google = {}

    # Prefer NDL for Japanese publication facts, and Google Books for the summary and cover.
    combined = {key: value for key, value in google.items() if value}
    for key, value in ndl.items():
        if value:
            combined[key] = value
    for key in ("description", "cover", "genre", "url"):
        if google.get(key):
            combined[key] = google[key]
    if google.get("url"):
        combined["google_url"] = google["url"]
    if ndl.get("url"):
        combined["ndl_url"] = ndl["url"]

    original_title = book.get("title", "")
    if original_title and combined.get("title") and similarity(original_title, combined["title"]) < 0.32:
        author_score = similarity(book.get("author", ""), combined.get("author", ""))
        publisher_score = similarity(book.get("publisher", ""), combined.get("publisher", ""))
        if not isbn_matches(book.get("isbn", ""), combined.get("isbn", "")) and not (
            author_score >= 0.45 and publisher_score >= 0.3
        ) and author_score < 0.7:
            combined = {}
    updated_fields = []
    if not original_title and combined.get("title"):
        book["title"] = str(combined["title"]).strip()
        book.setdefault("raw", {})["Title"] = book["title"]
        updated_fields.append("title")
    fields = {
        "author": ("author", "Author"),
        "genre": ("genre", "Genre"),
        "pages": ("pages", "Length"),
        "language": ("language", "Language"),
        "publisher": ("publisher", "Publisher"),
        "published": ("published", "Publication Year/Month/Day"),
        "isbn": ("isbn", "ISBN"),
    }
    raw = book.setdefault("raw", {})
    for key, (book_key, raw_key) in fields.items():
        if not book.get(book_key) and combined.get(key):
            value = str(combined[key]).strip()
            book[book_key] = value
            raw[raw_key] = value
            updated_fields.append(book_key)
    description = str(combined.get("description", "")).strip()
    if description and len(description) <= 5000:
        book["description"] = description
        raw["Book Description"] = description
        updated_fields.append("description")
    cover = str(combined.get("cover", "")).strip()
    if cover.startswith("https://") and "books.google." in urllib.parse.urlparse(cover).netloc:
        book["cover"] = cover
        book["coverProvider"] = "Google Books"
        raw["Cover Image URL"] = cover
        updated_fields.append("cover")
    if combined.get("google_url"):
        book["googleBooksUrl"] = combined["google_url"]
        raw["Google Books URL"] = combined["google_url"]
    if combined.get("ndl_url"):
        book["ndlUrl"] = combined["ndl_url"]
        raw["NDL Search URL"] = combined["ndl_url"]
    sources = []
    if google:
        sources.append("Google Books")
    if ndl:
        sources.append("国立国会図書館サーチ")
    if sources:
        raw["Information Source"] = " / ".join(sources)
    found = bool(google or ndl)
    state = {
        "status": "matched" if found else ("error" if errors else "not_found"),
        "source": " / ".join(sources),
        "updatedFields": list(dict.fromkeys(updated_fields)),
        "checkedAt": datetime.now().isoformat(timespec="seconds"),
    }
    if errors:
        state["error"] = "; ".join(errors)[:500]
    return book, state


def read_enrichment():
    if not ENRICHMENT_FILE.exists():
        return {}
    try:
        value = json.loads(ENRICHMENT_FILE.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def enrichment_status(catalog=None, attempts=None):
    catalog = catalog or json.loads((DATA / "catalog.json").read_text(encoding="utf-8"))
    attempts = attempts if attempts is not None else read_enrichment()
    entries = attempts.get("books", {})
    total = len(catalog["books"])
    valid = {book["id"] for book in catalog["books"]}
    entries = {key: value for key, value in entries.items() if key in valid}
    matched = sum(item.get("status") == "matched" for item in entries.values())
    errors = sum(bool(item.get("error")) for item in entries.values())
    not_found = sum(item.get("status") == "not_found" for item in entries.values())
    enriched = sum(bool(item.get("updatedFields")) for item in entries.values())
    return {
        "total": total,
        "catalogVersion": str((DATA / "catalog.json").stat().st_mtime_ns),
        "checked": len(entries),
        "matched": matched,
        "notFound": not_found,
        "errors": errors,
        "enriched": enriched,
        "remaining": max(0, total - len(entries)),
        "googleCovers": sum(book.get("coverProvider") == "Google Books" for book in catalog["books"]),
    }


def save_private_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        json.dump(data, output, ensure_ascii=False, indent=2)
    os.chmod(temp, stat.S_IRUSR | stat.S_IWUSR)
    temp.replace(path)


def read_catalog():
    return json.loads((DATA / "catalog.json").read_text(encoding="utf-8"))


def backup_catalog():
    """Keep a timestamped copy of catalog.json before it is overwritten."""
    source = DATA / "catalog.json"
    if not source.exists():
        return
    CATALOG_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    destination = CATALOG_BACKUP_DIR / f"catalog-{stamp}.json"
    shutil.copy2(source, destination)
    os.chmod(destination, stat.S_IRUSR | stat.S_IWUSR)
    backups = sorted(CATALOG_BACKUP_DIR.glob("catalog-*.json"))
    for old in backups[:-CATALOG_BACKUP_LIMIT]:
        try:
            old.unlink()
        except OSError:
            pass


def save_catalog(catalog):
    backup_catalog()
    save_private_json(DATA / "catalog.json", catalog)


ADD_FIELDS = [
    ("title", "Title", 500),
    ("author", "Author", 500),
    ("genre", "Genre", 300),
    ("pages", "Length", 50),
    ("language", "Language", 50),
    ("publisher", "Publisher", 300),
    ("published", "Publication Year/Month/Day", 50),
    ("isbn", "ISBN", 30),
    ("amazonUrl", "Amazon URL", 1000),
    ("bought", "BuyDay", 50),
    ("store", "Store", 200),
    ("readStatus", "Read or Unread", 30),
    ("format", "Physical or Digital", 30),
    ("condition", "Condition", 200),
    ("ownership", "Ownership Status", 30),
    ("notes", "Notes", 20000),
]
ADD_DEFAULTS = {
    "readStatus": "Unread",
    "format": "Physical",
    "ownership": "Owned",
}
EDITABLE_BOOK_FIELDS = [
    field for field in ADD_FIELDS
    if field[0] not in {"readStatus", "format", "ownership", "notes"}
]


def new_book_from_payload(payload):
    if not isinstance(payload, dict):
        raise ValueError("入力内容を確認してください。")
    book = {key: "" for key, _, _ in ADD_FIELDS}
    for key, _, limit in ADD_FIELDS:
        value = payload.get(key, "")
        if value is None:
            value = ""
        book[key] = str(value).strip()[:limit]
    for key, value in ADD_DEFAULTS.items():
        book[key] = book.get(key) or value
    if book["ownership"] not in {"Owned", "owned", "Sold", "sold", "released"}:
        raise ValueError("所蔵状況を確認してください。")
    if book["readStatus"] not in {"Unread", "Read", "Want to Read"}:
        raise ValueError("読書状況を確認してください。")
    if book["format"] not in {"Physical", "Digital"}:
        raise ValueError("本の形式を確認してください。")
    book["ownership"] = "Sold" if book["ownership"] in {"Sold", "sold", "released"} else "Owned"
    cover = str(payload.get("cover", "") or "").strip()
    if cover and urllib.parse.urlparse(cover).scheme in {"http", "https"}:
        book["cover"] = cover[:2000]
        book["coverProvider"] = "入力"
    else:
        book["cover"] = ""
    description = str(payload.get("description", "") or "").strip()[:5000]
    if description:
        book["description"] = description
    book["review"] = ""
    book["interest"] = ""
    book["sold"] = ""
    raw = {}
    for key, header, _ in ADD_FIELDS:
        if book.get(key):
            raw[header] = book[key]
    if book.get("description"):
        raw["Book Description"] = book["description"]
    if book.get("cover"):
        raw["Cover Image URL"] = book["cover"]
    book["raw"] = raw
    return book


def lookup_book(payload):
    book = new_book_from_payload(payload)
    if not book["isbn"] and not book["title"]:
        raise ValueError("ISBNかタイトルを入力してください。")
    if not any(book.get(key) for key in ("isbn", "title", "author")):
        raise ValueError("ISBNかタイトルを入力してください。")
    book, state = enrich_book(book)
    found = state.get("status") == "matched" or bool(book.get("cover"))
    return {
        "found": found,
        "book": book,
        "state": state,
        "source": state.get("source", ""),
    }


def next_book_id(catalog):
    numeric_ids = [int(item["id"]) for item in catalog.get("books", []) if str(item.get("id", "")).isdigit()]
    return str(max(numeric_ids, default=0) + 1)


def pdf_metadata_from_file(path):
    """Read title/author/pages from a PDF, falling back to the first page text."""
    title = author = pages = ""
    pdfinfo = shutil.which("pdfinfo")
    if pdfinfo:
        try:
            result = subprocess.run(
                [pdfinfo, str(path)], capture_output=True, text=True, timeout=60,
            )
            for line in result.stdout.splitlines():
                key, separator, value = line.partition(":")
                if not separator:
                    continue
                key = key.strip().lower()
                value = value.strip()
                if key == "title":
                    title = value
                elif key == "author":
                    author = value
                elif key == "pages":
                    pages = value
        except (OSError, subprocess.SubprocessError):
            pass

    def useful(value):
        value = re.sub(r"\s+", " ", value or "").strip()
        if not value or len(value) < 3 or len(value) > 200:
            return ""
        lowered = value.lower()
        if lowered.endswith((".pdf", ".doc", ".docx", ".tex", ".dvi")):
            return ""
        if lowered.startswith(("microsoft word", "untitled", "document")):
            return ""
        return value

    title = useful(title)
    author = useful(author)
    if author.lower() in {"microsoft office user", "administrator", "user", "owner"}:
        author = ""

    if not title:
        pdftotext = shutil.which("pdftotext")
        if pdftotext:
            try:
                result = subprocess.run(
                    [pdftotext, "-f", "1", "-l", "2", "-layout", str(path), "-"],
                    capture_output=True, text=True, timeout=60,
                )
                for line in result.stdout.splitlines()[:40]:
                    candidate = re.sub(r"\s+", " ", line).strip()
                    if not useful(candidate):
                        continue
                    lowered = candidate.lower()
                    if re.match(r"^(page|copyright|isbn|doi|http|www|abstract|contents|table of contents|preface|foreword|chapter)\b", lowered):
                        continue
                    if re.fullmatch(r"[\d\W_]+", candidate):
                        continue
                    title = candidate[:500]
                    break
            except (OSError, subprocess.SubprocessError):
                pass
    return title, author, pages


def _xml_local(tag):
    return str(tag or "").rsplit("}", 1)[-1].lower()


def _zip_member_path(opf_path, href):
    return posixpath.normpath(posixpath.join(posixpath.dirname(opf_path), href.replace("\\", "/")))


def _epub_page_count(archive, root, opf_path):
    """Use an EPUB page-map or page-list when the publisher included one."""
    for item in root.iter():
        if _xml_local(item.tag) != "item":
            continue
        media_type = str(item.get("media-type") or "").lower()
        properties = str(item.get("properties") or "").lower()
        href = item.get("href") or ""
        if "page-map" not in media_type and "page-map" not in properties:
            continue
        try:
            member = _zip_member_path(opf_path, href)
            if archive.getinfo(member).file_size > 5_000_000:
                continue
            page_map = ET.fromstring(archive.read(member))
        except (KeyError, OSError, ET.ParseError, ValueError):
            continue
        count = sum(1 for element in page_map.iter() if _xml_local(element.tag) == "page")
        if count:
            return str(count)
    return ""


def _epub_cover(archive, root, opf_path):
    """Extract the cover image declared by the EPUB package."""
    manifest = {}
    cover_id = ""
    for element in root.iter():
        local = _xml_local(element.tag)
        if local == "meta" and str(element.get("name") or "").lower() == "cover":
            cover_id = str(element.get("content") or "")
        elif local == "item":
            manifest[str(element.get("id") or "")] = element

    candidate = None
    for item in manifest.values():
        if "cover-image" in str(item.get("properties") or "").lower():
            candidate = item
            break
    if candidate is None and cover_id:
        candidate = manifest.get(cover_id)
    if candidate is None:
        for item in manifest.values():
            href = str(item.get("href") or "").lower()
            media_type = str(item.get("media-type") or "").lower()
            if media_type.startswith("image/") and "cover" in href:
                candidate = item
                break
    if candidate is None:
        return None

    href = str(candidate.get("href") or "")
    if not href:
        return None
    try:
        member = _zip_member_path(opf_path, href)
        info = archive.getinfo(member)
        if info.file_size <= 0 or info.file_size > 12_000_000:
            return None
        raw = archive.read(member)
    except (KeyError, OSError, ValueError):
        return None

    extension = mimetypes.guess_extension(str(candidate.get("media-type") or "").lower()) or Path(href).suffix.lower()
    if extension == ".jpe":
        extension = ".jpg"
    if raw[:3] == b"\xff\xd8\xff":
        extension = ".jpg"
    elif raw[:8] == b"\x89PNG\r\n\x1a\n":
        extension = ".png"
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        extension = ".webp"
    elif raw[:6] in {b"GIF87a", b"GIF89a"}:
        extension = ".gif"
    if extension not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
        return None
    return {"data": raw, "extension": extension}


def epub_metadata_from_file(path):
    """Read title/author/publisher/ISBN and cover from an EPUB package."""
    result = {
        "title": "", "author": "", "pages": "", "language": "",
        "publisher": "", "published": "", "isbn": "", "description": "",
        "cover": None,
    }
    try:
        with zipfile.ZipFile(path) as archive:
            try:
                container = ET.fromstring(archive.read("META-INF/container.xml"))
            except (KeyError, ET.ParseError, OSError):
                return result
            opf_path = ""
            for element in container.iter():
                if _xml_local(element.tag) == "rootfile":
                    opf_path = str(element.get("full-path") or element.get("fullpath") or "")
                    if opf_path:
                        break
            if not opf_path:
                opf_path = next((name for name in archive.namelist() if name.lower().endswith(".opf")), "")
            if not opf_path:
                return result
            try:
                if archive.getinfo(opf_path).file_size > 10_000_000:
                    return result
                root = ET.fromstring(archive.read(opf_path))
            except (KeyError, ET.ParseError, OSError):
                return result

            metadata = next((element for element in root.iter() if _xml_local(element.tag) == "metadata"), None)
            if metadata is None:
                return result

            creators = []
            identifiers = []
            for element in list(metadata):
                local = _xml_local(element.tag)
                value = re.sub(r"\s+", " ", element.text or "").strip()
                if local == "title" and not result["title"]:
                    result["title"] = value
                elif local == "creator" and value:
                    creators.append(value)
                elif local == "language" and not result["language"]:
                    result["language"] = value
                elif local == "publisher" and not result["publisher"]:
                    result["publisher"] = value
                elif local == "date" and not result["published"]:
                    match = re.search(r"\d{4}", value)
                    result["published"] = match.group() if match else value[:10]
                elif local == "identifier" and value:
                    identifiers.append(value)
                elif local == "description" and not result["description"]:
                    cleaned = re.sub(r"<[^>]+>", " ", html.unescape(value))
                    result["description"] = re.sub(r"\s+", " ", cleaned).strip()[:2000]
                elif local == "extent" and not result["pages"]:
                    match = re.search(r"\d+", value)
                    if match:
                        result["pages"] = match.group()
                elif local == "meta":
                    name = str(element.get("property") or element.get("name") or "").lower()
                    content = str(element.get("content") or element.text or "").strip()
                    if not result["pages"] and (name.endswith("numberofpages") or name == "calibre:pages"):
                        match = re.search(r"\d+", content)
                        if match:
                            result["pages"] = match.group()

            result["author"] = ", ".join(dict.fromkeys(creators))[:500]
            for identifier in identifiers:
                digits = clean_isbn(identifier)
                if len(digits) in {10, 13} and valid_isbn(digits):
                    result["isbn"] = digits
                    break

            if not result["pages"]:
                result["pages"] = _epub_page_count(archive, root, opf_path)
            result["cover"] = _epub_cover(archive, root, opf_path)
    except (zipfile.BadZipFile, OSError, ET.ParseError, ValueError):
        return result
    return result


LANGUAGE_LABELS = {
    "en": "English", "ja": "日本語", "jp": "日本語", "de": "German",
    "fr": "French", "es": "Spanish", "it": "Italian", "zh": "Chinese",
    "ko": "Korean", "ru": "Russian",
}


def import_ebook(raw, original_name):
    """Create a Digital book from an uploaded PDF/EPUB and keep the file locally."""
    if not raw:
        raise ValueError("PDF/EPUBファイルが空です。")
    if len(raw) > 250_000_000:
        raise ValueError("PDF/EPUBは250MB以下にしてください。")
    original_name = str(original_name or "").strip()[:300]
    extension = Path(original_name).suffix.lower()
    if extension not in {".pdf", ".epub"}:
        raise ValueError("PDFまたはEPUBファイルを選択してください。")
    kind = extension.lstrip(".")
    spec = EBOOK_FORMATS[kind]

    if kind == "pdf":
        if b"%PDF-" not in raw[:1024]:
            raise ValueError("PDFファイルではないようです。")
        metadata = None
    else:
        if not zipfile.is_zipfile(io.BytesIO(raw)):
            raise ValueError("EPUBファイルではないようです。")
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                if "META-INF/container.xml" not in archive.namelist():
                    raise ValueError("EPUBファイルではないようです。")
        except (zipfile.BadZipFile, OSError) as error:
            raise ValueError("EPUBファイルを読み取れませんでした。") from error
        metadata = None

    directory = spec["directory"]
    directory.mkdir(parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    pending_dir = directory / ".pending"
    pending_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(pending_dir, 0o700)
    temp = pending_dir / f"{uuid.uuid4().hex}{extension}"
    descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
    with os.fdopen(descriptor, "wb") as output:
        output.write(raw)
    try:
        digest = sha256_file(temp)
        if kind == "pdf":
            title, author, pages = pdf_metadata_from_file(temp)
            epub_data = {}
        else:
            epub_data = epub_metadata_from_file(temp)
            title = epub_data.get("title", "")
            author = epub_data.get("author", "")
            pages = epub_data.get("pages", "")
        if not title:
            title = Path(original_name).stem.replace("_", " ").strip()[:500] or kind.upper()
        with CATALOG_LOCK:
            catalog = read_catalog()
            for existing in catalog.get("books", []):
                path = ebook_path_for_book(existing)
                if path is None or not path.is_file():
                    continue
                if existing.get("pdfSha256") == digest or existing.get("epubSha256") == digest or sha256_file(path) == digest:
                    raise ValueError(f"同じPDF/EPUBがすでに登録されています：{existing.get('title', '')}")
            book = {
                "id": next_book_id(catalog),
                "title": title,
                "author": author,
                "genre": "",
                "pages": pages,
                "language": LANGUAGE_LABELS.get(str(epub_data.get("language", "")).lower(), epub_data.get("language", "")),
                "publisher": epub_data.get("publisher", ""),
                "published": epub_data.get("published", ""),
                "isbn": epub_data.get("isbn", ""),
                "amazonUrl": "",
                "bought": "",
                "store": kind.upper(),
                "readStatus": "Unread",
                "format": "Digital",
                "condition": "",
                "ownership": "Owned",
                "review": "",
                "interest": "",
                "notes": f"{kind.upper()}: {original_name}",
                "sold": "",
                "cover": "",
            }
            if epub_data.get("description"):
                book["description"] = epub_data["description"]
            book["raw"] = {
                "Title": title,
                "Author": author,
                "Length": pages,
                "Store": kind.upper(),
                "Read or Unread": "Unread",
                "Physical or Digital": "Digital",
                "Ownership Status": "Owned",
                "Notes": book["notes"],
            }
            book["raw"] = {key: value for key, value in book["raw"].items() if value}
            destination = directory / f"{book['id']}{extension}"
            temp.replace(destination)
            os.chmod(destination, 0o600)
            book[kind] = destination.relative_to(ROOT).as_posix()
            book[f"{kind}Size"] = destination.stat().st_size
            book[f"{kind}Sha256"] = digest
            book[f"{kind}OriginalName"] = original_name
            catalog.setdefault("headers", ["", "Title", "Author"])
            for key, header, _ in ADD_FIELDS:
                if header not in catalog["headers"]:
                    catalog["headers"].append(header)
            for header in ENRICHMENT_HEADERS:
                if header not in catalog["headers"]:
                    catalog["headers"].append(header)
            catalog["books"].append(book)
            save_catalog(catalog)

        cover_url = ""
        cover = epub_data.get("cover") if epub_data else None
        if cover and cover.get("data"):
            try:
                UPLOADS.mkdir(parents=True, exist_ok=True)
                os.chmod(UPLOADS, 0o700)
                cover_name = uuid.uuid4().hex + cover["extension"]
                cover_path = UPLOADS / cover_name
                descriptor = os.open(cover_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
                with os.fdopen(descriptor, "wb") as output:
                    output.write(cover["data"])
                cover_url = f"/data/uploads/{cover_name}"
                with NOTES_LOCK:
                    notes = read_notes()
                    entry = notes.setdefault(book["id"], {})
                    entry["cover"] = cover_url
                    write_notes(notes)
            except OSError:
                cover_url = ""
        return {"saved": True, "book": book, "cover": cover_url}
    finally:
        temp.unlink(missing_ok=True)


def fix_ebook_metadata(book_id):
    """Re-read title/author/pages from the stored PDF/EPUB and correct the book."""
    book_id = str(book_id)
    with CATALOG_LOCK:
        catalog = read_catalog()
        book = next((item for item in catalog.get("books", []) if str(item.get("id")) == book_id), None)
        if book is None:
            raise ValueError("本が見つかりません。")
        info = ebook_info_for_book(book)
        if info is None or not info["path"].is_file():
            raise ValueError("この本にはPDF/EPUBが保存されていません。")
        kind = info["kind"]
        path = info["path"]
        if kind == "pdf":
            title, author, pages = pdf_metadata_from_file(path)
            values = {
                "title": title, "author": author, "pages": str(pages or ""), "description": "",
                "language": str(book.get("language") or ""), "publisher": str(book.get("publisher") or ""),
                "published": str(book.get("published") or ""), "isbn": str(book.get("isbn") or ""),
            }
        else:
            data = epub_metadata_from_file(path)
            values = {
                "title": data.get("title") or "", "author": data.get("author") or "", "pages": str(data.get("pages") or ""),
                "description": data.get("description") or "", "language": str(book.get("language") or ""),
                "publisher": data.get("publisher") or "", "published": str(data.get("published") or ""),
                "isbn": data.get("isbn") or "",
            }
        field_headers = {
            "title": "Title", "author": "Author", "pages": "Length", "language": "Language",
            "publisher": "Publisher", "published": "Publication Year/Month/Day", "isbn": "ISBN",
            "description": "Book Description",
        }

        def clean_text(value, min_length=3, max_length=200):
            cleaned = re.sub(r"\s+", " ", str(value or "")).strip()
            if not cleaned or len(cleaned) < min_length or len(cleaned) > max_length:
                return ""
            if re.fullmatch(r"[0-9\W_]+", cleaned) or "~" in cleaned:
                return ""
            if cleaned.lower().endswith((".pdf", ".doc", ".docx", ".tex", ".dvi", ".epub")):
                return ""
            if cleaned.lower().startswith(("microsoft word", "untitled", "document")):
                return ""
            return cleaned

        updates = {}
        title_candidate = clean_text(values.get("title")) if kind == "pdf" else clean_text(values.get("title"), min_length=4)
        author_candidate = clean_text(values.get("author")) if kind == "pdf" else clean_text(values.get("author"), min_length=2)
        pages_candidate = str(values.get("pages") or "").strip()
        if title_candidate:
            current_title = str(book.get("title") or "").strip()
            if title_candidate != current_title:
                updates["title"] = title_candidate
        if author_candidate:
            current_author = str(book.get("author") or "").strip()
            if author_candidate != current_author:
                updates["author"] = author_candidate
        if pages_candidate.isdigit() and 1 <= int(pages_candidate) <= 100000:
            current_pages = str(book.get("pages") or "").strip()
            if pages_candidate != current_pages:
                updates["pages"] = pages_candidate
        changed = []
        for key, value in updates.items():
            book[key] = value
            book.setdefault("raw", {})[field_headers[key]] = value
            changed.append({"field": key, "value": value})
        if updates:
            save_catalog(catalog)
        return {"saved": True, "book": book, "changed": changed, "kind": kind}




def import_pdf(raw, original_name):
    """Backward-compatible wrapper for PDF-only imports."""
    return import_ebook(raw, original_name)


def add_book(payload):
    if not isinstance(payload, dict):
        raise ValueError("入力内容を確認してください。")
    lookup = bool(payload.get("lookup", True))
    book = new_book_from_payload(payload)
    if not book["isbn"] and not book["title"]:
        raise ValueError("タイトルかISBNを入力してください。")
    state = None
    if lookup and (book["isbn"] or book["title"]):
        book, state = enrich_book(book)
    if not book["title"]:
        raise ValueError("本のタイトルを特定できませんでした。タイトルを入力してください。")

    isbn_key = clean_isbn(book["isbn"])
    with CATALOG_LOCK:
        catalog = read_catalog()
        if isbn_key:
            duplicate = next(
                (existing for existing in catalog["books"] if clean_isbn(existing.get("isbn", "")) == isbn_key),
                None,
            )
            if duplicate:
                raise ValueError(f"同じISBNの本がすでに登録されています：{duplicate.get('title', '')}")
        book["id"] = next_book_id(catalog)
        catalog.setdefault("headers", ["", "Title", "Author"])
        for key, header, _ in ADD_FIELDS:
            if header not in catalog["headers"]:
                catalog["headers"].append(header)
        for header in ENRICHMENT_HEADERS:
            if header not in catalog["headers"]:
                catalog["headers"].append(header)
        book["raw"]["Title"] = book["title"]
        catalog["books"].append(book)
        save_catalog(catalog)

    if state is not None:
        with ATTEMPTS_LOCK:
            attempt_data = read_enrichment()
            attempt_data.setdefault("books", {})[book["id"]] = state
            save_private_json(ENRICHMENT_FILE, attempt_data)
    return {
        "saved": True,
        "book": book,
        "state": state,
        **enrichment_status(),
    }


def update_book(book_id, payload):
    if not isinstance(payload, dict):
        raise ValueError("入力内容を確認してください。")
    book_id = str(book_id)
    with CATALOG_LOCK:
        catalog = read_catalog()
        book = next((item for item in catalog.get("books", []) if str(item.get("id")) == book_id), None)
        if book is None:
            raise ValueError("編集する本が見つかりません。")

        updates = {}
        for key, header, limit in EDITABLE_BOOK_FIELDS:
            if key not in payload:
                continue
            value = payload.get(key)
            value = "" if value is None else str(value).strip()[:limit]
            updates[key] = (header, value)

        if "title" in updates and not updates["title"][1]:
            raise ValueError("タイトルを入力してください。")

        isbn_value = updates.get("isbn", (None, book.get("isbn", "")))[1]
        isbn_key = clean_isbn(isbn_value)
        if isbn_key:
            duplicate = next(
                (
                    item for item in catalog.get("books", [])
                    if str(item.get("id")) != book_id and clean_isbn(item.get("isbn", "")) == isbn_key
                ),
                None,
            )
            if duplicate:
                raise ValueError(f"同じISBNの本がすでに登録されています：{duplicate.get('title', '')}")

        raw = book.setdefault("raw", {})
        for key, (header, value) in updates.items():
            book[key] = value
            if value:
                raw[header] = value
            else:
                raw.pop(header, None)
        raw["Title"] = book.get("title", "")
        save_catalog(catalog)

    return {
        "saved": True,
        "book": book,
        **enrichment_status(catalog),
    }


def trash_summary():
    trash = read_trash()
    items = trash.get("items", [])
    return {"items": items, "count": len(items)}


def move_book_to_trash(book_id):
    book_id = str(book_id)
    with CATALOG_LOCK, NOTES_LOCK, TRASH_LOCK:
        catalog = read_catalog()
        book = next((item for item in catalog["books"] if str(item.get("id")) == book_id), None)
        if book is None:
            raise ValueError("削除する本が見つかりません。")
        catalog["books"] = [item for item in catalog["books"] if str(item.get("id")) != book_id]
        notes = read_notes()
        note_entry = notes.pop(book_id, None)
        trash = read_trash()
        item = {
            "trashId": uuid.uuid4().hex,
            "deletedAt": datetime.now().isoformat(timespec="seconds"),
            "book": book,
            "notes": note_entry,
        }
        trash.setdefault("items", []).insert(0, item)
        save_private_json(TRASH_FILE, trash)
        save_catalog(catalog)
        if note_entry is not None:
            write_notes(notes)
        return {
            "deleted": True,
            "trashId": item["trashId"],
            "book": book,
            "trashCount": len(trash["items"]),
            **enrichment_status(catalog),
        }


def restore_trash_item(trash_id):
    trash_id = str(trash_id)
    with CATALOG_LOCK, NOTES_LOCK, TRASH_LOCK:
        trash = read_trash()
        item = next((entry for entry in trash.get("items", []) if entry.get("trashId") == trash_id), None)
        if item is None:
            raise ValueError("ゴミ箱に指定の本が見つかりません。")
        book = item.get("book")
        if not isinstance(book, dict) or not book.get("title"):
            raise ValueError("この本のデータが壊れているため復元できません。")
        catalog = read_catalog()
        existing_ids = {str(entry.get("id")) for entry in catalog.get("books", [])}
        original_id = str(book.get("id", ""))
        book["id"] = original_id if original_id and original_id not in existing_ids else next_book_id(catalog)
        book.setdefault("raw", {})
        book["raw"].setdefault("Title", book.get("title", ""))
        catalog.setdefault("headers", ["", "Title", "Author"])
        catalog["books"].append(book)
        notes = read_notes()
        note_entry = item.get("notes")
        if isinstance(note_entry, dict):
            notes[book["id"]] = note_entry
        trash["items"] = [entry for entry in trash.get("items", []) if entry.get("trashId") != trash_id]
        save_catalog(catalog)
        if isinstance(note_entry, dict):
            write_notes(notes)
        save_private_json(TRASH_FILE, trash)
        return {
            "restored": True,
            "book": book,
            "trashCount": len(trash["items"]),
            "total": len(catalog["books"]),
        }


def purge_trash_item(trash_id):
    trash_id = str(trash_id)
    with TRASH_LOCK:
        trash = read_trash()
        item = next((entry for entry in trash.get("items", []) if entry.get("trashId") == trash_id), None)
        if item is None:
            raise ValueError("ゴミ箱に指定の本が見つかりません。")
        trash["items"] = [entry for entry in trash.get("items", []) if entry.get("trashId") != trash_id]
        save_private_json(TRASH_FILE, trash)
        book = item.get("book") if isinstance(item.get("book"), dict) else {}
        book_id = str(book.get("id", ""))
        trash_count = len(trash["items"])
    if book_id:
        with ATTEMPTS_LOCK:
            attempt_data = read_enrichment()
            attempts = attempt_data.get("books", {})
            if isinstance(attempts, dict) and book_id in attempts:
                del attempts[book_id]
                save_private_json(ENRICHMENT_FILE, attempt_data)
    ebook_path = ebook_path_for_book(book) if isinstance(book, dict) else None
    if ebook_path is not None and ebook_path.is_file():
        try:
            ebook_path.unlink()
        except OSError:
            pass
    return {"purged": True, "trashCount": trash_count}


def enrich_batch(limit=12, retry_failed=False):
    with ENRICHMENT_LOCK:
        catalog = read_catalog()
        attempt_data = read_enrichment()
        attempts = dict(attempt_data.get("books", {}))
        if retry_failed:
            for key in list(attempts):
                if attempts[key].get("status") == "not_found" or attempts[key].get("error"):
                    del attempts[key]
        todo = [book for book in catalog["books"] if book["id"] not in attempts][:limit]
        if not todo:
            return {"processed": 0, "updated": 0, **enrichment_status(catalog, attempt_data)}

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda book: enrich_book(book, thorough=False), todo))
        updated_count = 0
        for _, state in results:
            if state["updatedFields"]:
                updated_count += 1
        with CATALOG_LOCK:
            catalog = read_catalog()
            books_by_id = {book["id"]: book for book in catalog["books"]}
            for book, _ in results:
                books_by_id[book["id"]] = book
            for header in ENRICHMENT_HEADERS:
                if header not in catalog["headers"]:
                    catalog["headers"].append(header)
            catalog["books"] = list(books_by_id.values())
            save_catalog(catalog)
        with ATTEMPTS_LOCK:
            attempt_data = read_enrichment()
            attempts = attempt_data.setdefault("books", {})
            if retry_failed:
                for key in list(attempts):
                    if attempts[key].get("status") == "not_found" or attempts[key].get("error"):
                        del attempts[key]
            for book, state in results:
                attempts[book["id"]] = state
            save_private_json(ENRICHMENT_FILE, attempt_data)
        return {
            "processed": len(results),
            "updated": updated_count,
            "batchMatched": sum(state["status"] == "matched" for _, state in results),
            "rateLimited": any(
                "NDL Search:" in state.get("error", "") and "429" in state.get("error", "")
                for _, state in results
            ),
            **enrichment_status(catalog, attempt_data),
        }


def enrich_single_book(book_id):
    """Search bibliographic data for one book and fill only its empty fields.

    The network lookup runs without holding CATALOG_LOCK, so other requests are
    not blocked. The latest catalog is re-read before saving, and missing fields
    from the fetched record are merged into the current book.
    """
    book_id = str(book_id)
    with CATALOG_LOCK:
        catalog = read_catalog()
        book = next((item for item in catalog.get("books", []) if str(item.get("id")) == book_id), None)
        if book is None:
            raise ValueError("情報を補完する本が見つかりません。")
        source = json.loads(json.dumps(book, ensure_ascii=False))

    enriched, state = enrich_book(source)

    applied = []
    with CATALOG_LOCK:
        catalog = read_catalog()
        target = next((item for item in catalog.get("books", []) if str(item.get("id")) == book_id), None)
        if target is None:
            raise ValueError("本が見つかりませんでした。")
        raw = target.setdefault("raw", {})
        other_isbns = {
            clean_isbn(item.get("isbn", ""))
            for item in catalog.get("books", [])
            if str(item.get("id")) != book_id
        }
        for key, header in ENRICH_MERGE_FIELDS:
            if target.get(key) or not enriched.get(key):
                continue
            value = enriched[key]
            if key == "isbn" and clean_isbn(value) in other_isbns:
                continue
            target[key] = value
            raw[header] = value
            applied.append(key)
        if target.get("cover") and not target.get("coverProvider"):
            target["coverProvider"] = enriched.get("coverProvider", "Google Books")
        if state.get("source") and not raw.get("Information Source"):
            raw["Information Source"] = state["source"]
        catalog["books"] = [
            target if str(item.get("id")) == book_id else item
            for item in catalog.get("books", [])
        ]
        save_catalog(catalog)
        updated_status = enrichment_status(catalog)

    with ATTEMPTS_LOCK:
        attempt_data = read_enrichment()
        attempt_data.setdefault("books", {})[book_id] = state
        save_private_json(ENRICHMENT_FILE, attempt_data)

    return {
        "saved": True,
        "book": target,
        "state": state,
        "applied": applied,
        **updated_status,
    }


def _github_ref_info(token, repo_path, branch):
    """Return (exists, head_sha, base_tree, empty_repo) for a branch.

    GitHub answers 409 "Git Repository is empty." for the Git Database API
    until a repository has its first commit, so that case is reported
    separately from a missing branch (404).
    """
    ref_path = repo_path + "/git/ref/heads/" + urllib.parse.quote(branch, safe="/")
    try:
        ref = github_request(token, "GET", ref_path)
        head_sha = ref["object"]["sha"]
    except GitHubError as error:
        if error.status == 409 and "empty" in (error.detail or "").lower():
            return False, None, None, True
        if error.status == 404:
            return False, None, None, False
        raise
    commit = github_request(token, "GET", repo_path + "/git/commits/" + head_sha)
    return True, head_sha, commit["tree"]["sha"], False


def _initialize_empty_repo(token, repo_path, branch, files):
    """Bootstrap an empty repository through the Contents API.

    The Git Database API cannot be used before the first commit exists, but
    "Create or update file contents" can create that first commit.
    """
    content = files.get("README.md") or "# Book Shelf\n".encode("utf-8")
    github_request(token, "PUT", repo_path + "/contents/README.md", {
        "message": "Initialize Book Shelf library",
        "content": base64.b64encode(content).decode("ascii"),
        "branch": branch,
    })


def push_to_github(settings):
    repo = settings.get("repo", "")
    token = settings.get("token", "")
    if not repo or not token:
        raise GitHubError("GitHub連携の設定を先に保存してください。")
    owner, name = repo.split("/", 1)
    repo_path = f"/repos/{urllib.parse.quote(owner, safe='')}/{urllib.parse.quote(name, safe='')}"
    remote = github_request(token, "GET", repo_path)
    configured_branch = settings.get("branch", "").strip()
    branch = configured_branch or remote.get("default_branch") or "main"
    default_branch = remote.get("default_branch") or "main"
    files = github_files()

    # A brand-new repository has no commits, which makes every Git Database API
    # call return 409 "Git Repository is empty." Create the first commit via the
    # Contents API, then continue with the normal snapshot push.
    _, _, _, empty_repo = _github_ref_info(token, repo_path, branch)
    if empty_repo:
        _initialize_empty_repo(token, repo_path, default_branch, files)
        _, _, _, still_empty = _github_ref_info(token, repo_path, branch)
        if still_empty:
            raise GitHubError(
                "GitHubリポジトリの初期化に失敗しました。リポジトリへの書き込み権限を確認してください。",
                502,
            )

    # PDFs/EPUBs go to a GitHub Release because repository blobs are limited
    # to 100 MB per file; the release assets keep the git history lightweight.
    ebook_result = sync_ebook_release(token, repo_path)

    # Blob SHAs are content-addressed, so upload once and reuse them if a
    # concurrent update forces the tree/commit to be rebuilt.
    tree_entries = []
    for path, content in files.items():
        blob = github_request(token, "POST", repo_path + "/git/blobs", {
            "content": base64.b64encode(content).decode("ascii"),
            "encoding": "base64",
        })
        mode = "100755" if path in {"start.sh", "launch.sh", "install-desktop.sh"} else "100644"
        tree_entries.append({"path": path, "mode": mode, "type": "blob", "sha": blob["sha"]})

    last_error = None
    for attempt in range(4):
        existing, parent_sha, base_tree, _ = _github_ref_info(token, repo_path, branch)
        if not existing:
            # Configured branch is missing but the repository has commits:
            # branch off the default branch head.
            try:
                _, parent_sha, base_tree, _ = _github_ref_info(token, repo_path, default_branch)
            except GitHubError:
                parent_sha, base_tree = None, None

        tree_request = {"tree": tree_entries}
        if base_tree:
            tree_request["base_tree"] = base_tree
        tree = github_request(token, "POST", repo_path + "/git/trees", tree_request)
        commit = github_request(token, "POST", repo_path + "/git/commits", {
            "message": f"Update Book Shelf library ({datetime.now().strftime('%Y-%m-%d %H:%M')})",
            "tree": tree["sha"],
            "parents": [parent_sha] if parent_sha else [],
        })
        try:
            if existing:
                github_request(token, "PATCH", repo_path + "/git/refs/heads/" + urllib.parse.quote(branch, safe="/"), {
                    "sha": commit["sha"],
                    "force": False,
                })
            else:
                github_request(token, "POST", repo_path + "/git/refs", {
                    "ref": f"refs/heads/{branch}",
                    "sha": commit["sha"],
                })
            return {
                "repo": repo,
                "branch": branch,
                "commit": commit["sha"],
                "url": commit.get("html_url", ""),
                "excel": "Booklist_export.xlsx",
                "ebooks": ebook_result,
                "pdfs": ebook_result,
            }
        except GitHubError as error:
            # The branch moved between reading the head and updating the ref.
            # Re-read the latest head and build a new commit on top of it.
            if error.status == 409 and attempt < 3:
                last_error = error
                continue
            raise

    raise GitHubError(
        "GitHub側のブランチが同時に更新され続けているためPushできませんでした。少し待って再試行してください。",
        409,
        detail=last_error.detail if last_error else "",
    )


def text_cell(ref, value):
    value = "" if value is None else str(value)
    preserve = ' xml:space="preserve"' if value[:1].isspace() or value[-1:].isspace() else ""
    return f'<c r="{ref}" t="inlineStr"><is><t{preserve}>{escape(value)}</t></is></c>'


def build_xlsx(payload, catalog=None):
    if catalog is None:
        catalog = json.loads((DATA / "catalog.json").read_text(encoding="utf-8"))
    notes = payload if isinstance(payload, dict) else {}
    headers = catalog["headers"] + [
        "Current Ownership", "Current Format", "Current Reading Status", "Reading Summary",
        "Personal Notes", "Reading History", "Rating",
    ]
    rows = [headers]
    for book in catalog["books"]:
        raw = book["raw"]
        entry = notes.get(book["id"], {})
        history = entry.get("history", []) if isinstance(entry, dict) else []
        ownership = entry.get("ownershipStatus", "")
        if ownership not in {"owned", "released"}:
            original_ownership = str(raw.get("Ownership Status", "")).strip().lower()
            ownership = "released" if original_ownership in {"sold", "transferred"} or raw.get("Sold") else "owned"
        current_format = entry.get("format") or raw.get("Physical or Digital", "")
        rows.append(
            [raw.get(header, "") for header in catalog["headers"]]
            + [
                "Released" if ownership == "released" else "Owned",
                current_format,
                entry.get("readStatus", raw.get("Read or Unread", "") or "Unread"),
                entry.get("summary", ""),
                entry.get("notes", ""),
                " / ".join(
                    f'{item.get("date", "")} {item.get("note", "")}'.strip()
                    for item in history if isinstance(item, dict)
                ),
                entry.get("rating", ""),
            ]
        )

    def col_name(n):
        result = ""
        while n:
            n, remainder = divmod(n - 1, 26)
            result = chr(65 + remainder) + result
        return result

    sheet_rows = []
    for row_num, row in enumerate(rows, 1):
        cells = "".join(text_cell(f"{col_name(i)}{row_num}", value) for i, value in enumerate(row, 1))
        sheet_rows.append(f'<row r="{row_num}">{cells}</row>')
    sheet = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" '
        'activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
        '<sheetFormatPr defaultRowHeight="18"/><sheetData>'
        + "".join(sheet_rows)
        + "</sheetData><autoFilter ref=\"A1:"
        + col_name(len(headers)) + str(len(rows))
        + '"/></worksheet>'
    )
    files = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            "</Types>"
        ),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>"
        ),
        "xl/workbook.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="蔵書リスト" sheetId="1" r:id="rId1"/></sheets></workbook>'
        ),
        "xl/_rels/workbook.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>"
        ),
        "xl/worksheets/sheet1.xml": sheet,
    }
    import io
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for filename, content in files.items():
            archive.writestr(filename, content)
    return output.getvalue()


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def send_json(self, payload, status=200):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def body(self, limit=30_000_000):
        length = min(int(self.headers.get("Content-Length", "0")), limit)
        return self.rfile.read(length)

    def end_headers(self):
        path = urlparse(self.path).path
        if path in {"/", "/index.html"} or path.startswith("/static/"):
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
        super().end_headers()

    def reject_cross_origin(self):
        origin = self.headers.get("Origin")
        host = self.headers.get("Host")
        if (origin and urllib.parse.urlparse(origin).netloc != host) or self.headers.get("Sec-Fetch-Site") == "cross-site":
            self.send_json({"error": "Cross-origin request rejected"}, 403)
            return True
        return False

    def send_book_ebook(self, book_id, download=False):
        book_id = str(book_id)
        with CATALOG_LOCK:
            catalog = read_catalog()
            book = next((item for item in catalog.get("books", []) if str(item.get("id")) == book_id), None)
        info = ebook_info_for_book(book) if book is not None else None
        path = info["path"] if info else None
        if path is None or not path.is_file():
            self.send_error(404)
            return
        size = path.stat().st_size
        start, end, status = 0, size - 1, 200
        range_header = self.headers.get("Range", "")
        if range_header.startswith("bytes="):
            first, _, last = range_header[6:].split(",", 1)[0].strip().partition("-")
            try:
                if first:
                    start = int(first)
                    end = int(last) if last else size - 1
                elif last:
                    start = max(0, size - int(last))
                    end = size - 1
            except ValueError:
                start, end = 0, size - 1
            if start >= size or start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            end = min(end, size - 1)
            status = 206
        length = end - start + 1
        disposition = "attachment" if download else "inline"
        self.send_response(status)
        self.send_header("Content-Type", info["mime"])
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "private, max-age=0")
        self.send_header(
            "Content-Disposition",
            f"{disposition}; filename=\"book-{book_id}{info['extension']}\"; filename*=UTF-8''{urllib.parse.quote(path.name)}",
        )
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with path.open("rb") as source:
            source.seek(start)
            remaining = length
            while remaining > 0:
                chunk = source.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def do_GET(self):
        path = unquote(urlparse(self.path).path)
        if path in {"/data/notes.json", "/data/github.json", "/data/github.tmp"}:
            self.send_error(404)
        elif path in {"/data/enrichment.json", "/data/enrichment.json.tmp", "/data/catalog.json.tmp", "/data/trash.json", "/data/trash.json.tmp"}:
            self.send_error(404)
        elif path == "/api/books":
            catalog = json.loads((DATA / "catalog.json").read_text(encoding="utf-8"))
            slim_books = []
            for original in catalog.get("books", []):
                book = dict(original)
                raw = book.pop("raw", {}) or {}
                if not isinstance(raw, dict):
                    raw = {}
                information_source = raw.get("Information Source", "")
                book["raw"] = {"Information Source": information_source} if information_source else {}
                slim_books.append(book)
            self.send_json({**catalog, "books": slim_books})
        elif path.startswith("/api/books/") and (path.endswith("/ebook") or path.endswith("/pdf")):
            suffix = "/ebook" if path.endswith("/ebook") else "/pdf"
            book_id = path[len("/api/books/"):-len(suffix)].strip("/")
            if not book_id or "/" in book_id:
                self.send_error(404)
                return
            query = urllib.parse.parse_qs(urlparse(self.path).query)
            self.send_book_ebook(book_id, download=query.get("download", [""])[0] == "1")
        elif path == "/api/notes":
            self.send_json(read_notes())
        elif path == "/api/trash":
            self.send_json(trash_summary())
        elif path == "/api/github/status":
            settings = read_github_settings()
            self.send_json({
                "configured": bool(settings.get("repo") and settings.get("token")),
                "repo": settings.get("repo", ""),
                "branch": settings.get("branch", ""),
                "pushNonce": PUSH_NONCE,
            })
        elif path == "/api/enrichment/status":
            self.send_json(enrichment_status())
        else:
            super().do_GET()

    def do_DELETE(self):
        if self.reject_cross_origin():
            return
        path = unquote(urlparse(self.path).path)
        if path.startswith("/api/books/"):
            book_id = path[len("/api/books/"):].strip("/")
            if not book_id or "/" in book_id:
                self.send_error(404)
                return
            try:
                self.send_json(move_book_to_trash(book_id))
            except ValueError as error:
                self.send_json({"error": str(error)}, 404)
            except OSError as error:
                self.send_json({"error": f"本をゴミ箱へ移動できませんでした: {error}"}, 500)
            return
        if path.startswith("/api/trash/"):
            trash_id = path[len("/api/trash/"):].strip("/")
            if not trash_id or "/" in trash_id:
                self.send_error(404)
                return
            try:
                self.send_json(purge_trash_item(trash_id))
            except ValueError as error:
                self.send_json({"error": str(error)}, 404)
            except OSError as error:
                self.send_json({"error": f"ゴミ箱から削除できませんでした: {error}"}, 500)
            return
        if path != "/api/github/settings":
            self.send_error(404)
            return
        try:
            GITHUB_FILE.unlink(missing_ok=True)
            self.send_json({"saved": False})
        except OSError as error:
            self.send_json({"error": str(error)}, 500)

    def do_PUT(self):
        if self.reject_cross_origin():
            return
        path = urlparse(self.path).path
        if path != "/api/github/settings":
            if path.startswith("/api/books/"):
                book_id = path[len("/api/books/"):].strip("/")
                if not book_id or "/" in book_id:
                    self.send_error(404)
                    return
                try:
                    payload = json.loads(self.body().decode("utf-8") or "{}")
                    self.send_json(update_book(book_id, payload))
                except (ValueError, UnicodeDecodeError) as error:
                    self.send_json({"error": str(error)}, 400)
                except OSError as error:
                    self.send_json({"error": f"本の詳細を保存できませんでした: {error}"}, 500)
                return
            if path != "/api/notes":
                self.send_error(404)
                return
            try:
                notes = json.loads(self.body().decode("utf-8"))
                if not isinstance(notes, dict):
                    raise ValueError("Notes must be an object")
                with CATALOG_LOCK, NOTES_LOCK:
                    catalog = read_catalog()
                    valid_ids = {str(book.get("id")) for book in catalog.get("books", [])}
                    if not valid_ids:
                        raise NotesConflictError("蔵書データを読み込めないため、記録の保存を中止しました。")
                    incoming = {key: value for key, value in notes.items() if key in valid_ids}
                    existing = read_notes()
                    protected = {
                        key for key, value in existing.items()
                        if key in valid_ids and notes_entry_active(value)
                    }
                    missing = protected - set(incoming)
                    if missing:
                        raise NotesConflictError(
                            f"別の画面で更新された読書記録が{len(missing)}件あるため、保存を中止しました。"
                            "ページを再読み込みしてから、もう一度お試しください。"
                        )
                    write_notes(incoming)
                self.send_json({"saved": True})
            except NotesConflictError as error:
                self.send_json({"error": str(error)}, 409)
            except (ValueError, UnicodeDecodeError, OSError) as error:
                self.send_json({"error": str(error)}, 400)
            return
        try:
            submitted = json.loads(self.body().decode("utf-8"))
            repo = str(submitted.get("repo", "")).strip()
            branch = str(submitted.get("branch", "")).strip() or "main"
            token = str(submitted.get("token", "")).strip()
            if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
                raise ValueError("リポジトリは owner/repository の形式で入力してください。")
            if not re.fullmatch(r"[A-Za-z0-9._/-]+", branch) or ".." in branch or branch.startswith("/"):
                raise ValueError("ブランチ名を確認してください。")
            existing = read_github_settings()
            token = token or existing.get("token", "")
            if not token:
                raise ValueError("GitHubトークンを入力してください。")
            # Confirm the token can reach the repository before saving it, so an
            # invalid or expired token is reported immediately.
            owner, name = repo.split("/", 1)
            repo_path = f"/repos/{urllib.parse.quote(owner, safe='')}/{urllib.parse.quote(name, safe='')}"
            github_request(token, "GET", repo_path)
            DATA.mkdir(parents=True, exist_ok=True)
            temp = GITHUB_FILE.with_suffix(".tmp")
            descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
            with os.fdopen(descriptor, "w", encoding="utf-8") as settings_file:
                json.dump({"repo": repo, "branch": branch, "token": token}, settings_file)
            os.chmod(temp, stat.S_IRUSR | stat.S_IWUSR)
            temp.replace(GITHUB_FILE)
            self.send_json({"saved": True, "repo": repo, "branch": branch})
        except GitHubError as error:
            self.send_json({"error": str(error)}, error.status)
        except (ValueError, UnicodeDecodeError) as error:
            self.send_json({"error": str(error)}, 400)
        except OSError as error:
            self.send_json({"error": str(error)}, 500)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/github/push":
            if self.reject_cross_origin():
                return
            if not secrets.compare_digest(self.headers.get("X-Book-Shelf-Token", ""), PUSH_NONCE):
                self.send_json({"error": "確認用トークンがありません。GitHub画面を開き直してください。"}, 403)
                return
            if not GITHUB_PUSH_LOCK.acquire(blocking=False):
                self.send_json({"error": "現在GitHubへ送信中です。完了までお待ちください。"}, 409)
                return
            try:
                result = push_to_github(read_github_settings())
                self.send_json({"pushed": True, **result})
            except GitHubError as error:
                self.send_json({"error": str(error)}, error.status)
            except (KeyError, ValueError) as error:
                self.send_json({"error": f"GitHubへの送信に失敗しました: {error}"}, 502)
            finally:
                GITHUB_PUSH_LOCK.release()
        elif path == "/api/enrich":
            if self.reject_cross_origin():
                return
            try:
                payload = json.loads(self.body().decode("utf-8") or "{}")
                result = enrich_batch(
                    limit=max(1, min(int(payload.get("limit", 12)), 20)),
                    retry_failed=bool(payload.get("retryFailed", False)),
                )
                self.send_json(result)
            except (ValueError, TypeError, OSError) as error:
                self.send_json({"error": f"書誌情報を更新できませんでした: {error}"}, 400)
        elif path == "/api/lookup":
            if self.reject_cross_origin():
                return
            try:
                payload = json.loads(self.body().decode("utf-8") or "{}")
                self.send_json(lookup_book(payload))
            except (ValueError, UnicodeDecodeError) as error:
                self.send_json({"error": str(error)}, 400)
            except OSError as error:
                self.send_json({"error": f"書誌情報を検索できませんでした: {error}"}, 502)
        elif path.startswith("/api/books/") and path.endswith("/enrich"):
            if self.reject_cross_origin():
                return
            book_id = path[len("/api/books/"):-len("/enrich")].strip("/")
            if not book_id or "/" in book_id:
                self.send_error(404)
                return
            try:
                self.send_json(enrich_single_book(book_id))
            except ValueError as error:
                self.send_json({"error": str(error)}, 404)
            except OSError as error:
                self.send_json({"error": f"書誌情報を検索できませんでした: {error}"}, 502)
        elif path.startswith("/api/books/") and (path.endswith("/open-ebook") or path.endswith("/open-pdf")):
            if self.reject_cross_origin():
                return
            suffix = "/open-ebook" if path.endswith("/open-ebook") else "/open-pdf"
            book_id = path[len("/api/books/"):-len(suffix)].strip("/")
            if not book_id or "/" in book_id:
                self.send_error(404)
                return
            try:
                self.send_json(open_book_ebook(book_id))
            except ValueError as error:
                self.send_json({"error": str(error)}, 404)
            except OSError as error:
                self.send_json({"error": f"PDF/EPUBを開けませんでした: {error}"}, 500)
        elif path.startswith("/api/books/") and (path.endswith("/fix-ebook") or path.endswith("/fix-pdf")):
            if self.reject_cross_origin():
                return
            suffix = "/fix-ebook" if path.endswith("/fix-ebook") else "/fix-pdf"
            book_id = path[len("/api/books/"):-len(suffix)].strip("/")
            if not book_id or "/" in book_id:
                self.send_error(404)
                return
            try:
                self.send_json(fix_ebook_metadata(book_id))
            except ValueError as error:
                self.send_json({"error": str(error)}, 404)
            except OSError as error:
                self.send_json({"error": f"PDF/EPUBの情報取得に失敗しました: {error}"}, 500)
        elif path in {"/api/ebooks/import", "/api/pdfs/import"}:
            if self.reject_cross_origin():
                return
            name = urllib.parse.unquote(self.headers.get("X-Ebook-Name") or self.headers.get("X-PDF-Name") or "")
            extension = Path(name).suffix.lower()
            content_type = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
            if extension not in {".pdf", ".epub"}:
                extension = ".epub" if content_type == "application/epub+zip" else ".pdf" if content_type == "application/pdf" else ""
                if extension:
                    name = (name or "book") + extension if not Path(name).suffix else name
            if extension not in {".pdf", ".epub"}:
                self.send_json({"error": "PDFまたはEPUBファイルを選択してください。"}, 415)
                return
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length > 250_000_000:
                self.send_json({"error": "PDF/EPUBは250MB以下にしてください。"}, 413)
                return
            try:
                self.send_json(import_ebook(self.body(250_000_000), name), 201)
            except (ValueError, UnicodeDecodeError, zipfile.BadZipFile) as error:
                self.send_json({"error": str(error)}, 400)
            except OSError as error:
                self.send_json({"error": f"PDF/EPUBを保存できませんでした: {error}"}, 500)
        elif path == "/api/books":
            if self.reject_cross_origin():
                return
            try:
                payload = json.loads(self.body().decode("utf-8") or "{}")
                self.send_json(add_book(payload), 201)
            except (ValueError, UnicodeDecodeError) as error:
                self.send_json({"error": str(error)}, 400)
            except OSError as error:
                self.send_json({"error": f"蔵書を保存できませんでした: {error}"}, 500)
        elif path.startswith("/api/trash/") and path.endswith("/restore"):
            if self.reject_cross_origin():
                return
            trash_id = path[len("/api/trash/"):-len("/restore")].strip("/")
            if not trash_id or "/" in trash_id:
                self.send_error(404)
                return
            try:
                self.send_json(restore_trash_item(trash_id))
            except ValueError as error:
                self.send_json({"error": str(error)}, 404)
            except OSError as error:
                self.send_json({"error": f"本を復元できませんでした: {error}"}, 500)
        elif path == "/api/export":
            try:
                content = build_xlsx(json.loads(self.body().decode("utf-8")))
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                self.send_header("Content-Disposition", 'attachment; filename="Booklist_export.xlsx"')
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
            except (ValueError, OSError) as error:
                self.send_json({"error": str(error)}, 400)
        elif path == "/api/images":
            content_type = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
            extension = mimetypes.guess_extension(content_type) or ""
            if content_type not in {"image/jpeg", "image/png", "image/webp", "image/gif"} or not extension:
                self.send_json({"error": "JPEG、PNG、WebP、GIF画像に対応しています"}, 415)
                return
            raw = self.body()
            if not raw or len(raw) > 12_000_000:
                self.send_json({"error": "画像は12MB以下にしてください"}, 413)
                return
            name = uuid.uuid4().hex + extension
            UPLOADS.mkdir(parents=True, exist_ok=True)
            (UPLOADS / name).write_bytes(raw)
            self.send_json({"url": f"/data/uploads/{name}"})
        else:
            self.send_error(404)

    def log_message(self, fmt, *args):
        print(f"[{datetime.now().strftime('%H:%M:%S')}] {fmt % args}")


if __name__ == "__main__":
    UPLOADS.mkdir(parents=True, exist_ok=True)
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    EPUB_DIR.mkdir(parents=True, exist_ok=True)
    DATA.chmod(0o700)
    UPLOADS.chmod(0o700)
    PDF_DIR.chmod(0o700)
    EPUB_DIR.chmod(0o700)
    port = int(os.environ.get("BOOK_SHELF_PORT", "18766"))
    print(f"Book Shelf is ready: http://127.0.0.1:{port}")
    try:
        ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
    except KeyboardInterrupt:
        print("\nBook Shelf stopped.")
