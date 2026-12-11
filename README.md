# My Book Shelf（本棚）— 公開用プロジェクト

本プロジェクトは、蔵書・読書記録をブラウザ上で管理するアプリ「My Book Shelf（本棚）」の公開用スリントです。
[PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0/) の下で提供されます。ライセンス全文は [LICENSE](LICENSE) を参照してください。

## 概要

- Python 標準ライブラリのみで動作するローカルWebサーバー（`app.py`）と、静的フロントエンド（`index.html`、 `static/app.js`、`static/style.css`）から構成されます。
- 蔵書データは `data/` 配下のJSONファイルで管理されます（初期状態では架空のサンプルデータのみ含みます）。
- 機能：表紙画像付きの本棚、タイトル・著者・ISBN検索、読了状況フィルター、本の追加・削除（ゴミ箱）、読書メモ・読書記録、画像アップロード、PDF/EPUB取り込み、GitHub連携Push、ダークモード、多言語化（日本語/English）。

## スクリーンショット / Screenshots

| 日本語 (JA) | English (EN) |
|---|---|
| ![Book Shelf - Japanese UI](docs/images/screenshot-ja.jpg) | ![Book Shelf - English UI](docs/images/screenshot-en.jpg) |

| ヘルプ（日本語） / Help (JA) |
|---|
| ![Help modal](docs/images/screenshot-help-ja.jpg) |


## セットアップ

### Ubuntu / Debian など（Linux）

1. Python 3.9 以上をインストールします。
2. このフォルダで次を実行します。

```bash
./start.sh
```

その後、ブラウザーで <http://127.0.0.1:18766> を開きます。終了するときは `Ctrl+C` を押します。

`./launch.sh` を使うと、Chrome/Chromiumがある環境ではアプリウィンドウが開き、ない場合はFirefoxなどで開きます。

### Windows

1. Python 3.9 以上をインストールします（<https://www.python.org/downloads/>）。
2. `python app.py` を実行します。
3. ブラウザーで <http://127.0.0.1:18766> を開きます。

### macOS

1. Python 3.9 以上をインストールします。
2. `python3 app.py` を実行します。
3. ブラウザーで <http://127.0.0.1:18766> を開きます。

## 使い方（基本操作）

1. トップバーの「蔵書を追加」から、ISBNやタイトルで書誌情報と表紙を検索して追加できます。
2. 書棚カードをクリックすると詳細画面が開きます。ここから読書状況・所蔵状況・お気に入り度・要約・感想・画像添付などを編集できます。
3. 「ジャンルで探す」でジャンル検索ができます。
4. 今日のおすすめはホーム画面にのみ表示されます。リフレッシュは `R` キー、推奨数変更は画面上のコントロールから行えます。
5. ゴミ箱から削除した本を復元できます。

## データのインポート / エクスポート（Excel仕様）

### 入力データの形式

蔵書データは `data/catalog.json` で管理されます。構造は次のとおりです。

```json
{
  "headers": ["...", "..."],
  "books": [ { ... }, ... ]
}
```

`headers` には次の26列が含まれます（先頭は空文字列）。

`Title`, `Author`, `Genre`, `Length`, `Language`, `Publisher`, `Publication Year/Month/Day`, `Size`, `ISBN`, `Amazon URL`, `BuyDay`, `Store`, `Read or Unread`, `Physical or Digital`, `Condition`, `Ownership Status`, `Reviews`, `Interest Level`, `Notes`, `Sold`, `Book Description`, `Cover Image URL`, `Google Books URL`, `NDL Search URL`, `Information Source`

各本（`books` の要素）は、上記のヘッダーに対応するフィールドと、`raw`（ヘッダー名をキーとした辞書）を持ちます。主なフィールドは `id`, `title`, `author`, `genre`, `pages`, `language`, `publisher`, `published`, `isbn`, `amazonUrl`, `bought`, `store`, `readStatus`, `format`, `condition`, `ownership`, `review`, `interest`, `notes`, `sold`, `cover`, `raw` です。

読書メモ・読書記録は `data/notes.json`（キー: 本ID、値: `{ history, summary, notes, readStatus, ownershipStatus, format, rating, attachments }`）、ゴミ箱は `data/trash.json`（`{"items": []}`）です。

### 書き出し（Excel）

