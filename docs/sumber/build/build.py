"""Build the learning-path PDF from restricted Markdown in ../content."""
import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Flowable, Frame,
                                PageBreak, PageTemplate, Paragraph, Spacer, Table,
                                TableStyle)
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parent.parent
FONTS = Path("C:/Windows/Fonts")
for name, file in [("Arial", "arial.ttf"), ("Arial-Bold", "arialbd.ttf"),
                   ("Arial-Italic", "ariali.ttf"), ("Arial-BoldItalic", "arialbi.ttf"),
                   ("Mono", "consola.ttf"), ("Mono-Bold", "consolab.ttf")]:
    pdfmetrics.registerFont(TTFont(name, str(FONTS / file)))
pdfmetrics.registerFontFamily("Arial", normal="Arial", bold="Arial-Bold",
                              italic="Arial-Italic", boldItalic="Arial-BoldItalic")
pdfmetrics.registerFontFamily("Mono", normal="Mono", bold="Mono-Bold",
                              italic="Mono", boldItalic="Mono-Bold")

# Palette taken from the original document.
INK = colors.HexColor("#243746")
NAVY = colors.HexColor("#12304a")
TEAL = colors.HexColor("#176b87")
SUB = colors.HexColor("#24465f")
LINK = "#087e9b"
MUTED = colors.HexColor("#526575")
GRID = colors.HexColor("#d5e0e6")
ZEBRA = colors.HexColor("#f3f7f9")
CALLOUT_BG = colors.HexColor("#eef5f8")
CALLOUT_LINE = colors.HexColor("#c7dce6")
WARN_BG = colors.HexColor("#fdf4e3")
WARN_LINE = colors.HexColor("#e3c280")
BOX = colors.HexColor("#557184")
LABEL_BG = colors.HexColor("#e2edf2")

PAGE_W, PAGE_H = A4
MARGIN_X = 56.7
CONTENT_W = PAGE_W - 2 * MARGIN_X


def style(name, **kw):
    base = dict(fontName="Arial", fontSize=9.2, leading=13.4, textColor=INK)
    base.update(kw)
    return ParagraphStyle(name, **base)


BODY = style("body", spaceAfter=6)
H1 = style("h1", fontName="Arial-Bold", fontSize=18, leading=23, textColor=NAVY,
           spaceAfter=10, keepWithNext=1)
H2 = style("h2", fontName="Arial-Bold", fontSize=15, leading=20, textColor=TEAL,
           spaceBefore=4, spaceAfter=8, keepWithNext=1)
H3 = style("h3", fontName="Arial-Bold", fontSize=11.5, leading=15, textColor=TEAL,
           spaceBefore=10, spaceAfter=6, keepWithNext=1)
H4 = style("h4", fontName="Arial-Bold", fontSize=10, leading=14, textColor=SUB,
           spaceBefore=7, spaceAfter=4, keepWithNext=1)
BULLET = style("bullet", leftIndent=14, bulletIndent=3, spaceAfter=3)
NUMBER = style("number", leftIndent=18, bulletIndent=2, spaceAfter=3)
CHECK = style("check")
CELL = style("cell", fontSize=8.2, leading=11)
CELL_H = style("cellh", fontName="Arial-Bold", fontSize=8.2, leading=11,
               textColor=colors.white)
CALL = style("call", fontSize=8.8, leading=12.6)


def inline(text):
    """Convert the inline subset (code, bold, links) to ReportLab markup."""
    keep = []

    def stash(html):
        keep.append(html)
        return "\x00%d\x00" % (len(keep) - 1)

    def code(m):
        return stash('<font face="Mono" size="-0.2">%s</font>' % escape(m.group(1)))

    def link(m):
        label = restore(bold(escape(m.group(1))))
        url = escape(m.group(2), {'"': "&quot;"})
        return stash('<a href="%s" color="%s"><u>%s</u></a>' % (url, LINK, label))

    def bold(s):
        return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)

    def restore(s):
        while "\x00" in s:
            s = re.sub("\x00(\\d+)\x00", lambda m: keep[int(m.group(1))], s)
        return s

    text = re.sub(r"`([^`]+)`", code, text)
    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, text)
    return restore(bold(escape(text)))


