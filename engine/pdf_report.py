"""The franchisee's compliance assessment as a PDF, drawn only from `issue.franchisee_report`."""
from __future__ import annotations

from fpdf import FPDF, FontFace
from fpdf.enums import XPos, YPos

from engine.issue import franchisee_report

# The built-in PDF fonts cover Western European characters only, so swap the few others we use.
_SWAPS = {"★": "-star", "‑": "-", "–": "-", "—": "-", "“": '"', "”": '"', "‘": "'", "’": "'",
          "…": "...", "÷": "/", " ": " ", " ": " ", "✏️": "", "🔍": ""}

INK = (33, 37, 41)          # body text
MUTED = (110, 118, 128)     # notes and disclaimers
NAVY = (31, 58, 96)         # headings
RULE = (196, 210, 228)      # thin line under section headings
BAND = (238, 243, 249)      # table header and action title band
STATUS = {  # text colour, soft background
    "Approved": ((25, 115, 70), (232, 245, 237)),
    "Conditional / Action Required": ((166, 94, 0), (253, 243, 226)),
    "Rejected": ((176, 32, 45), (251, 234, 235)),
}
RISK = {"Critical": (176, 32, 45), "High": (196, 90, 0), "Medium": (166, 120, 0),
        "Low": (90, 98, 108), "None": (25, 115, 70), "To be confirmed": MUTED}
LABEL_W = 30


def clean(text) -> str:
    out = "" if text is None else str(text)
    for a, b in _SWAPS.items():
        out = out.replace(a, b)
    return out.encode("cp1252", errors="replace").decode("cp1252")


class _Doc(FPDF):
    def __init__(self, footer: str):
        super().__init__(format="Letter")
        self.footer_text = footer
        self.set_margins(18, 16, 18)
        self.set_auto_page_break(True, margin=18)

    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", size=7.5)
        self.set_text_color(*MUTED)
        self.cell(0, 5, clean(f"{self.footer_text} · page {self.page_no()} of {{nb}}"), align="C")


def _w(pdf):
    return pdf.w - pdf.l_margin - pdf.r_margin


