#!/bin/bash
# Double-click to turn a Figma export into a print-ready PDF/X-1a for MOO (macOS).
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"  # Homebrew, when opened by double-click
PY="$HOME/.rs-print-pdf/bin/python"
if [ ! -x "$PY" ]; then
  echo "First-time setup is needed: double-click 'Setup (run once).command' in this folder."
  read -r -p "Press Enter to close."
  exit 1
fi

echo "== Make Print PDF (A5, 3 mm bleed, CMYK FOGRA39, PDF/X-1a) =="
echo
echo "Drag your Figma export into this window and press Enter."
echo "  - the PDF exported from Figma, or"
echo "  - the folder of PNG/JPG pages"
echo
read -r -p "> " INPUT
echo

"$PY" make_print_pdf.py "$INPUT" --open
STATUS=$?
echo
if [ $STATUS -ne 0 ]; then
  echo "Finished WITH WARNINGS - read the lines marked '!' above before uploading."
fi
read -r -p "Press Enter to close."