def plain(text):
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return text.replace("`", "").replace("**", "")


class CheckItem(Flowable):
    """Paragraph with a real AcroForm checkbox placed beside its first line."""

    def __init__(self, text, name):
        super().__init__()
        self.para = Paragraph(inline(text), CHECK)
        self.name = name
        self.label = plain(text)[:120]

    def wrap(self, avail_w, avail_h):
        _, h = self.para.wrap(avail_w - 19, avail_h)
        self.width, self.height = avail_w, h
        return avail_w, h

    def getSpaceAfter(self):
        return 3.5

    def draw(self):
        self.para.drawOn(self.canv, 19, 0)
        self.canv.acroForm.checkbox(
            name=self.name, tooltip=self.label, x=3, y=self.height - 11.4, size=10,
            buttonStyle="check", borderWidth=0.9, borderColor=BOX,
            fillColor=colors.white, textColor=NAVY, relative=True, forceBorder=True)


class NotesField(Flowable):
    def __init__(self, lines, name):
        super().__init__()
        self.lines, self.name = lines, name

    def wrap(self, avail_w, avail_h):
        self.width, self.height = avail_w, self.lines * 21
        return self.width, self.height

    def draw(self):
        self.canv.acroForm.textfield(
            name=self.name, tooltip="Catatan pribadi", x=0, y=0, width=self.width,
            height=self.height, borderWidth=0.8, borderColor=GRID,
            fillColor=colors.white, textColor=INK, fontName="Helvetica", fontSize=9,
            fieldFlags="multiline", relative=True, forceBorder=True, maxlen=4000)


def code_block(lines, path):
    longest = max((len(x) for x in lines), default=1)
    size = 7.8
    char_w = pdfmetrics.stringWidth("M", "Mono", 1)
    avail = CONTENT_W - 18
    if longest * char_w * size > avail:
        size = max(6.4, avail / (longest * char_w))
        limit = int(avail / (char_w * size))
        wrapped = []
        for line in lines:
            while len(line) > limit:
                wrapped.append(line[:limit])
                line = "    " + line[limit:]
            wrapped.append(line)
        lines = wrapped
    rows = [[x if x.strip() else " "] for x in lines] or [[" "]]
    head = 0
    if path:
        rows.insert(0, [path])
        head = 1
    st = [("FONTNAME", (0, 0), (-1, -1), "Mono"),
          ("FONTSIZE", (0, 0), (-1, -1), size),
          ("LEADING", (0, 0), (-1, -1), size * 1.38),
          ("TEXTCOLOR", (0, 0), (-1, -1), INK),
          ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
          ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
          ("TOPPADDING", (0, head), (-1, head), 6),
          ("BOTTOMPADDING", (0, -1), (-1, -1), 7),
          ("BACKGROUND", (0, 0), (-1, -1), ZEBRA),
          ("BOX", (0, 0), (-1, -1), 0.6, CALLOUT_LINE)]
    if head:
        st += [("FONTNAME", (0, 0), (0, 0), "Mono-Bold"),
               ("TEXTCOLOR", (0, 0), (0, 0), NAVY),
               ("BACKGROUND", (0, 0), (0, 0), LABEL_BG),
               ("TOPPADDING", (0, 0), (0, 0), 4), ("BOTTOMPADDING", (0, 0), (0, 0), 4)]
    t = Table(rows, colWidths=[CONTENT_W], repeatRows=head)
    t.setStyle(TableStyle(st))
    t.spaceBefore, t.spaceAfter = 3, 9
    return t


def split_row(line):
    cells = re.split(r"(?<!\\)\|", line.strip().strip("|"))
    return [c.strip().replace("\\|", "|") for c in cells]


