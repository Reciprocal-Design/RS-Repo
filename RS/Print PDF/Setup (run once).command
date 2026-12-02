#!/bin/bash
# One-time setup for Make Print PDF. Double-click to run (macOS).
cd "$(dirname "$0")/App files - do not open" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"  # Homebrew, when opened by double-click
chmod +x "../Make Print PDF.command" 2>/dev/null
VENV="$HOME/.rs-print-pdf"
echo "== Make Print PDF: setup =="
echo

if ! command -v brew >/dev/null 2>&1 && [ ! -x /opt/homebrew/bin/brew ] && [ ! -x /usr/local/bin/brew ]; then
  echo "Homebrew is not installed. Install it from https://brew.sh (copy the one-line"
  echo "command on that page into Terminal), then double-click this file again."
  open "https://brew.sh"
  read -r -p "Press Enter to close."
  exit 1
fi
BREW=$(command -v brew || ls /opt/homebrew/bin/brew /usr/local/bin/brew 2>/dev/null | head -1)

if ! command -v gs >/dev/null 2>&1; then
  echo "Installing Ghostscript (the PDF engine)..."
  "$BREW" install ghostscript || { read -r -p "Ghostscript install failed. Press Enter to close."; exit 1; }
fi

if ! python3 -c "import sys" >/dev/null 2>&1; then
  echo "Installing Python..."
  "$BREW" install python || { read -r -p "Python install failed. Press Enter to close."; exit 1; }
fi

echo "Installing Python libraries into $VENV ..."
python3 -m venv "$VENV" && "$VENV/bin/pip" install --quiet --upgrade pip && \
  "$VENV/bin/pip" install --quiet -r requirements.txt || {
  read -r -p "Library install failed. Press Enter to close."; exit 1; }

echo
echo "Checking everything:"
"$VENV/bin/python" make_print_pdf.py --doctor
STATUS=$?
echo
if [ $STATUS -eq 0 ]; then
  echo "Setup complete. From now on, double-click 'Make Print PDF.command'."
else
  echo "Setup is nearly done; fix the item above (see 'How to use'), then run this again."
fi
read -r -p "Press Enter to close."
