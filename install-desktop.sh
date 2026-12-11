#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APPS="$DATA_HOME/applications"

mkdir -p "$APPS"
chmod 755 "$ROOT/launch.sh" "$ROOT/start.sh"

cat > "$APPS/book-shelf.desktop" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=本棚
Name[ja]=本棚
GenericName=蔵書・読書記録
GenericName[ja]=蔵書・読書記録
Comment=蔵書リストと読書ノート
Comment[ja]=蔵書リストと読書ノート
Exec="$ROOT/launch.sh"
TryExec=$ROOT/launch.sh
Icon=$ROOT/static/icon.svg
Terminal=false
Categories=Office;
Keywords=books;library;reading;蔵書;読書;本棚;
StartupNotify=true
StartupWMClass=book-shelf
EOF
chmod 644 "$APPS/book-shelf.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APPS" >/dev/null 2>&1 || true
fi
printf '「本棚」をアプリ一覧に登録しました。アプリメニューから起動できます。\n'