def data_table(rows):
    n = len(rows[0])
    rows = [r[:n] + [""] * (n - len(r)) for r in rows]
    weights, floors = [], []
    for i in range(n):
        col = [plain(r[i]) for r in rows]
        avg = sum(len(c) for c in col) / len(col)
        weights.append(max(8.0, min(70.0, 0.5 * max(map(len, col)) + 0.5 * avg)))
        word = max((len(w) for c in col for w in c.split()), default=4)
        floors.append(min(160.0, word * 4.7 + 14))
    widths = [CONTENT_W * w / sum(weights) for w in weights]
    for _ in range(3):
        short = {i for i in range(n) if widths[i] < floors[i]}
        if not short:
            break
        need = sum(floors[i] - widths[i] for i in short)
        spare = sum(widths[i] - floors[i] for i in range(n) if i not in short)
        if spare <= 0:
            break
        for i in range(n):
            if i in short:
                widths[i] = floors[i]
            else:
                widths[i] -= need * (widths[i] - floors[i]) / spare
    data = [[Paragraph(inline(c), CELL_H) for c in rows[0]]]
    data += [[Paragraph(inline(c), CELL) for c in r] for r in rows[1:]]
    t = Table(data, colWidths=widths, repeatRows=1)
    st = [("BACKGROUND", (0, 0), (-1, 0), TEAL),
          ("GRID", (0, 0), (-1, -1), 0.6, GRID),
          ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
          ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
          ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, ZEBRA])]
    t.setStyle(TableStyle(st))
    t.spaceBefore, t.spaceAfter = 3, 9
    return t


def callout(kind, paragraphs):
    label = {"NOTE": "Catatan", "TIP": "Tips", "WARNING": "Peringatan"}[kind]
    paras = []
    for i, text in enumerate(paragraphs):
        body = inline(text)
        if i == 0 and not text.startswith("**"):
            body = "<b>%s:</b> %s" % (label, body)
        paras.append(Paragraph(body, CALL))
    t = Table([[p] for p in paras], colWidths=[CONTENT_W])
    warn = kind == "WARNING"
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), WARN_BG if warn else CALLOUT_BG),
        ("BOX", (0, 0), (-1, -1), 0.8, WARN_LINE if warn else CALLOUT_LINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, 0), 7), ("BOTTOMPADDING", (0, -1), (-1, -1), 8)]))
    t.spaceBefore, t.spaceAfter = 4, 9
    return t


class Heading(Paragraph):
    def __init__(self, text, st, level, key, short):
        super().__init__(inline(text), st)
        self.level, self.key, self.short = level, key, short
        self.toc_text = plain(text)


FENCE = re.compile(r"^(\s*)(`{3,})(.*)$")
SPECIAL = re.compile(r"^(#{1,4} |- |\d+\. |\||> |\[\[notes:|\s*```)")


