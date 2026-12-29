"""Draws the made-up forms of the public demo (data/demo) and writes the reading of each one to answers.json.

  pip install pillow python-bidi zxing-cpp numpy
  python generator/make_demo_forms.py

Everything is fictional: the names are made up, the ID numbers start with zeros, and every page says it is a sample.
The readings are written here by hand (no model read these pages); the confidence of each field is still decided by the
app's own rules when the demo opens. Windows only as it stands (Arial), like gen.py.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import zxingcpp
from bidi.algorithm import get_display
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "demo"
FONTS = Path(__file__).resolve().parent / "fonts"
WINDOWS_FONTS = Path("C:/Windows/Fonts")
W, H = 1000, 1300
RIGHT = W - 70
INK, GREY, BLUE, YELLOW, STAMP = (25, 25, 30), (110, 110, 118), (25, 50, 150), (252, 244, 110), (150, 40, 60)

SHEBA = "המרכז הרפואי שיבא"
# handwritten: the name was filled in by hand; second_number: another number competes with the wanted one;
# sheba_as_sender: the hospital that printed the form was read as the sender (the mistake smart memory learns)
FORMS = [
    dict(name="demo-01", first="דנה", last="כהן", id="000000018", number="710000011", central="450101", date="02/06/2026", sender="מאוחדת", sheba_as_sender=True, earlier=True),
    dict(name="demo-02", first="יעל", last="אברהם", id="000000026", number="710000029", central="450102", date="04/06/2026", sender="מאוחדת", sheba_as_sender=True, earlier=True),
    dict(name="demo-03", first="דוד", last="מזרחי", id="000000034", number="710000037", central="450103", date="09/06/2026", sender="מאוחדת", sheba_as_sender=True, earlier=True),
    dict(name="demo-04", first="רונית", last="שמעוני", id="000000042", number="710000045", central="450104", date="14/06/2026", sender="מאוחדת", sheba_as_sender=True),
    dict(name="demo-05", first="אורי", last="פרידמן", id="000000059", number="720000019", central="450105", date="15/06/2026", sender="כללית"),
    dict(name="demo-06", first="מיכל", last="לוי", id="000000067", number="730000017", central="450106", date="16/06/2026", sender="מכבי", handwritten=True),
    dict(name="demo-07", first="נועם", last="ביטון", id="000000071", number="740000015", central="450107", date="17/06/2026", sender="לאומית"),   # wrong check digit
    dict(name="demo-08", first="תמר", last="גבאי", id="000000083", number="720000027", central="450108", date="18/06/2026", sender="כללית", second_number="720000035"),
]


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(WINDOWS_FONTS / ("arialbd.ttf" if bold else "arial.ttf")), size)


def hand(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / "GveretLevin-Regular.ttf"), size)


def heb(d: ImageDraw.ImageDraw, right: int, y: int, text: str, f, fill=INK, mark: bool = False) -> None:
    shown = get_display(text)
    left = right - d.textlength(shown, font=f)
    if mark:   # the yellow marker the lab puts on the wanted value
        d.rectangle((left - 8, y - 4, right + 8, y + f.size + 8), fill=YELLOW)
    d.text((left, y), shown, font=f, fill=fill)


def barcode(img: Image.Image, text: str, x: int, y: int) -> None:
    code = zxingcpp.create_barcode(text, zxingcpp.BarcodeFormat.Code128)
    bars = Image.fromarray(np.array(code.to_image(scale=3)))
    img.paste(bars.convert("RGB").resize((bars.width, 70), Image.NEAREST), (x, y))


def draw(form: dict) -> Image.Image:
    img = Image.new("RGB", (W, H), (253, 253, 250))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, W, 46), fill=(228, 236, 232))
    heb(d, RIGHT, 9, "טופס לדוגמה בלבד · כל הפרטים בדויים", font(23, True), (40, 90, 70))

    heb(d, RIGHT, 80, SHEBA if form.get("sheba_as_sender") else form["sender"], font(30, True))
    heb(d, RIGHT, 135, "טופס התחייבות לבדיקת מעבדה", font(34, True))
    barcode(img, form["number"], 70, 85)
    d.text((95, 160), form["number"], font=font(22), fill=INK)
    d.line((70, 215, RIGHT, 215), fill=GREY, width=2)

    writer, colour = (hand(44), BLUE) if form.get("handwritten") else (font(28), INK)
    rows = [("שם פרטי", form["first"], writer, colour, False), ("שם משפחה", form["last"], writer, colour, False),
            ("מספר זהות", form["id"], font(28), INK, True), ("מספר התחייבות", form["number"], font(28), INK, "second_number" not in form)]
    if "second_number" in form:
        rows.append(("מספר הפניה", form["second_number"], font(28), INK, False))
    rows += [("גורם מממן", form["sender"], font(28, True), INK, not form.get("sheba_as_sender")), ("מספר מרכזי", form["central"], font(28), INK, False),
             ("תאריך הטופס", form["date"], font(28), INK, False)]
    y = 250
    for label, value, f, fill, mark in rows:
        heb(d, RIGHT, y + 4, label + ":", font(26), GREY)
        heb(d, RIGHT - 240, y - (8 if f.size > 40 else 0), value, f, fill, mark)
        d.line((70, y + 52, RIGHT, y + 52), fill=(222, 222, 222))
        y += 74

    heb(d, RIGHT, y + 20, "הבדיקות המבוקשות", font(28, True))
    for i, test in enumerate(("WEST NILE PCR", "CMV IgG + IgM", "MEASLES RT PCR")):
        d.text((120, y + 75 + i * 42), f"{i + 1}.  {test}", font=font(24), fill=INK)
    barcode(img, form["central"], 90, H - 210)
    d.text((115, H - 135), form["central"], font=font(20), fill=INK)

    seal = Image.new("RGBA", (330, 130), (0, 0, 0, 0))
    s = ImageDraw.Draw(seal)
    s.rounded_rectangle((3, 3, 326, 126), 14, outline=STAMP, width=4)
    heb(s, 270, 18, "התקבל במעבדה", font(28, True), STAMP)
    s.text((85, 68), form["date"], font=font(32, True), fill=STAMP)
    seal = seal.rotate(6, expand=True, resample=Image.BICUBIC)
    img.paste(seal, (RIGHT - 380, H - 270), seal)
    return img.rotate(0.4, fillcolor=(253, 253, 250), resample=Image.BICUBIC)


def reading(form: dict) -> dict:
    name_source = "handwritten" if form.get("handwritten") else "printed"
    value = lambda v, source="printed", highlighted=False: {"value": v, "source": source, "highlighted": highlighted}   # noqa: E731
    wrong = form.get("sheba_as_sender")
    second = form.get("second_number")
    return {
        "template": "demo_commitment",
        "first_name": value(form["first"], name_source), "last_name": value(form["last"], name_source),
        "id_numbers": [value(form["id"], highlighted=True)],
        "central_numbers": [value(form["central"])],
        "received_date": value(form["date"]), "stamp_date": value(form["date"], "stamp"),
        "sender": value("שיבא") if wrong else value(form["sender"], highlighted=True),
        "other_senders": [value(form["sender"])] if wrong else [],
        "commitment_numbers": [value(form["number"], highlighted=not second)] + ([value(second)] if second else []),
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    answers = []
    for form in FORMS:
        img = draw(form)
        found = sorted({b.text for b in zxingcpp.read_barcodes(img)})
        assert found == sorted((form["number"], form["central"])), f"{form['name']}: barcodes read as {found}"
        img.quantize(64).save(OUT / f"{form['name']}.png", optimize=True)
        answers.append({"image": f"{form['name']}.png", "barcodes": found, "raw": reading(form),
                        "corrected_sender": form["sender"] if form.get("earlier") else None})
    (OUT / "answers.json").write_text(json.dumps(answers, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {len(answers)} forms to {OUT}")


if __name__ == "__main__":
    main()
