#!/bin/bash
# Double-click to turn a Figma export into a print-ready PDF/X-1a for MOO (macOS).
cd "$(dirname "$0")/App files - do not open" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"  # Homebrew, when opened by double-click
PY="$HOME/.rs-print-pdf/bin/python"
if [ ! -x "$PY" ]; then
  echo "First-time setup is needed: double-click 'Setup (run once).command' in this folder."
  read -r -p "Press Enter to close."
  exit 1
fi

echo "== Make Print PDF =="
echo
echo "Opening the app in your web browser..."
echo
"$PY" print_pdf_app.py
echo
read -r -p "The app has stopped. Press Enter to close this window."