class Parser:
    def __init__(self):
        self.story, self.checks, self.heads, self.notes = [], 0, 0, 0
        self.short_chapter = False

    def heading(self, level, text):
        self.heads += 1
        st = [H1, H2, H3, H4][level - 1]
        if level == 1:
            self.story.append(PageBreak())
        elif level == 2:
            self.story.append(CondPageBreak(330) if self.short_chapter else PageBreak())
            self.short_chapter = False
        else:
            self.story.append(CondPageBreak(90 if level == 3 else 70))
        self.story.append(Heading(text, st, level, "h%d" % self.heads, text))

    def parse(self, source, level_intro):
        lines = source.replace("\r\n", "\n").split("\n")
        i, n = 0, len(lines)
        while i < n:
            line = lines[i]
            m = FENCE.match(line)
            if m:
                indent, ticks, info = len(m.group(1)), m.group(2), m.group(3).strip()
                fm = re.search(r"file=(\S+)", info)
                body, i = [], i + 1
                while i < n and not lines[i].strip().startswith(ticks):
                    ln = lines[i]
                    body.append(ln[indent:] if ln[:indent].isspace() else ln)
                    i += 1
                i += 1
                self.story.append(CondPageBreak(62))
                self.story.append(code_block([x.expandtabs(4).rstrip() for x in body],
                                             fm.group(1) if fm else None))
                continue
            if not line.strip():
                i += 1
                continue
            m = re.match(r"^(#{1,4}) (.*)$", line)
            if m:
                self.heading(len(m.group(1)), m.group(2).strip())
                i += 1
                continue
            m = re.match(r"^\[\[notes:(\d+)\]\]", line)
            if m:
                self.notes += 1
                self.story.append(NotesField(int(m.group(1)), "notes_%d" % self.notes))
                i += 1
                continue
            m = re.match(r"^- \[[ xX]?\] (.*)$", line)
            if m:
                self.checks += 1
                self.story.append(CheckItem(m.group(1), "cb_%03d" % self.checks))
                i += 1
                continue
            if line.startswith("- "):
                self.story.append(Paragraph(inline(line[2:]), BULLET, bulletText="•"))
                i += 1
                continue
            m = re.match(r"^(\d+)\. (.*)$", line)
            if m:
                self.story.append(Paragraph(inline(m.group(2)), NUMBER,
                                            bulletText=m.group(1) + "."))
                i += 1
                continue
            if line.startswith("|"):
                rows = []
                while i < n and lines[i].startswith("|"):
                    if not re.match(r"^\|[\s:|-]+\|?$", lines[i]):
                        rows.append(split_row(lines[i]))
                    i += 1
                self.story.append(CondPageBreak(55))
                self.story.append(data_table(rows))
                continue
            if line.startswith(">"):
                kind, paras, cur = "NOTE", [], []
                while i < n and lines[i].startswith(">"):
                    t = lines[i][1:].strip()
                    km = re.match(r"^\[!(NOTE|TIP|WARNING)\]\s*(.*)$", t)
                    if km:
                        kind, t = km.group(1), km.group(2)
                    if t:
                        cur.append(t)
                    elif cur:
                        paras.append(" ".join(cur))
                        cur = []
                    i += 1
                if cur:
                    paras.append(" ".join(cur))
                if paras:
                    self.story.append(callout(kind, paras))
                continue
            para = [line.strip()]
            i += 1
            while i < n and lines[i].strip() and not SPECIAL.match(lines[i]):
                para.append(lines[i].strip())
                i += 1
            self.story.append(Paragraph(inline(" ".join(para)), BODY))
        if level_intro:
            self.short_chapter = True


