"""Sfondo della finestra del disco SentiaVMS.dmg (9/12): i passi dell'installazione a vista, così chi apre il pacchetto
sa subito cosa fare. Il pacchetto è uno per tutte le lingue (10/12): ogni passo in inglese e sotto, più piccolo, in
italiano. Le icone vere (SentiaVMS, Applications e la guida «Start here» / «Inizia da qui», lo stesso file bilingue in
due copie) le mette il Finder sopra il disegno, nelle posizioni di POSIZIONI (usate anche da pacchetto.sh). Disegnato
due volte, normale e per schermi Retina.

  python distribuzione/sfondo_dmg.py CARTELLA      ->  CARTELLA/sfondo.png e CARTELLA/sfondo@2x.png
"""
import sys
from pathlib import Path

W, H = 720, 560                     # contenuto della finestra, in punti
GUIDA_EN, GUIDA_IT = "Start here.html", "Inizia da qui.html"
POSIZIONI = {"SentiaVMS.app": (194, 170), "Applications": (526, 170), GUIDA_EN: (450, 450), GUIDA_IT: (590, 450)}
ICONA = 128
INK, MUTE, ACCENT, LINE, BG = (29, 29, 31), (110, 110, 115), (10, 132, 255), (210, 210, 215), (245, 245, 247)
FONT = "/System/Library/Fonts/SFNS.ttf"


def draw(s: int):
    from PIL import Image, ImageDraw, ImageFont     # solo qui: le posizioni si leggono anche senza PIL (pacchetto.sh)
    im = Image.new("RGB", (W * s, H * s), BG)
    d = ImageDraw.Draw(im)
    f = lambda n: ImageFont.truetype(FONT, n * s)
    d.text((W / 2 * s, 34 * s), "1. Drag SentiaVMS into the Applications folder", fill=INK, font=f(20), anchor="mm")
    d.text((W / 2 * s, 60 * s), "1. Trascina SentiaVMS nella cartella Applicazioni", fill=MUTE, font=f(14), anchor="mm")
    y = POSIZIONI["Applications"][1]
    x0 = POSIZIONI["SentiaVMS.app"][0] + ICONA // 2 + 22
    x1 = POSIZIONI["Applications"][0] - ICONA // 2 - 22
    d.line((x0 * s, y * s, (x1 - 20) * s, y * s), fill=ACCENT, width=6 * s)
    d.polygon([((x1 - 22) * s, (y - 14) * s), (x1 * s, y * s), ((x1 - 22) * s, (y + 14) * s)], fill=ACCENT)
    d.text(((x0 + x1) / 2 * s, (y - 32) * s), "drag", fill=ACCENT, font=f(13), anchor="mm")
    d.text(((x0 + x1) / 2 * s, (y - 16) * s), "trascina", fill=ACCENT, font=f(11), anchor="mm")
    d.line((40 * s, 266 * s, (W - 40) * s, 266 * s), fill=LINE, width=s)
    passi = [("2. Open SentiaVMS from Applications: macOS blocks it, click “Done”.",
              "2. Apri SentiaVMS dalla cartella Applicazioni: macOS la blocca, premi «Fine»."),
             ("3. System Settings › Privacy & Security › at the bottom: “Open Anyway”.",
              "3. Impostazioni di Sistema › Privacy e sicurezza › in fondo: «Apri comunque»."),
             ("4. Open SentiaVMS again and click “Open”. From there the app guides you.",
              "4. Riapri SentiaVMS e premi «Apri». Da lì ti guida l'app.")]
    for i, (en, it) in enumerate(passi):
        yy = 280 + i * 32
        d.text((60 * s, yy * s), en, fill=INK, font=f(15))
        d.text((78 * s, (yy + 18) * s), it, fill=MUTE, font=f(11))
    gy = POSIZIONI[GUIDA_EN][1]
    righe = [("Want pictures of every step?", 15, INK), ("Open the guide “Start here”.", 15, INK),
             ("Vuoi i disegni di ogni passo?", 12, MUTE), ("Apri la guida «Inizia da qui».", 12, MUTE)]
    for i, (r, n, c) in enumerate(righe):
        d.text((60 * s, (gy - 33 + i * 21 + (3 if i > 1 else 0)) * s), r, fill=c, font=f(n), anchor="lm")
    ax = POSIZIONI[GUIDA_EN][0] - ICONA // 2 + 8
    d.line((290 * s, gy * s, (ax - 14) * s, gy * s), fill=MUTE, width=2 * s)
    d.polygon([((ax - 14) * s, (gy - 7) * s), (ax * s, gy * s), ((ax - 14) * s, (gy + 7) * s)], fill=MUTE)
    return im


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    draw(1).save(out / "sfondo.png")
    draw(2).save(out / "sfondo@2x.png")
