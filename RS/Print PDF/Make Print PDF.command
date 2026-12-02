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
echo "This window keeps the app running. It tucks itself into your Dock;"
echo "leave it there and click 'Finish' on the web page when you're done."
echo
printf '\033[2t'   # minimise this window to the Dock
"$PY" print_pdf_app.py
STATUS=$?
if [ $STATUS -ne 0 ]; then
  printf '\033[1t'   # something went wrong: bring the window back so the message is visible
  echo
  read -r -p "The app stopped with a problem (see above). Press Enter to close this window."
else
  echo "Finished. You can close this window."
fi
