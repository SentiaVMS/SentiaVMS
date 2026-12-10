"""Sfondo della finestra del disco SentiaVMS.dmg (9/12): i passi dell'installazione a vista, così chi apre il pacchetto
sa subito cosa fare. Le icone vere (SentiaVMS, Applications, «Inizia da qui») le mette il Finder sopra il disegno,
nelle posizioni di POSIZIONI (usate anche da pacchetto.sh). Disegnato due volte, normale e per schermi Retina.

  python distribuzione/sfondo_dmg.py CARTELLA      ->  CARTELLA/sfondo.png e CARTELLA/sfondo@2x.png
"""
import sys
from pathlib import Path

W, H = 720, 560                     # contenuto della finestra, in punti
POSIZIONI = {"SentiaVMS.app": (194, 170), "Applications": (526, 170), "Inizia da qui.html": (590, 450)}
ICONA = 128
INK, MUTE, ACCENT, LINE, BG = (29, 29, 31), (110, 110, 115), (10, 132, 255), (210, 210, 215), (245, 245, 247)
FONT = "/System/Library/Fonts/SFNS.ttf"


def draw(s: int):
    from PIL import Image, ImageDraw, ImageFont     # solo qui: le posizioni si leggono anche senza PIL (pacchetto.sh)
    im = Image.new("RGB", (W * s, H * s), BG)
    d = ImageDraw.Draw(im)
    f = lambda n: ImageFont.truetype(FONT, n * s)
    d.text((W / 2 * s, 42 * s), "1. Trascina SentiaVMS nella cartella Applicazioni", fill=INK, font=f(20), anchor="mm")
    y = POSIZIONI["Applications"][1]
    x0 = POSIZIONI["SentiaVMS.app"][0] + ICONA // 2 + 22
    x1 = POSIZIONI["Applications"][0] - ICONA // 2 - 22
    d.line((x0 * s, y * s, (x1 - 20) * s, y * s), fill=ACCENT, width=6 * s)
    d.polygon([((x1 - 22) * s, (y - 14) * s), (x1 * s, y * s), ((x1 - 22) * s, (y + 14) * s)], fill=ACCENT)
    d.text(((x0 + x1) / 2 * s, (y - 20) * s), "trascina", fill=ACCENT, font=f(13), anchor="mm")
    d.line((40 * s, 268 * s, (W - 40) * s, 268 * s), fill=LINE, width=s)
    righe = ["2. Apri SentiaVMS dalla cartella Applicazioni: macOS la blocca, premi «Fine».",
             "3. Impostazioni di Sistema › Privacy e sicurezza › in fondo: «Apri comunque».",
             "4. Riapri SentiaVMS e premi «Apri». Da lì ti guida l'app."]
    for i, r in enumerate(righe):
        d.text((60 * s, (290 + i * 32) * s), r, fill=INK, font=f(16))
    gx, gy = POSIZIONI["Inizia da qui.html"]
    d.text((60 * s, (gy - 12) * s), "Vuoi i disegni di ogni passo?", fill=MUTE, font=f(15), anchor="lm")
    d.text((60 * s, (gy + 12) * s), "Apri la guida «Inizia da qui».", fill=MUTE, font=f(15), anchor="lm")
    ax = gx - ICONA // 2 - 14
    d.line((330 * s, gy * s, (ax - 14) * s, gy * s), fill=MUTE, width=2 * s)
    d.polygon([((ax - 14) * s, (gy - 7) * s), (ax * s, gy * s), ((ax - 14) * s, (gy + 7) * s)], fill=MUTE)
    return im


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    draw(1).save(out / "sfondo.png")
    draw(2).save(out / "sfondo@2x.png")
