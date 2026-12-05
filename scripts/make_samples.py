"""Create sample uploads (fictional holdings) in samples/: CSV, Excel, PDF statement, screenshot PNG."""
from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "samples"

ROWS = [  # name, qty, avg, ltp
    ("DEMOQUAL", 60, 520.00, 690.00), ("DEMOBANK", 80, 560.00, 480.00), ("DEMOBNK2", 120, 260.00, 300.00),
    ("DEMODECL", 900, 70.00, 45.00), ("DEMOPLDG", 150, 120.00, 140.00), ("DEMOCYCL", 70, 300.00, 410.00),
    ("DEMOPRCY", 30, 900.00, 1500.00), ("DEMOTHIN", 40, 200.00, 250.00), ("DEMOILLQ", 100, 80.00, 95.00),
    ("Demo Flexi Cap Fund - Direct Growth (fictional)", 1500, 40.00, 52.00),
    ("Demo Large Cap Fund - Direct Growth (fictional)", 1200, 45.00, 55.00),
]


def fmt(x):
    s = f"{x:,.2f}"
    return s


def main():
    OUT.mkdir(exist_ok=True)
    with (OUT / "demo_holdings.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Instrument", "Qty.", "Avg. cost", "LTP", "Cur. val", "P&L", "Net chg."])
        for n, q, a, p in ROWS:
            w.writerow([n, q, f"{a:.2f}", f"{p:.2f}", f"{q * p:.2f}", f"{q * (p - a):.2f}", f"{(p / a - 1) * 100:.2f}"])
        w.writerow(["Total", "", "", "", f"{sum(q * p for _, q, _, p in ROWS):.2f}", "", ""])

    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Holdings"
    ws.append(["Client ID: AB1234", "", "", ""])
    ws.append([])
    ws.append(["Stock Name", "Quantity", "Average Price", "Current Price", "Invested Value", "Current Value"])
    for n, q, a, p in ROWS:
        ws.append([n, q, a, p, q * a, q * p])
    wb.save(OUT / "demo_holdings.xlsx")

    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(OUT / "demo_statement.pdf"), pagesize=A4)
    y = 800
    c.setFont("Helvetica-Bold", 13)
    c.drawString(40, y, "Demo Securities (fictional broker) - Holdings Statement")
    c.setFont("Helvetica", 9)
    y -= 18
    c.drawString(40, y, "Client ID: XY9876   Statement date: 04/12/2026")
    y -= 26
    cols = [40, 300, 350, 420, 490]
    for x, h in zip(cols, ["Security Name", "Qty", "Avg Price", "Market Price", "Market Value"]):
        c.drawString(x, y, h)
    for i, (n, q, a, p) in enumerate(ROWS):
        y -= 16
        if y < 60:
            c.showPage()
            c.setFont("Helvetica", 9)
            y = 800
        for x, v in zip(cols, [n[:44], str(q), fmt(a), fmt(p), fmt(q * p)]):
            c.drawString(x, y, v)
    c.save()

    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (1100, 90 + 46 * 10), "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 22)
    except OSError:
        font = ImageFont.load_default()
    d.text((20, 15), "Holdings (9)   as on 04/12/2026", fill="black", font=font)
    hdr = ["Instrument", "Qty.", "Avg. cost", "LTP", "Cur. val", "P&L"]
    xs = [20, 330, 430, 580, 720, 900]
    for x, h in zip(xs, hdr):
        d.text((x, 55), h, fill="#555", font=font)
    for i, (n, q, a, p) in enumerate(ROWS[:9]):
        y = 100 + 46 * i
        pnl = q * (p - a)
        for x, v in zip(xs, [n, str(q), fmt(a), fmt(p), fmt(q * p), fmt(pnl)]):
            d.text((x, y), v, fill=("#c62828" if v == fmt(pnl) and pnl < 0 else "black"), font=font)
    img.save(OUT / "demo_screenshot.png")
    print("samples written to", OUT)


if __name__ == "__main__":
    main()