「Excelに出力」または `POST /api/export`（ボディ: notes.json の内容）で、`Booklist_export.xlsx` を生成できます。このExcelの列は、上記の26列に加えて `Current Ownership`, `Current Format`, Current Reading Status`, `Reading Summary`, `Personal Notes`, `Reading History`, `Rating` が追加されます。

## ヘルプ

アプリ内の「ヘルプ」から、基本操作・データ仕様・よくあるエラーと対処法・ライセンスと注意事項を確認できます（日本語/English切替あり）。

## ライセンスと注意事項

本ソフトウェアは [PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0/)（非営利ライセンス）の下で提供されます。商用利用はライセンスで許可される範囲を除きできません。詳細は [LICENSE](LICENSE) を参照してください。

- 本ソフトウェアの利用によって生じたデータの消失・破損やいかなる損害についても、開発者は責任を負いません。
- 定期的なバックアップを推奨します。
- 外部APIや書籍データ取得機能を利用している場合は、各サービスやデータ提供元の利用規約を遵守してください。
- 個人情報や機密情報を登録する際は、利用者自身の責任で行ってください。

---
# My Book Shelf (My Book Shelf) — Public Project

This project is the clean skeleton of the "My Book Shelf" book-and-reading-record app, distributed under the [PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0/). See [LICENSE](LICENSE) for the full license text.

## Overview

- A local web server (`app.py`) using only the Python standard library, with a static frontend (`index.html`, `static/app.js`, `static/style.css`).
- Book data is stored in JSON files under `data/` (the shipped state contains only dummy sample data).
- Features: cover-based book shelf, title/author/ISBN search, reading-status filters, add/delete books (trash), reading notes and history, image attachments, PDF/EPUB import, GitHub push integration, dark mode, and localization (Japanese/English).

## Setup

### Ubuntu/Debian etc. (Linux)

1. Install Python 3.9 or later.
2. Run the following in this folder.

```bash
./start.sh
```

Then open <http://127.0.0.1:18766> in a browser. Press `Ctrl+C` in the terminal to stop.

`./launch.sh` opens an app window if Chrome/Chromium is available; otherwise it falls back to Firefox or `xdg-open`.

### Windows

1. Install Python 3.9 or later (<https://www.python.org/downloads/>).
2. Run `python app.py`.
3. Open <http://127.0.0.1:18766> in a browser.

### macOS

1. Install Python 3.9 or later.
2. Run `python3 app.py`.
3. Open <http://127.0.0.1:18766> in a browser.

## Basic usage

1. Use "Add Book" in the top bar to search by ISBN or title and add a book with its cover.
2. Click a book card to open the detail view. Edit reading status, ownership, rating, summary, notes, and image attachments there.
3. Use "Browse by Genre" for genre search.
4. Today's recommendations appear on the home screen only. Press `R` to refresh; change the count with the on-screen control.
5. Restore deleted books from the trash.

## Data import / export (Excel specification)

### Input data format

Book data is managed in `data/catalog.json`. Structure:

```json
{
  "headers": ["...", "..."],
  "books": [ { ... }, ... ]
}
```

`headers` contains 26 column names (the first one is empty):

`Title`, `Author`, `Genre`, `Length`, `Language`, `Publisher`, `Publication Year/Month/Day`, `Size`, `ISBN`, `Amazon URL`, `BuyDay`, `Store`, `Read or Unread`, `Physical or Digital`, `Condition`, `Ownership Status`, `Reviews`, `Interest Level`, `Notes`, `Sold`, `Book Description`, `Cover Image URL`, `Google Books URL`, `NDL Search URL`, `Information Source`

Each book (element of `books`) has fields corresponding to the headers plus a `raw` object keyed by header names. Main fields: `id`, `title`, `author`, `genre`, `pages`, `language`, `publisher`, `published`, `isbn`, `amazonUrl`, `bought`, `store`, `readStatus`, `format`, `condition`, `ownership`, `review`, `interest`, `notes`, `sold`, `cover`, `raw`.

Reading notes and history are stored in `data/notes.json` (key: book ID, value: `{ history, summary, notes, readStatus, ownershipStatus, format, rating, attachments }`), and the trash is `data/trash.json` (`{"items": []}`).

### Export (Excel)

Use "Export to Excel" or `POST /api/export` (body: the notes JSON) to generate `Booklist_export.xlsx`. The Excel columns are the 26 headers plus `Current Ownership`, `Current Format`, `Current Reading Status`, `Reading Summary`, `Personal Notes`, `Reading History`, and `Rating`.

## Help

The in-app "Help" shows basic usage, data specification, troubleshooting, and license notes (Japanese/English).

## License and disclaimer

This software is distributed under the [PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0/). Commercial use is not permitted except as allowed by the license. See [LICENSE](LICENSE) for details.

- The developer is not liable for data loss or damage, or any other damage arising from the use of this software.
- Regular backups are recommended.
- If you use external APIs or book data retrieval features, you must comply with the terms of each service and data provider.
- Responsibility for registering personal information or secrets is the user's own.
