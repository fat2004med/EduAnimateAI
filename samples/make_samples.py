"""Generate the sample educational documents (PDF, DOCX, PPTX, TXT).

Run:  python samples/make_samples.py
Uses only the local dependencies (PyMuPDF, python-docx, python-pptx).
"""
from pathlib import Path

HERE = Path(__file__).resolve().parent

TITLE = "Forces and Motion: A Beginner's Guide"
CHAPTERS = [
    ("Chapter 1: Speed", [
        ("p", "Speed is the distance an object travels in a given amount of time. When a car moves quickly, it covers a large distance in a short time, so its speed is high."),
        ("p", "We calculate speed with a simple formula. The formula is given below, where v is the speed, d is the distance travelled and t is the time taken."),
        ("f", "v = d / t"),
        ("p", "Speed is measured in metres per second (m/s) or kilometres per hour (km/h). For example, a cyclist who travels 100 metres in 20 seconds has a speed of 5 m/s."),
        ("h", "Average speed"),
        ("p", "Average speed is the total distance divided by the total time for the whole journey. Real objects rarely move at a constant speed, so we often use the average."),
        ("table", [["Object", "Speed (m/s)"], ["Walking person", "1.5"], ["Cyclist", "5"], ["Car in city", "14"], ["Cheetah", "30"]]),
    ]),
    ("Chapter 2: Acceleration", [
        ("p", "Acceleration is the rate at which velocity changes with time. If an object speeds up, slows down or changes direction, it is accelerating."),
        ("p", "Acceleration is calculated with the formula below, where a is the acceleration, v is the final velocity, u is the initial velocity and t is the time taken."),
        ("f", "a = (v - u) / t"),
        ("p", "The unit of acceleration is metres per second squared (m/s²). For instance, a bus that goes from 0 to 10 m/s in 5 seconds has an acceleration of 2 m/s²."),
        ("h", "How to solve acceleration problems"),
        ("l", "Step 1: Write down the initial velocity u and the final velocity v."),
        ("l", "Step 2: Find the change in velocity by calculating v - u."),
        ("l", "Step 3: Divide the change in velocity by the time t."),
        ("l", "Step 4: Write the answer with the correct unit, m/s²."),
    ]),
    ("Chapter 3: Newton's Second Law", [
        ("p", "Force is a push or a pull that can change the motion of an object. Mass is the amount of matter in an object, measured in kilograms (kg)."),
        ("p", "Newton's second law tells us that the force on an object equals its mass multiplied by its acceleration. In the formula, F is the force, m is the mass and a is the acceleration."),
        ("f", "F = m × a"),
        ("p", "Force is measured in newtons (N). One newton is the force needed to give a 1 kg mass an acceleration of 1 m/s². For example, pushing a 2 kg trolley so that it accelerates at 3 m/s² needs a force of 6 N."),
        ("p", "This law explains why it is harder to push a full shopping trolley than an empty one: a larger mass needs a larger force to reach the same acceleration."),
    ]),
]


def make_txt(path: Path):
    lines = [f"# {TITLE}", ""]
    for ch, items in CHAPTERS:
        lines += [f"## {ch}", ""]
        for kind, val in items:
            if kind == "p":
                lines += [val, ""]
            elif kind == "f":
                lines += [val, ""]
            elif kind == "h":
                lines += [f"### {val}", ""]
            elif kind == "l":
                lines += [f"- {val}"]
            elif kind == "table":
                lines += ["", *[" | ".join(r) for r in val], ""]
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def make_docx(path: Path):
    import docx
    d = docx.Document()
    d.add_heading(TITLE, 0)
    for ch, items in CHAPTERS:
        d.add_heading(ch, 1)
        for kind, val in items:
            if kind == "p":
                d.add_paragraph(val)
            elif kind == "f":
                p = d.add_paragraph()
                p.add_run(val).italic = True
            elif kind == "h":
                d.add_heading(val, 2)
            elif kind == "l":
                d.add_paragraph(val, style="List Bullet")
            elif kind == "table":
                t = d.add_table(rows=len(val), cols=len(val[0]))
                for i, r in enumerate(val):
                    for j, c in enumerate(r):
                        t.cell(i, j).text = c
        d.add_page_break()
    d.save(path)


def make_pptx(path: Path):
    from pptx import Presentation
    from pptx.util import Inches
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[0])
    s.shapes.title.text = TITLE
    s.placeholders[1].text = "Sample lecture slides"
    for ch, items in CHAPTERS:
        s = prs.slides.add_slide(prs.slide_layouts[1])
        s.shapes.title.text = ch
        tf = s.placeholders[1].text_frame
        first = True
        for kind, val in items:
            if kind in ("p", "f", "l", "h"):
                para = tf.paragraphs[0] if first else tf.add_paragraph()
                para.text = val
                first = False
            elif kind == "table":
                s2 = prs.slides.add_slide(prs.slide_layouts[5])
                s2.shapes.title.text = ch + " — data"
                tbl = s2.shapes.add_table(len(val), len(val[0]), Inches(1), Inches(2), Inches(6), Inches(2)).table
                for i, r in enumerate(val):
                    for j, c in enumerate(r):
                        tbl.cell(i, j).text = c
    prs.save(path)


def make_pdf(path: Path):
    import pymupdf
    doc = pymupdf.open()
    W, H, M = 595, 842, 60
    page = doc.new_page(width=W, height=H)
    y = M

    def new_page():
        nonlocal page, y
        page = doc.new_page(width=W, height=H)
        y = M

    def text(t, size=11, bold=False, gap=6, indent=0):
        nonlocal y
        font = "hebo" if bold else "helv"
        rect = pymupdf.Rect(M + indent, y, W - M, H - M)
        # estimate height
        lines = max(1, int(pymupdf.get_text_length(t, fontname=font, fontsize=size) / (W - 2 * M - indent)) + 1)
        h = lines * size * 1.35 + 4
        if y + h > H - M:
            new_page()
            rect = pymupdf.Rect(M + indent, y, W - M, H - M)
        page.insert_textbox(rect, t, fontsize=size, fontname=font)
        y += h + gap

    text(TITLE, 22, True, 14)
    for ci, (ch, items) in enumerate(CHAPTERS):
        if ci > 0:
            new_page()
        text(ch, 17, True, 8)
        for kind, val in items:
            if kind == "p":
                text(val)
            elif kind == "f":
                text(val, 13, False, 8, indent=40)
            elif kind == "h":
                text(val, 14, True, 4)
            elif kind == "l":
                text("- " + val, 11, False, 2, indent=14)
            elif kind == "table":
                for r in val:
                    x = M + 20
                    for c in r:
                        page.insert_text((x, y + 11), c, fontsize=11, fontname="helv")
                        x += 180
                    page.draw_line((M + 20, y + 15), (M + 380, y + 15), width=0.4)
                    y += 18
                y += 10
    doc.save(path)


if __name__ == "__main__":
    make_txt(HERE / "sample_lecture.txt")
    make_docx(HERE / "sample_lecture.docx")
    make_pptx(HERE / "sample_lecture.pptx")
    make_pdf(HERE / "sample_lecture.pdf")
    print("Sample documents written to", HERE)