class Doc(BaseDocTemplate):
    def __init__(self, filename, **kw):
        super().__init__(filename, **kw)
        frame = Frame(MARGIN_X, 58, CONTENT_W, PAGE_H - 58 - 66, id="f",
                      leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
        self.addPageTemplates([PageTemplate(id="p", frames=[frame],
                                            onPageEnd=self.decorate)])
        self.section, self.last_level = "", -1

    def beforeDocument(self):
        self.section, self.last_level = "", -1

    def afterFlowable(self, flowable):
        if not isinstance(flowable, Heading):
            return
        level = min(flowable.level - 1, self.last_level + 1)
        self.last_level = level
        self.canv.bookmarkPage(flowable.key)
        if flowable.level <= 3:
            self.canv.addOutlineEntry(flowable.toc_text, flowable.key, level=level,
                                      closed=level >= 1)
        if flowable.level <= 2:
            self.section = flowable.toc_text
            self.notify("TOCEntry", (flowable.level - 1, escape(flowable.toc_text),
                                     self.page, flowable.key))

    @staticmethod
    def decorate(canv, doc):
        canv.saveState()
        canv.setFont("Arial", 7.4)
        canv.setFillColor(MUTED)
        canv.setStrokeColor(GRID)
        canv.setLineWidth(0.7)
        if doc.page > 1:
            canv.drawString(MARGIN_X - 6, PAGE_H - 38,
                            "DEVOPS ENGINEERING • LEARNING PATH")
            canv.drawRightString(PAGE_W - MARGIN_X + 6, PAGE_H - 38, doc.section[:62])
            canv.line(MARGIN_X - 6, PAGE_H - 47, PAGE_W - MARGIN_X + 6, PAGE_H - 47)
        canv.line(MARGIN_X - 6, 43, PAGE_W - MARGIN_X + 6, 43)
        canv.drawString(MARGIN_X - 6, 31,
                        "Checklist interaktif: simpan PDF setelah mengisi")
        canv.drawRightString(PAGE_W - MARGIN_X + 6, 31, "Halaman %d" % doc.page)
        canv.restoreState()


class Rule(Flowable):
    def wrap(self, avail_w, avail_h):
        self.width = avail_w
        return avail_w, 22

    def draw(self):
        self.canv.setStrokeColor(TEAL)
        self.canv.setLineWidth(2.2)
        self.canv.line(0, 11, self.width, 11)


def cover():
    return [
        Spacer(1, 105),
        Paragraph("DEVOPS ENGINEERING", style("t", fontName="Arial-Bold", fontSize=27,
                  leading=33, textColor=NAVY, spaceAfter=6)),
        Paragraph("Learning Path: dari VPS Deployment hingga Production-Ready Kubernetes",
                  style("st", fontSize=12, leading=17, textColor=MUTED)),
        Rule(),
        Paragraph("Panduan belajar bertahap dengan tutorial langkah demi langkah",
                  style("ch", fontName="Arial-Bold", fontSize=13, leading=18,
                        textColor=TEAL, spaceAfter=8)),
        Paragraph("Untuk backend engineer yang sudah mengenal deployment ke VPS, "
                  "Nginx/Apache, CI/CD, dan DNS Cloudflare.", BODY),
        callout("NOTE", ["**Tujuan akhir:** mampu merancang, mengotomatisasi, "
                         "mengamankan, memonitor, dan mengoperasikan aplikasi serta "
                         "infrastructure dengan ekosistem open-source."]),
        Paragraph(inline("**Isi:** Modul 0-14, final project, dan uji skenario "
                         "kegagalan."), BODY),
        Paragraph(inline("**Estimasi:** 3-4 bulan, 1-2 jam per hari, sekitar 5 hari "
                         "per minggu."), BODY),
        Paragraph(inline("**Project utama:** DevOps Lab, Go REST API dan PostgreSQL "
                         "yang berkembang dari Docker Compose menjadi deployment "
                         "Kubernetes dengan observability dan GitOps."), BODY),
        Paragraph(inline("**Edisi:** Desember 2026."), BODY),
    ]


def build(out):
    toc = TableOfContents()
    toc.levelStyles = [
        style("toc1", fontName="Arial-Bold", fontSize=9.6, leading=13, textColor=NAVY,
              spaceBefore=2.5),
        style("toc2", fontSize=9, leading=12.4, leftIndent=14),
    ]
    toc.dotsMinLevel = 0
    story = cover()
    story += [PageBreak(), Paragraph("Daftar isi", H1), toc]
    parser = Parser()
    files = sorted((ROOT / "content").glob("*.md"))
    for f in files:
        parser.parse(f.read_text(encoding="utf-8-sig"),
                     level_intro=bool(re.match(r"(09|20|30|40)-", f.name)))
    story += parser.story
    doc = Doc(str(out), pagesize=A4, title="DevOps Engineering Learning Path",
              subject="Panduan belajar DevOps berbahasa Indonesia dengan tutorial "
                      "dan checklist interaktif", author="", lang="id-ID")
    doc.multiBuild(story)
    print("files=%d checkboxes=%d pages=%d -> %s"
          % (len(files), parser.checks, doc.page, out))


if __name__ == "__main__":
    build(Path(sys.argv[1]))
