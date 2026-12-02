#!/usr/bin/env python3
"""
Make Print PDF
==============

Turns pages exported from Figma into one print-ready PDF for MOO (or any
printer that asks for PDF/X-1a).

What it does, in order:
  1. Reads the files you give it: PDFs exported from Figma (best, keeps text
     sharp) or PNG/JPG exports (fallback). A folder works too.
  2. Works out the page order (Cover first, Back Cover last, the rest by
     the number in the file/frame name) and prints it so you can check it.
  3. Recognises single pages and two-page spreads, with or without bleed,
     and splits spreads into single pages, each with its own bleed.
  4. Converts everything to CMYK with the press profile (FOGRA39 by default),
     flattens transparency and writes a PDF/X-1a:2001 file with the trim and
     bleed boxes set, using Ghostscript.
  5. Runs a preflight check on the result and lists anything a printer
     would reject.

Run `python3 make_print_pdf.py --help` for all options. The defaults match the
Reciprocal Space A5 booklet printed at MOO: A5 trim, 3 mm bleed, no crop marks.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import glob
import io
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path

try:
    from pypdf import PdfReader, PdfWriter, Transformation
    from pypdf.generic import (
        ArrayObject,
        ContentStream,
        FloatObject,
        NumberObject,
        TextStringObject,
        DictionaryObject,
        IndirectObject,
        NameObject,
        RectangleObject,
        StreamObject,
    )
except ImportError:  # pragma: no cover - friendly message for the team
    sys.exit(
        "pypdf is not installed. Run the 'Setup (run once)' file in the Booklet folder,\n"
        "or: python3 -m pip install --user -r requirements.txt"
    )

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None  # only needed for PNG/JPG input

MM = 72.0 / 25.4  # points per millimetre


class PrintError(Exception):
    """A problem the person can fix; the message is shown as-is."""


def fail(msg: str):
    raise PrintError(msg)
HERE = Path(__file__).resolve().parent

# Paper sizes the --size option understands (width x height in mm, portrait).
SIZES = {
    "A4": (210.0, 297.0),
    "A5": (148.0, 210.0),
    "A6": (105.0, 148.0),
    "DL": (99.0, 210.0),
    "SQUARE148": (148.0, 148.0),
}

# Crop marks as InDesign draws them: 0.25 pt registration lines, 6 pt away
# from the trim and 15 pt long, so the page gets 21 pt (7.4 mm) of margin.
MARK_OFFSET = 6.0
MARK_LENGTH = 15.0
MARK_WEIGHT = 0.25

# Output types:
#   x4  - CMYK, PDF/X-4: keeps vectors, text and transparency sharp (default)
#   x1a - CMYK, PDF/X-1a: transparency is flattened into images (older standard)
#   rgb - keeps the Figma colours; the printer converts them to CMYK
FORMATS = {
    "x4": "CMYK, sharp (PDF/X-4)",
    "x1a": "CMYK, flattened (PDF/X-1a)",
    "rgb": "Screen colours (RGB), printer converts",
}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"}

# Where to look for a FOGRA39 profile if none is given. Adobe Creative Cloud
# installs CoatedFOGRA39.icc, so anyone with InDesign/Photoshop already has it.
PROFILE_SEARCH = [
    str(HERE / "profiles" / "*.icc"),
    str(HERE / "profiles" / "*.icm"),
    "/Library/Application Support/Adobe/Color/Profiles/Recommended/CoatedFOGRA39.icc",
    "/Library/Application Support/Adobe/Color/Profiles/Recommended/*FOGRA39*.icc",
    "/Library/Application Support/Adobe/Color/Profiles/*FOGRA39*.icc",
    "/Library/ColorSync/Profiles/*[Ff][Oo][Gg][Rr][Aa]39*.ic*",
    "/Library/ColorSync/Profiles/ISOcoated_v2*.icc",
    os.path.expanduser("~/Library/ColorSync/Profiles/*[Ff][Oo][Gg][Rr][Aa]39*.ic*"),
    os.path.expanduser("~/Library/ColorSync/Profiles/ISOcoated_v2*.icc"),
    r"C:\Program Files (x86)\Common Files\Adobe\Color\Profiles\Recommended\CoatedFOGRA39.icc",
    r"C:\Windows\System32\spool\drivers\color\*FOGRA39*.icc",
]


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def say(msg: str = "") -> None:
    print(msg, flush=True)


def warn(msg: str) -> None:
    print(f"  ! {msg}", flush=True)


def natural_key(text: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text)]


def order_key(name: str):
    """Cover first, back cover last, everything else by the numbers in its name."""
    low = name.lower()
    if "back" in low and "cover" in low:
        group = 2
    elif "cover" in low:
        group = 0
    else:
        group = 1
    return (group, natural_key(name))


def find_ghostscript() -> str:
    for name in ("gs", "gswin64c", "gswin32c"):
        path = shutil.which(name)
        if path:
            return path
    for path in ("/opt/homebrew/bin/gs", "/usr/local/bin/gs"):
        if os.path.exists(path):
            return path
    fail("Ghostscript is not installed. Run the 'Setup (run once)' file in the Booklet folder,\n"
         "or install it with:  brew install ghostscript")


def find_profile(explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit).expanduser()
        if not p.exists():
            fail(f"Colour profile not found: {p}")
        return p
    for pattern in PROFILE_SEARCH:
        hits = sorted(glob.glob(pattern))
        if hits:
            return Path(hits[0])
    fail(
        "No FOGRA39 colour profile found.\n"
        "  - If you have Adobe Creative Cloud, it should already be installed; check\n"
        "    /Library/Application Support/Adobe/Color/Profiles/Recommended/CoatedFOGRA39.icc\n"
        "  - Otherwise download 'ISO Coated v2 (ECI)' from https://www.eci.org\n"
        "    (Downloads > ICC profiles > eci_offset_2009) and put ISOcoated_v2_eci.icc\n"
        "    in the 'profiles' folder inside 'App files - do not open'.\n"
        "  - Or point to any profile with  --profile /path/to/profile.icc"
    )


def ps_string(text: str) -> str:
    """Escape text for a PostScript (...) string."""
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


# --------------------------------------------------------------------------
# Reading input pages
# --------------------------------------------------------------------------

@dataclass
class SourcePage:
    label: str          # e.g. "Spread 3.png" or "booklet.pdf p.4"
    page: object        # pypdf PageObject
    width: float        # in the page's own units (pt for PDFs, px for images)
    height: float
    dpi_note: str = ""  # for raster input: effective resolution at print size
    pixels: tuple[int, int] | None = None


def image_to_page(path: Path, quality: int):
    if Image is None:
        fail("Pillow is needed for PNG/JPG input. Run the setup file, or: python3 -m pip install --user pillow")
    with Image.open(path) as im:
        im.load()
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            flat = Image.new("RGB", im.size, (255, 255, 255))
            flat.paste(im, mask=im.split()[-1])
            im = flat
        elif im.mode == "CMYK":
            pass
        elif im.mode != "RGB":
            im = im.convert("RGB")
        buf = io.BytesIO()
        # 72 dpi so 1 px = 1 pt; the page gets scaled to print size later.
        im.save(buf, format="PDF", resolution=72.0, quality=quality, subsampling=0)
        size = im.size
    reader = PdfReader(io.BytesIO(buf.getvalue()))
    return reader.pages[0], size


def expand_inputs(inputs: list[str]) -> list[str]:
    """Accept paths dragged into Terminal (quoted or with escaped spaces)."""
    out: list[str] = []
    for raw in inputs:
        raw = raw.strip()
        if not raw:
            continue
        if Path(raw.strip("'\"")).expanduser().exists():
            out.append(raw.strip("'\""))
            continue
        try:
            parts = shlex.split(raw)
        except ValueError:
            parts = [raw]
        out.extend(parts)
    return out


def collect_sources(inputs: list[str], jpeg_quality: int, sort: bool = True) -> list[SourcePage]:
    files: list[Path] = []
    for raw in inputs:
        p = Path(raw.strip().strip("'\"")).expanduser()
        if p.is_dir():
            found = [f for f in p.iterdir()
                     if f.is_file() and not f.name.startswith(".")
                     and (f.suffix.lower() == ".pdf" or f.suffix.lower() in IMAGE_EXTS)]
            files.extend(found)
        elif p.is_file():
            files.append(p)
        else:
            fail(f"Not found: {p}")
    if not files:
        fail("No PDF or image files found in what you gave me.")

    if sort:
        files.sort(key=lambda f: order_key(f.stem))

    sources: list[SourcePage] = []
    for f in files:
        if f.suffix.lower() == ".pdf":
            reader = PdfReader(str(f))
            n = len(reader.pages)
            for i, page in enumerate(reader.pages):
                box = page.cropbox
                rot = int(page.get("/Rotate", 0) or 0) % 360
                if rot:
                    warn(f"{f.name} p.{i+1} is rotated {rot} degrees; rotation is ignored.")
                label = f.name if n == 1 else f"{f.name} p.{i+1}"
                sources.append(SourcePage(label, page, float(box.width), float(box.height)))
        else:
            page, (pw, ph) = image_to_page(f, jpeg_quality)
            sources.append(SourcePage(f.name, page, float(pw), float(ph), pixels=(pw, ph)))
    return sources


# --------------------------------------------------------------------------
# Working out what each source page is and building single pages
# --------------------------------------------------------------------------

@dataclass
class Layout:
    trim_w: float  # mm
    trim_h: float
    bleed: float
    marks: bool = True   # crop marks outside the bleed, like InDesign's export

    @property
    def slug(self) -> float:
        """Distance from the paper edge to the trim, in points."""
        return max(MARK_OFFSET + MARK_LENGTH, self.bleed * MM) if self.marks else self.bleed * MM

    def kinds(self):
        tw, th, b = self.trim_w, self.trim_h, self.bleed
        return {
            "page with bleed": (tw + 2 * b, th + 2 * b, 1, True),
            "page without bleed": (tw, th, 1, False),
            "spread with bleed": (2 * tw + 2 * b, th + 2 * b, 2, True),
            "spread without bleed": (2 * tw, th, 2, False),
        }


@dataclass
class OutPage:
    source: SourcePage
    kind: str
    half: int            # 0 = whole page / left half, 1 = right half
    has_bleed: bool
    notes: list[str] = field(default_factory=list)


def classify(src: SourcePage, layout: Layout, tolerance: float):
    ratio = src.width / src.height
    best = None
    for kind, (w, h, n, bleed) in layout.kinds().items():
        err = abs(ratio - w / h) / (w / h)
        if best is None or err < best[0]:
            best = (err, kind, w, h, n, bleed)
    err, kind, w, h, n, bleed = best
    if err > tolerance:
        exp = ", ".join(f"{k} {v[0]:g} x {v[1]:g} mm" for k, v in layout.kinds().items())
        fail(
            f"'{src.label}' is {src.width:.1f} x {src.height:.1f} "
            f"(ratio {ratio:.4f}), which doesn't match the booklet size.\n"
            f"Expected the shape of one of: {exp}.\n"
            f"Check the frame size in Figma, or the --size/--bleed options."
        )
    return kind, w, h, n, bleed


def crop_marks(layout: Layout, out_w: float, out_h: float) -> bytes:
    """InDesign-style crop marks: a white knock-out line under a registration line."""
    sl = layout.slug
    tw, th = layout.trim_w * MM, layout.trim_h * MM
    x0, x1, y0, y1 = sl, sl + tw, sl, sl + th
    near, far = MARK_OFFSET, MARK_OFFSET + MARK_LENGTH
    segs = []
    for x, sign in ((x0, -1), (x1, 1)):          # horizontal marks, left and right
        for y in (y0, y1):
            segs.append((x + sign * near, y, x + sign * far, y))
    for y, sign in ((y0, -1), (y1, 1)):          # vertical marks, bottom and top
        for x in (x0, x1):
            segs.append((x, y + sign * near, x, y + sign * far))
    path = " ".join(f"{a:.3f} {b:.3f} m {c:.3f} {d:.3f} l" for a, b, c, d in segs)
    return (f"q 0 0 0 0 K 1.25 w 0 J {path} S "
            f"1 1 1 1 K {MARK_WEIGHT} w {path} S Q\n").encode()


def finish_page(page, writer, layout: Layout, out_w: float, out_h: float) -> None:
    """Clip the artwork to the bleed and add crop marks outside it."""
    inset = layout.slug - layout.bleed * MM
    data = page.get_contents().get_data() if page.get_contents() is not None else b""
    clip = (f"q {inset:.3f} {inset:.3f} {out_w - 2 * inset:.3f} {out_h - 2 * inset:.3f} re W n\n").encode()
    body = clip + data + b"\nQ\n"
    if layout.marks:
        body += crop_marks(layout, out_w, out_h)
    stream = StreamObject()
    stream.set_data(body)
    page[NameObject("/Contents")] = writer._add_object(stream)


def build_pages(sources, layout: Layout, tolerance: float, allow_no_bleed: bool,
                min_dpi: float) -> tuple[PdfWriter, list[OutPage], int]:
    tw, th, b = layout.trim_w * MM, layout.trim_h * MM, layout.bleed * MM
    sl = layout.slug                      # paper edge to trim
    out_w, out_h = tw + 2 * sl, th + 2 * sl
    inset = sl - b                        # paper edge to bleed

    writer = PdfWriter()
    plan: list[OutPage] = []
    problems = 0

    for src in sources:
        kind, phys_w, phys_h, halves, has_bleed = classify(src, layout, tolerance)

        if not has_bleed and not allow_no_bleed:
            fail(f"'{src.label}' looks like a {kind} ({layout.trim_w:g} x {layout.trim_h:g} mm per page).\n"
                 f"Printers need {layout.bleed:g} mm of bleed. In Figma, make the frame "
                 f"{layout.trim_w + 2*layout.bleed:g} x {layout.trim_h + 2*layout.bleed:g} mm "
                 f"({(layout.trim_w + 2*layout.bleed)*MM:.2f} x {(layout.trim_h + 2*layout.bleed)*MM:.2f} px)\n"
                 "with the background running to the edge, or allow pages without bleed\n"
                 "(app: Settings > Allow pages without bleed; Terminal: --allow-no-bleed)\n"
                 "The bleed will then be white and may show after trimming.")

        # Uniform scale that maps the source onto its physical size (in pt).
        sx = phys_w * MM / src.width
        sy = phys_h * MM / src.height
        scale = max(sx, sy)  # cover; any tiny rounding difference is trimmed off
        placed_w, placed_h = src.width * scale, src.height * scale
        # Centre if there is a rounding difference.
        cx = (phys_w * MM - placed_w) / 2
        cy = (phys_h * MM - placed_h) / 2

        dpi_note = ""
        if src.pixels:
            dpi = src.pixels[0] / (phys_w / 25.4)
            dpi_note = f"{dpi:.0f} dpi"
            if dpi < min_dpi:
                problems += 1
                dpi_note += f"  <-- low (MOO asks for 300; export from Figma at 4x)"

        box = src.page.cropbox
        for half in range(halves):
            # x0: where this output page starts, in the physical space of the source.
            x0 = half * tw
            off_x = inset + (0.0 if has_bleed else b)
            off_y = inset + (0.0 if has_bleed else b)
            page = writer.add_blank_page(width=out_w, height=out_h)
            t = (Transformation()
                 .translate(-float(box.left), -float(box.bottom))
                 .scale(scale, scale)
                 .translate(cx + off_x - x0, cy + off_y))
            page.merge_transformed_page(src.page, t, over=True, expand=False)
            finish_page(page, writer, layout, out_w, out_h)
            page.trimbox = RectangleObject([sl, sl, sl + tw, sl + th])
            page.bleedbox = RectangleObject([inset, inset, out_w - inset, out_h - inset])
            op = OutPage(src, kind, half, has_bleed)
            if dpi_note:
                op.notes.append(dpi_note)
            if not has_bleed:
                op.notes.append("no bleed (white edge)")
            plan.append(op)
    return writer, plan, problems


# --------------------------------------------------------------------------
# Ghostscript: CMYK + PDF/X-1a
# --------------------------------------------------------------------------

PDFX_TEMPLATE = """%!
% Generated by make_print_pdf.py
[ /GTS_PDFXVersion (PDF/X-1:2001)
  /GTS_PDFXConformance (PDF/X-1a:2001)
  /Title ({title})
  /Creator (Figma)
  /Producer (make_print_pdf.py + Ghostscript)
  /Trapped /False
/DOCINFO pdfmark

[/_objdef {{icc_PDFX}} /type /stream /OBJ pdfmark
[{{icc_PDFX}} << /N 4 >> /PUT pdfmark
[{{icc_PDFX}} ({icc}) (r) file /PUT pdfmark

[/_objdef {{OutputIntent_PDFX}} /type /dict /OBJ pdfmark
[{{OutputIntent_PDFX}} <<
  /Type /OutputIntent
  /S /GTS_PDFX
  /OutputCondition ({condition})
  /OutputConditionIdentifier ({identifier})
  /Info ({info})
  /RegistryName (http://www.color.org)
  /DestOutputProfile {{icc_PDFX}}
>> /PUT pdfmark
[{{Catalog}} <</OutputIntents [ {{OutputIntent_PDFX}} ]>> /PUT pdfmark
"""


def profile_identity(profile: Path):
    name = profile.name.lower()
    if "fogra39" in name or "isocoated_v2" in name or "iso coated v2" in name:
        return ("FOGRA39", "Offset commercial and specialty printing according to ISO 12647-2:2004 / Amd 1, "
                "paper type 1 or 2 (gloss or matte coated offset paper, 115 g/m2), screen ruling 60/cm",
                "Coated FOGRA39 (ISO 12647-2:2004)")
    if "fogra51" in name or "psocoated_v3" in name:
        return ("FOGRA51", "Offset printing on PS1 premium coated paper (ISO 12647-2:2013)",
                "PSO Coated v3 (FOGRA51)")
    return ("Custom", profile.stem, profile.stem)


def run_ghostscript(gs: str, src_pdf: Path, out_pdf: Path, profile: Path, title: str,
                    flatten_dpi: int, layout: Layout, fmt: str = "x4") -> None:
    """Make the print file in the chosen format (see FORMATS)."""
    if fmt == "rgb":
        finish_pdf(src_pdf, out_pdf, title, layout, profile=None)
        return
    if fmt == "x4":
        with tempfile.TemporaryDirectory() as tmp:
            cmyk = Path(tmp) / "cmyk.pdf"
            # Newer Ghostscript (10.06+) refuses to read a profile from another folder in
            # SAFER mode ("Permission denied"), so work on a copy, as the X-1a route does.
            icc_copy = Path(tmp) / "output_intent.icc"
            shutil.copyfile(profile, icc_copy)
            cmd = [
                gs, "-q", "-dBATCH", "-dNOPAUSE", "-dNOSAFER",
                "-sDEVICE=pdfwrite",
                "-dCompatibilityLevel=1.6",        # PDF/X-4: transparency stays live
                "-dPDFSETTINGS=/prepress",
                "-sColorConversionStrategy=CMYK",
                "-sProcessColorModel=DeviceCMYK",
                f"-sOutputICCProfile={icc_copy}",
                "-dRenderIntent=1", "-dBlackPtComp=1",
                "-dEmbedAllFonts=true", "-dSubsetFonts=true",
                "-dAutoRotatePages=/None",
                "-dDownsampleColorImages=false", "-dDownsampleGrayImages=false",
                "-dDownsampleMonoImages=false",
                "-dAutoFilterColorImages=false", "-sColorImageFilter=DCTEncode",
                "-dAutoFilterGrayImages=false", "-sGrayImageFilter=DCTEncode",
                f"-sOutputFile={cmyk}",
                "-c", "<< /ColorImageDict << /QFactor 0.15 /Blend 1 /HSamples [1 1 1 1] /VSamples [1 1 1 1] >> "
                      "/GrayImageDict << /QFactor 0.15 /Blend 1 /HSamples [1 1 1 1] /VSamples [1 1 1 1] >> "
                      ">> setdistillerparams",
                "-f", str(src_pdf),
            ]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0 or not cmyk.exists():
                noise = [l for l in (res.stdout + res.stderr).splitlines() if l.strip()]
                fail("Ghostscript failed:\n" + "\n".join("    " + l for l in noise[-30:]))
            finish_pdf(cmyk, out_pdf, title, layout, profile=profile, boxes_from=src_pdf)
        return
    ident, condition, info = profile_identity(profile)
    sl, b = layout.slug, layout.bleed * MM
    with tempfile.TemporaryDirectory() as tmp:
        # Ghostscript reads the profile through PostScript; a plain path avoids quoting trouble.
        icc_copy = Path(tmp) / "output_intent.icc"
        shutil.copyfile(profile, icc_copy)
        pdfx_def = Path(tmp) / "pdfx_def.ps"
        pdfx_def.write_text(PDFX_TEMPLATE.format(
            title=ps_string(title), icc=ps_string(str(icc_copy)),
            condition=ps_string(condition), identifier=ps_string(ident), info=ps_string(info)))

        cmd = [
            gs, "-q", "-dBATCH", "-dNOPAUSE", "-dNOSAFER",
            "-sDEVICE=pdfwrite",
            "-dPDFX",
            "-dCompatibilityLevel=1.3",          # PDF/X-1a = PDF 1.3: no transparency
            "-dPDFSETTINGS=/prepress",
            f"-r{flatten_dpi}",                   # resolution used when flattening transparency
            "-sColorConversionStrategy=CMYK",
            "-sProcessColorModel=DeviceCMYK",
            f"-sOutputICCProfile={icc_copy}",
            "-dRenderIntent=1",                   # relative colorimetric
            "-dBlackPtComp=1",                    # black point compensation, as InDesign/Acrobat do
            "-dOverrideICC=false",
            "-dEmbedAllFonts=true", "-dSubsetFonts=true",
            "-dAutoRotatePages=/None",
            "-dDownsampleColorImages=false",
            "-dDownsampleGrayImages=false",
            "-dDownsampleMonoImages=false",
            "-dAutoFilterColorImages=false", "-sColorImageFilter=DCTEncode",
            "-dAutoFilterGrayImages=false", "-sGrayImageFilter=DCTEncode",
            f"-sOutputFile={out_pdf}",
            "-c", "<< /ColorImageDict << /QFactor 0.15 /Blend 1 /HSamples [1 1 1 1] /VSamples [1 1 1 1] >> "
                  "/GrayImageDict << /QFactor 0.15 /Blend 1 /HSamples [1 1 1 1] /VSamples [1 1 1 1] >> "
                  f"/PDFXTrimBoxToMediaBoxOffset [{sl:.3f} {sl:.3f} {sl:.3f} {sl:.3f}] "
                  f"/PDFXBleedBoxToTrimBoxOffset [{b:.3f} {b:.3f} {b:.3f} {b:.3f}] "
                  ">> setdistillerparams",
            "-f", str(pdfx_def), str(src_pdf),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        noise = [l for l in (res.stdout + res.stderr).splitlines() if l.strip()]
        if res.returncode != 0 or not out_pdf.exists():
            fail("Ghostscript failed:\n" + "\n".join("    " + l for l in noise[-30:]))
        for line in noise[:10]:
            warn("Ghostscript: " + line)


XMP_TEMPLATE = """<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about=""
    xmlns:pdfxid="http://www.npes.org/pdfx/ns/id/"
    xmlns:pdfx="http://ns.adobe.com/pdfx/1.3/"
    xmlns:xmp="http://ns.adobe.com/xap/1.0/"
    xmlns:xmpMM="http://ns.adobe.com/xap/1.0/mm/"
    xmlns:dc="http://purl.org/dc/elements/1.1/"
    xmlns:pdf="http://ns.adobe.com/pdf/1.3/">
   <pdfxid:GTS_PDFXVersion>PDF/X-4</pdfxid:GTS_PDFXVersion>
   <pdfx:GTS_PDFXVersion>PDF/X-4</pdfx:GTS_PDFXVersion>
   <xmp:CreateDate>{date}</xmp:CreateDate>
   <xmp:ModifyDate>{date}</xmp:ModifyDate>
   <xmp:MetadataDate>{date}</xmp:MetadataDate>
   <xmp:CreatorTool>Figma + make_print_pdf.py</xmp:CreatorTool>
   <xmpMM:DocumentID>uuid:{doc}</xmpMM:DocumentID>
   <xmpMM:InstanceID>uuid:{inst}</xmpMM:InstanceID>
   <xmpMM:VersionID>1</xmpMM:VersionID>
   <xmpMM:RenditionClass>default</xmpMM:RenditionClass>
   <dc:format>application/pdf</dc:format>
   <dc:title><rdf:Alt><rdf:li xml:lang="x-default">{title}</rdf:li></rdf:Alt></dc:title>
   <pdf:Producer>make_print_pdf.py</pdf:Producer>
   <pdf:Trapped>False</pdf:Trapped>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>"""


def finish_pdf(src: Path, out: Path, title: str, layout: Layout, profile: Path | None,
               boxes_from: Path | None = None) -> None:
    """Set the page boxes and, for CMYK, the PDF/X-4 output intent and metadata."""
    from xml.sax.saxutils import escape
    reader = PdfReader(str(src))
    writer = PdfWriter(clone_from=reader)
    boxes = PdfReader(str(boxes_from)).pages if boxes_from else reader.pages
    for page, ref in zip(writer.pages, boxes):
        for key in ("/MediaBox", "/TrimBox", "/BleedBox"):
            if key in ref:
                page[NameObject(key)] = RectangleObject(ref[key])
        page[NameObject("/CropBox")] = RectangleObject(ref["/MediaBox"])
        if "/ArtBox" in page:
            del page["/ArtBox"]
    now = _dt.datetime.now(_dt.timezone.utc)
    pdf_date = now.strftime("D:%Y%m%d%H%M%S+00'00'")
    info = {"/Title": title, "/Producer": "make_print_pdf.py",
            "/Creator": "Figma + make_print_pdf.py", "/CreationDate": pdf_date, "/ModDate": pdf_date}
    if profile is not None:
        ident, condition, desc = profile_identity(profile)
        icc = StreamObject()
        icc.set_data(profile.read_bytes())
        icc[NameObject("/N")] = NumberObject(4)
        intent = DictionaryObject({
            NameObject("/Type"): NameObject("/OutputIntent"),
            NameObject("/S"): NameObject("/GTS_PDFX"),
            NameObject("/OutputCondition"): TextStringObject(condition),
            NameObject("/OutputConditionIdentifier"): TextStringObject(ident),
            NameObject("/Info"): TextStringObject(desc),
            NameObject("/RegistryName"): TextStringObject("http://www.color.org"),
            NameObject("/DestOutputProfile"): writer._add_object(icc),
        })
        writer._root_object[NameObject("/OutputIntents")] = ArrayObject([writer._add_object(intent)])
        info["/GTS_PDFXVersion"] = "PDF/X-4"
        xmp = StreamObject()
        xmp.set_data(XMP_TEMPLATE.format(
            date=now.strftime("%Y-%m-%dT%H:%M:%S+00:00"), doc=uuid.uuid4(), inst=uuid.uuid4(),
            title=escape(title)).encode("utf-8"))
        xmp[NameObject("/Type")] = NameObject("/Metadata")
        xmp[NameObject("/Subtype")] = NameObject("/XML")
        writer._root_object[NameObject("/Metadata")] = writer._add_object(xmp)
    writer.add_metadata(info)
    writer._info.get_object()[NameObject("/Trapped")] = NameObject("/False")
    writer.pdf_header = "%PDF-1.6"
    with open(out, "wb") as fh:
        writer.write(fh)


def render_thumbnails(gs: str, pdf: Path, out_dir: Path, prefix: str, dpi: int = 24) -> list[Path]:
    """Render every page of a PDF to small PNGs (for previews)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob(f"{prefix}-*.png"):
        old.unlink()
    cmd = [gs, "-q", "-dBATCH", "-dNOPAUSE", "-dSAFER", "-sDEVICE=png16m",
           f"-r{dpi}", "-dTextAlphaBits=4", "-dGraphicsAlphaBits=4",
           f"-sOutputFile={out_dir / (prefix + '-%03d.png')}", str(pdf)]
    subprocess.run(cmd, capture_output=True, text=True)
    return sorted(out_dir.glob(f"{prefix}-*.png"))


# --------------------------------------------------------------------------
# Preflight: check the finished file the way a printer's checker would
# --------------------------------------------------------------------------

RGB_SPACES = {"/DeviceRGB", "/CalRGB", "/Lab"}
RGB_OPS = re.compile(rb"(?<![A-Za-z])(rg|RG)(?![A-Za-z])")


def _resolve(obj):
    return obj.get_object() if isinstance(obj, IndirectObject) else obj


def _colorspace_problem(cs) -> str | None:
    cs = _resolve(cs)
    if isinstance(cs, NameObject):
        return str(cs) if str(cs) in RGB_SPACES else None
    if isinstance(cs, ArrayObject) and cs:
        family = str(_resolve(cs[0]))
        if family in RGB_SPACES:
            return family
        if family == "/ICCBased":
            n = _resolve(cs[1]).get("/N")
            return f"ICC-based colour (N={n})" if n is not None else "ICC-based colour"
        if family in ("/Indexed",) and len(cs) > 1:
            return _colorspace_problem(cs[1])
        if family in ("/Separation", "/DeviceN") and len(cs) > 2:
            return _colorspace_problem(cs[2])
    return None


def preflight(path: Path, layout: Layout, booklet: bool, fmt: str = "x4") -> list[str]:
    issues: list[str] = []
    with open(path, "rb") as fh:
        header = fh.read(8)
    reader = PdfReader(str(path))
    root = reader.trailer["/Root"]
    info = reader.metadata or {}
    intents = _resolve(root.get("/OutputIntents"))
    has_intent = bool(intents) and any(str(_resolve(i).get("/S")) == "/GTS_PDFX" for i in intents)
    if fmt == "x1a":
        if not header.startswith(b"%PDF-1.3"):
            issues.append(f"PDF version is {header.decode(errors='replace').strip()}, PDF/X-1a needs 1.3")
        if str(info.get("/GTS_PDFXVersion", "")) != "PDF/X-1:2001":
            issues.append("GTS_PDFXVersion is not 'PDF/X-1:2001'")
    elif fmt == "x4":
        version = header.decode(errors="replace").strip()
        if version not in ("%PDF-1.3", "%PDF-1.4", "%PDF-1.5", "%PDF-1.6"):
            issues.append(f"PDF version is {version}, PDF/X-4 allows up to 1.6")
        meta = _resolve(root.get("/Metadata"))
        if meta is None or b"PDF/X-4" not in meta.get_data():
            issues.append("PDF/X-4 metadata missing")
    if fmt in ("x1a", "x4") and not has_intent:
        issues.append("no PDF/X output intent")

    n = len(reader.pages)
    if booklet and n % 4:
        add, remove = 4 - n % 4, n % 4
        issues.append(f"{n} pages: a stapled booklet needs a multiple of 4 "
                      f"(add {add} or remove {remove} page{'s' if remove > 1 else ''}, "
                      f"e.g. {n + add} or {n - remove} pages)")

    seen = set()
    rgb_hits, transp_hits, font_hits = set(), set(), set()

    def scan_resources(res, pno):
        res = _resolve(res)
        if not res or id(res) in seen:
            return
        seen.add(id(res))
        for cs in (_resolve(res.get("/ColorSpace")) or {}).values():
            prob = _colorspace_problem(cs)
            if prob:
                rgb_hits.add((pno, prob))
        for gsd in (_resolve(res.get("/ExtGState")) or {}).values():
            gsd = _resolve(gsd)
            smask = gsd.get("/SMask")
            if smask is not None and str(_resolve(smask)) != "/None":
                transp_hits.add((pno, "soft mask"))
            for key in ("/CA", "/ca"):
                if key in gsd and float(gsd[key]) < 1:
                    transp_hits.add((pno, "opacity below 100%"))
            bm = gsd.get("/BM")
            if bm is not None and str(_resolve(bm)) not in ("/Normal", "/Compatible"):
                transp_hits.add((pno, f"blend mode {bm}"))
        for font in (_resolve(res.get("/Font")) or {}).values():
            font = _resolve(font)
            sub = font.get("/Subtype")
            if sub == "/Type3":
                continue
            desc = font.get("/FontDescriptor")
            if sub == "/Type0":
                desc = _resolve(_resolve(font["/DescendantFonts"])[0]).get("/FontDescriptor")
            desc = _resolve(desc)
            if not desc or not any(k in desc for k in ("/FontFile", "/FontFile2", "/FontFile3")):
                font_hits.add((pno, str(font.get("/BaseFont", "?"))))
        for xo in (_resolve(res.get("/XObject")) or {}).values():
            xo = _resolve(xo)
            if xo.get("/Subtype") == "/Image":
                prob = _colorspace_problem(xo.get("/ColorSpace"))
                if prob:
                    rgb_hits.add((pno, f"image in {prob}"))
                if "/SMask" in xo:
                    transp_hits.add((pno, "image with transparency"))
            elif xo.get("/Subtype") == "/Form":
                if "/Group" in xo:
                    transp_hits.add((pno, "transparency group"))
                scan_content(xo.get_data(), pno)
                scan_resources(xo.get("/Resources"), pno)
        for pat in (_resolve(res.get("/Pattern")) or {}).values():
            pat = _resolve(pat)
            sh = _resolve(pat.get("/Shading"))
            if sh:
                prob = _colorspace_problem(sh.get("/ColorSpace"))
                if prob:
                    rgb_hits.add((pno, f"gradient in {prob}"))
            if "/Resources" in pat:
                scan_resources(pat["/Resources"], pno)
        for sh in (_resolve(res.get("/Shading")) or {}).values():
            prob = _colorspace_problem(_resolve(sh).get("/ColorSpace"))
            if prob:
                rgb_hits.add((pno, f"gradient in {prob}"))

    def scan_content(data: bytes, pno):
        if RGB_OPS.search(data):
            rgb_hits.add((pno, "RGB colour in page content"))

    want_w, want_h = layout.trim_w, layout.trim_h
    for pno, page in enumerate(reader.pages, start=1):
        trim = page.get("/TrimBox")
        bleed = page.get("/BleedBox")
        if trim is None:
            issues.append(f"page {pno}: no TrimBox")
        else:
            t = RectangleObject(_resolve(trim))
            w, h = float(t.width) / MM, float(t.height) / MM
            if abs(w - want_w) > 0.5 or abs(h - want_h) > 0.5:
                issues.append(f"page {pno}: trim is {w:.1f} x {h:.1f} mm, expected {want_w:g} x {want_h:g} mm")
        if bleed is None:
            issues.append(f"page {pno}: no BleedBox")
        if "/Group" in page:
            transp_hits.add((pno, "page transparency group"))
        contents = page.get_contents()
        if contents is not None:
            scan_content(contents.get_data(), pno)
        scan_resources(page.get("/Resources"), pno)

    def summarise(hits, what):
        if not hits:
            return
        pages = sorted({p for p, _ in hits})
        kinds = sorted({k for _, k in hits})
        issues.append(f"{what} on page(s) {', '.join(map(str, pages))}: {'; '.join(kinds)}")

    if fmt != "rgb":
        summarise(rgb_hits, "non-CMYK colour")
    if fmt == "x1a":
        summarise(transp_hits, "transparency (not allowed in PDF/X-1a)")
    summarise(font_hits, "fonts not embedded")
    return issues


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def parse_size(text: str):
    key = text.upper().replace(" ", "")
    if key in SIZES:
        return SIZES[key]
    m = re.fullmatch(r"(\d+(?:\.\d+)?)X(\d+(?:\.\d+)?)", key)
    if not m:
        raise argparse.ArgumentTypeError("use a name (A5, A4...) or WIDTHxHEIGHT in mm, e.g. 148x210")
    return float(m.group(1)), float(m.group(2))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Make a print-ready PDF/X-1a (CMYK, bleed, trim box) from Figma exports.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Example:\n  python3 make_print_pdf.py ~/Desktop/booklet-export.pdf\n"
               "  python3 make_print_pdf.py ~/Desktop/PNG --out 'RS Booklet print.pdf'",
    )
    ap.add_argument("inputs", nargs="*", help="Figma PDF export(s), PNG/JPG files, or a folder of them")
    ap.add_argument("--out", "-o", help="output file (default: '<name> - PRINT.pdf' next to the input)")
    ap.add_argument("--size", type=parse_size, default=SIZES["A5"],
                    help="trim size of ONE page: A5 (default), A4, A6, DL or e.g. 148x210 (mm)")
    ap.add_argument("--bleed", type=float, default=3.0, help="bleed in mm on each side (default 3)")
    ap.add_argument("--profile", help="CMYK ICC profile (default: FOGRA39, found automatically)")
    ap.add_argument("--flatten-dpi", type=int, default=400,
                    help="resolution for flattened transparency, e.g. blurs/glows (default 400)")
    ap.add_argument("--jpeg-quality", type=int, default=95, help="quality for PNG/JPG input (default 95)")
    ap.add_argument("--format", choices=list(FORMATS), default="x4",
                    help="x4 = CMYK PDF/X-4, sharp (default); x1a = CMYK PDF/X-1a, flattened; "
                         "rgb = keep Figma colours")
    ap.add_argument("--no-marks", action="store_true", help="leave out the crop marks")
    ap.add_argument("--allow-no-bleed", action="store_true",
                    help="accept pages without bleed (the bleed is filled white)")
    ap.add_argument("--not-booklet", action="store_true",
                    help="don't warn when the page count isn't a multiple of 4")
    ap.add_argument("--check-only", action="store_true",
                    help="only run the preflight check on an existing PDF")
    ap.add_argument("--keep-rgb", action="store_true",
                    help="also save the assembled RGB PDF (useful for screen proofing)")
    ap.add_argument("--open", action="store_true", help="open the finished PDF when done (macOS)")
    ap.add_argument("--doctor", action="store_true", help="check that everything needed is installed")
    args = ap.parse_args(argv)

    if args.doctor:
        say(f"Python      {sys.version.split()[0]}  OK")
        say("pypdf       OK")
        say("Pillow      " + ("OK" if Image is not None else "missing (only needed for PNG/JPG input)"))
        gs = find_ghostscript()
        ver = subprocess.run([gs, "--version"], capture_output=True, text=True).stdout.strip()
        say(f"Ghostscript {ver}  OK ({gs})")
        say(f"Profile     {find_profile(args.profile)}  OK")
        return 0

    args.inputs = expand_inputs(args.inputs)
    if not args.inputs:
        ap.error("give me a Figma PDF export, image files or a folder")

    layout = Layout(args.size[0], args.size[1], args.bleed, marks=not args.no_marks)

    if args.check_only:
        for f in args.inputs:
            p = Path(f.strip().strip("'\"")).expanduser()
            say(f"Checking {p.name}")
            issues = preflight(p, layout, not args.not_booklet, args.format)
            for i in issues:
                warn(i)
            say("  OK: no problems found." if not issues else f"  {len(issues)} problem(s).")
        return 0

    gs = find_ghostscript()
    profile = find_profile(args.profile)
    say(f"Output: {FORMATS[args.format]}{', crop marks' if layout.marks else ''}")

    say(f"Trim {layout.trim_w:g} x {layout.trim_h:g} mm, bleed {layout.bleed:g} mm, profile: {profile.name}")
    say("Reading files...")
    sources = collect_sources(args.inputs, args.jpeg_quality)
    writer, plan, dpi_problems = build_pages(sources, layout, 0.0035, args.allow_no_bleed, 250)

    say("\nPage order (check this):")
    for i, op in enumerate(plan, start=1):
        part = "" if op.kind.startswith("page") else (" (left)" if op.half == 0 else " (right)")
        extra = f"   [{', '.join(op.notes)}]" if op.notes else ""
        say(f"  {i:>3}  {op.source.label}{part}{extra}")

    first = Path(args.inputs[0].strip().strip("'\"")).expanduser()
    stem = first.stem if first.is_file() else first.name
    out = Path(args.out).expanduser() if args.out else first.parent / f"{stem} - PRINT.pdf"
    if out.suffix.lower() != ".pdf":
        out = out.with_suffix(".pdf")

    with tempfile.TemporaryDirectory() as tmp:
        rgb = Path(tmp) / "assembled_rgb.pdf"
        writer.add_metadata({"/Title": stem})
        with open(rgb, "wb") as fh:
            writer.write(fh)
        if args.keep_rgb:
            shutil.copyfile(rgb, out.with_name(out.stem + " (RGB proof).pdf"))
        say(f"\nMaking the print file ({len(plan)} pages, this can take a minute)...")
        run_ghostscript(gs, rgb, out, profile, stem, args.flatten_dpi, layout, args.format)

    size_mb = out.stat().st_size / 1e6
    say(f"\nSaved: {out}  ({size_mb:.1f} MB)")

    say("\nPreflight check:")
    issues = preflight(out, layout, not args.not_booklet, args.format)
    if dpi_problems:
        issues.append(f"{dpi_problems} image file(s) below 250 dpi at print size (see page list)")
    for i in issues:
        warn(i)
    if not issues:
        say(f"  OK: {FORMATS[args.format]}, fonts embedded, trim and bleed set.")
    say("\nBefore ordering: open the PDF, check the page order and colours, then upload to MOO.")
    if args.open and sys.platform == "darwin":
        subprocess.run(["open", str(out)])
    return 1 if issues else 0


def cli() -> int:
    try:
        return main()
    except PrintError as e:
        print(f"\n{e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(cli())
