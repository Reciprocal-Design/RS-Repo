# Make Print PDF

Turns pages exported from Figma into a print-ready **PDF/X-1a** for MOO, so
you don't need the old JPEG → InDesign route.

The script:

- opens as a simple page in your web browser: drag in the Figma export,
  check the pages, download the PDF
- splits two-page spreads into single pages, each with its own bleed
- converts the colour to **CMYK (Coated FOGRA39)**
- flattens transparency
- sets the trim and bleed boxes
- **checks the file** the way a printer's checker would, then tells you
  about anything that would be rejected

The defaults match the RS booklet: **A5 (148 × 210 mm), 3 mm bleed, no crop marks.**

---

## 1. One-time setup

**Where it lives:** Dropbox → `Branding/RS Branding 2026/_Resources/Claude Script/Booklet`.
Make sure Dropbox has finished syncing this folder before you start. Updates
arrive automatically through Dropbox.

**First person only (once for the whole team):** files added to Dropbox from
the web lose their "can be double-clicked" permission. Open **Terminal**, type
`chmod +x ` (with a space after it), drag both `.command` files from this
folder into the Terminal window, and press **Enter**. Dropbox passes that
permission on to everyone else's Mac.

**Everyone, on each Mac:**

1. Double-click **`Setup (run once).command`**. It installs Ghostscript (the
   PDF engine) and two Python libraries, then checks everything.
   - If macOS says the file *"can't be opened because it is from an
     unidentified developer"*, right-click it and choose **Open**, then **Open** again.
   - If it says you don't have permission to open it: open **Terminal**, type
     `chmod +x ` (with a space after it), drag both `.command` files into the
     window and press **Enter**. Then try again.
   - If you don't have Homebrew, the setup opens https://brew.sh. Install
     Homebrew from there, then run the setup again.
2. The colour profile is usually found automatically, because Adobe Creative
   Cloud installs `CoatedFOGRA39.icc`. If the check says it's missing, see
   [`profiles/README.md`](profiles/README.md).

## 2. Set up the Figma file (once per document)

| | Size in Figma (px) | Real size |
|---|---|---|
| Single page (cover, back cover) | **436.54 × 612.28** | 154 × 216 mm = A5 + 3 mm bleed |
| Two-page spread | **856.06 × 612.28** | 302 × 216 mm = 2 × A5 + 3 mm bleed |

Figma's PDF export uses 1 px = 1 pt, so these frame sizes come out at exactly
the right physical size. The current booklet frames already use them.

- **Bleed:** run backgrounds and full-bleed images right to the frame edge.
  The outer 3 mm (8.5 px) is cut off.
- **Safe area:** keep text and logos at least **23 px** from the frame edge,
  which is 5 mm inside the trim. On spreads, also keep them **23 px either side
  of the centre fold**.
- **Frame names set the page order.** Use `Cover`, `Spread 2`, `Spread 3`, …
  `Back Cover`. The script puts Cover first and Back Cover last, and orders
  everything else by the number in its name.
- **Page count must be a multiple of 4** for a stapled booklet. The script
  warns you if it isn't.
- **Colour:** design in RGB as usual; the script converts it. Bright RGB blues
  and greens print duller in CMYK, so check the PDF before you order.

## 3. Every time you print

1. **Export from Figma:** select all the page frames. In the right-hand panel,
   go to **Export**, set the format to **PDF** and click **Export _n_ layers**.
   Figma downloads a zip. You don't need to unzip it.
   - If Figma's PDF export fails, flatten the heaviest effect layers first
     (select them, then right-click → **Flatten** or **Rasterize selection**).
     The usual culprits are big background blurs and glows.
   - **Fallback:** export **PNG at 4x** instead. It works the same way, but text
     becomes pixels at about 290 dpi.
2. Double-click **`Make Print PDF.command`**. A Terminal window opens (leave it
   open) and the app opens in your web browser.
3. **Step 1 in the app:** drag the zip from Figma onto the page. PDFs, PNGs or
   a whole folder work too.
4. **Step 2:** check the pages. They're laid out like the printed booklet, with
   a pink line where the paper is cut. Use the arrows to fix the order if needed,
   and read any orange notes.
5. **Step 3:** type a file name and click **Make print PDF**. After a minute it
   shows the pages in print colours, lists anything to fix, and gives you a
   **Download** button.
6. Upload the downloaded PDF to MOO, check their on-screen proof, and order.
7. When you're done, close the browser tab and the Terminal window.

> Want a second opinion? Acrobat Pro → **Print Production → Preflight →
> PDF/X-1a → Verify compliance**.

---

## Good to know

**Effects get flattened.** PDF/X-1a doesn't allow transparency. Any page with
opacity, blurs, glows, shadows or blend modes is flattened into one CMYK image
at **400 dpi**, which is above MOO's 300 dpi, and the text on that page becomes
part of the image. Pages without effects keep their text as sharp vectors.

- For very small text, tick **Extra-sharp text** in the app's Settings (or use
  `--flatten-dpi 600` in Terminal).
- To keep the text as vectors on effect-heavy pages, use the Acrobat route. Run
  the script with `--keep-rgb`, open the `(RGB proof).pdf` it saves in Acrobat
  Pro, and go to **Print Production → Preflight → PDF/X-1a → Convert to
  PDF/X-1a (Coated FOGRA39)**. The pages, bleed and spreads are already done;
  Acrobat only does the colour conversion and flattening.

**Other sizes and products:** use the options below, e.g. an A4 flyer:
`--size A4 --not-booklet`.

## Options (for running it from Terminal, without the app)

In Terminal, type `~/.rs-print-pdf/bin/python ` and drag `make_print_pdf.py`
into the window, then add the export folder or PDF and any options:

```bash
~/.rs-print-pdf/bin/python make_print_pdf.py <export folder or PDF> [options]
```

| Option | What it does |
|---|---|
| `--out FILE` | Where to save (default: `<name> - PRINT.pdf` next to the input) |
| `--size A5` | Trim size of one page: `A5`, `A4`, `A6`, `DL` or `148x210` (mm) |
| `--bleed 3` | Bleed in mm on each side |
| `--profile FILE.icc` | Use a different CMYK profile |
| `--flatten-dpi 400` | Resolution for flattened effects |
| `--allow-no-bleed` | Accept pages without bleed (the bleed is filled white) |
| `--not-booklet` | Don't warn when the page count isn't a multiple of 4 |
| `--keep-rgb` | Also save the assembled RGB PDF (for proofing or the Acrobat route) |
| `--check-only FILE.pdf` | Only run the preflight check on an existing PDF |
| `--doctor` | Check that everything is installed |

## Troubleshooting

| Problem | Fix |
|---|---|
| "unidentified developer" | Right-click the `.command` file and choose **Open**. |
| "Permission denied" / "you don't have access privileges" | In Terminal, type `chmod +x `, drag both `.command` files in, press Enter. |
| "doesn't match the booklet size" | A frame is the wrong size. Check it against the table in section 2. |
| "looks like a page without bleed" | The frame is 148 × 210 mm. Make it 154 × 216 mm (436.54 × 612.28 px). |
| The app page says "expired" or stops responding | Close it and double-click `Make Print PDF.command` again. It also stops by itself after 45 minutes unused. |
| "below 250 dpi" | Re-export the PNGs at 4x, or use the PDF export instead. |
| "No FOGRA39 colour profile found" | See [`profiles/README.md`](profiles/README.md). |
| "Ghostscript is not installed" | Run the setup again, or in Terminal: `brew install ghostscript`. |