def _para(pdf, text, size=10, style="", color=INK, gap=1.5, indent=0, line=None):
    pdf.set_font("Helvetica", style, size)
    pdf.set_text_color(*color)
    pdf.set_x(pdf.l_margin + indent)
    pdf.multi_cell(_w(pdf) - indent, line or size * 0.5, clean(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(gap)


def _note(pdf, text, gap=1.5):
    _para(pdf, text, size=8.5, style="I", color=MUTED, gap=gap)


def _keep(pdf, height_mm):
    """Start a new page if the next block (height_mm tall) would be split by the page break."""
    if pdf.get_y() + height_mm > pdf.page_break_trigger:
        pdf.add_page()


def _heading(pdf, text, link=None):
    _keep(pdf, 24)                                   # never leave a heading alone at the bottom of a page
    pdf.ln(3)
    if link is not None:
        pdf.set_link(link, y=pdf.get_y())
    _para(pdf, text, size=13, style="B", color=NAVY, gap=1)
    pdf.set_draw_color(*RULE)
    pdf.set_line_width(0.4)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.ln(3)


def _subheading(pdf, text):
    _para(pdf, text, size=10.5, style="B", color=NAVY, gap=0.8)


def _field(pdf, label, value, color=INK, style=""):
    """A label on the left, its value wrapped on the right."""
    y = pdf.get_y()
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_text_color(*MUTED)
    pdf.set_xy(pdf.l_margin + 3, y)
    pdf.cell(LABEL_W, 5, clean(label))
    pdf.set_font("Helvetica", style, 10)
    pdf.set_text_color(*color)
    pdf.set_xy(pdf.l_margin + 3 + LABEL_W, y)
    pdf.multi_cell(_w(pdf) - 3 - LABEL_W, 5, clean(value), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1)


def _status_box(pdf, v):
    fg, bg = STATUS.get(v["status"], (INK, BAND))
    pdf.set_fill_color(*bg)
    pdf.set_x(pdf.l_margin)
    pdf.set_font("Helvetica", "B", 13)
    pdf.set_text_color(*fg)
    pdf.cell(_w(pdf), 9, clean(f"  Audit status: {v['status']}"), fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(*INK)
    pdf.multi_cell(_w(pdf), 6, clean(f"  Score: {v['score']}"), fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    if v["decision_note"]:
        pdf.set_font("Helvetica", "I", 9.5)
        pdf.multi_cell(_w(pdf), 5.5, clean(f"  Consultant's note: {v['decision_note']}"), fill=True,
                       new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(_w(pdf), 1.5, "", fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)


def _contents(pdf, sections, links):
    _subheading(pdf, "Contents")
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(*INK)
    for n, (title, link) in enumerate(zip(sections, links), 1):
        pdf.set_x(pdf.l_margin + 3)
        pdf.cell(0, 5.5, clean(f"{n}.  {title}"), link=link, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)


def _category_table(pdf, v):
    head = ["Audit category", "Pass", "Fail", "N/A", "Score", "Risk", "Consultant notes"]
    widths = [27, 11, 11, 11, 14, 22, 84]
    if v["show_customers"]:
        head.append("What customers are saying")
        widths = [25, 10, 10, 10, 13, 20, 46, 46]
    pdf.set_draw_color(*RULE)
    pdf.set_line_width(0.2)
    pdf.set_font("Helvetica", "", 8)
    pdf.set_text_color(*INK)
    pdf.set_fill_color(247, 249, 252)     # zebra rows use the current fill colour
    with pdf.table(col_widths=widths, width=_w(pdf), line_height=4.2, padding=1.6, text_align="LEFT",
                   headings_style=FontFace(emphasis="BOLD", color=NAVY, fill_color=BAND),
                   borders_layout="HORIZONTAL_LINES", cell_fill_color=(247, 249, 252),
                   cell_fill_mode="ROWS") as table:
        row = table.row()
        for h in head:
            row.cell(clean(h))
        for c in v["categories"]:
            row = table.row()
            row.cell(clean(c["category"]), style=FontFace(emphasis="BOLD", color=INK))
            for k in ("passed", "failed", "na", "score"):
                row.cell(clean(c[k]))
            row.cell(clean(c["risk"]), style=FontFace(emphasis="BOLD", color=RISK.get(c["risk"], INK)))
            row.cell(clean("\n".join(c["consultant_notes"])))
            if v["show_customers"]:
                row.cell(clean("\n".join(c["customers"])))
    pdf.ln(2)


def build_pdf(record: dict, *, compress: bool = True) -> bytes:
    v = franchisee_report(record)
    pdf = _Doc(v["footer"])
    pdf.set_compression(compress)
    pdf.alias_nb_pages()
    pdf.add_page()
    links = [pdf.add_link() for _ in v["sections"]]
    sec = iter(zip(range(1, 10), v["sections"], links))

    def heading():
        n, title, link = next(sec)
        _heading(pdf, f"{n}. {title}", link)

    _para(pdf, v["title"], size=20, style="B", color=NAVY, gap=1)
    _para(pdf, v["location"], size=10.5, style="B", gap=0.5)
    _para(pdf, f"Standard: {v['standard']}", size=9.5, color=MUTED, gap=0.3)
    _para(pdf, f"Visit: {v['visit']}    Issued: {v['issued']}", size=9.5, color=MUTED, gap=4)
    _status_box(pdf, v)
    _contents(pdf, v["sections"], links)

    heading()   # 1. Summary
    _para(pdf, v["summary"], gap=2)
    if v["summary_actions"]:
        _subheading(pdf, "Action" if len(v["summary_actions"]) == 1 else "Actions")
        for line in v["summary_actions"]:
            _para(pdf, f"-  {line}", gap=0.6, indent=3)

    heading()   # 2. Severity/risk per category
    _category_table(pdf, v)
    if v["reviews_note"]:
        _note(pdf, v["reviews_note"])

    heading()   # 3. Consultant observations
    _subheading(pdf, "Notes from the visit")
    _para(pdf, v["observations"]["notes"], gap=2)
    _subheading(pdf, "Photo description")
    _para(pdf, v["observations"]["photo_description"])

    heading()   # 4. Corrective action plan
    if not v["actions"]:
        _para(pdf, "No items were marked Fail, so no corrective actions are needed.")
    for a in v["actions"]:
        _keep(pdf, 40)
        pdf.set_fill_color(*BAND)
        pdf.set_font("Helvetica", "B", 10.5)
        pdf.set_text_color(*NAVY)
        pdf.cell(_w(pdf), 7, clean(f"  {a['number']}. {a['problem']}  ·  {a['category']}"), fill=True,
                 new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(1.5)
        _field(pdf, "Problem", a["detail"])
        _field(pdf, "Severity", a["severity"], color=RISK.get(a["severity"], INK), style="B")
        _field(pdf, "What to do", a["what_to_do"])
        _field(pdf, "By when", a["by_when"], style="B")
        _field(pdf, "Steps", "\n".join(f"{i}. {s}" for i, s in enumerate(a["steps"], 1)))
        pdf.ln(3)

    heading()   # 5. How this report was made
    _para(pdf, v["how_made"], gap=2)
    _note(pdf, v["questions"])
    return bytes(pdf.output())
