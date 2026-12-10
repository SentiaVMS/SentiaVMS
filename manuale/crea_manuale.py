#!/usr/bin/env python3
"""Costruisce il manuale utente di SentiaVMS dai testi in manuale/testi (Markdown semplice, un file per capitolo).

    python3 manuale/crea_manuale.py            ->  manuale/SentiaVMS_Manuale.pdf
                                                   manuale/indice.json   (il manuale a sezioni per l'assistente dell'app)
                                                   manuale/illustrazioni/*.png  (i disegni .svg resi in immagini)
    python3 manuale/crea_manuale.py --lingua en ->  manuale/en/SentiaVMS_Manual.pdf, manuale/en/indice.json
    python3 manuale/crea_manuale.py --tutte     ->  tutte le lingue

Altre lingue: stessa forma in manuale/<lingua>/ (testi/, immagini/, illustrazioni/), stessi nomi dei file; cio' che
non e' ancora tradotto si prende dall'italiano (e lo script lo dice).

Serve Google Chrome (stampa il PDF) e, per i numeri di pagina dell'indice, pdftotext (Homebrew: poppler); senza
pdftotext l'indice resta senza numeri ma con i collegamenti. Solo libreria standard di Python.

Come si scrive un capitolo (vedi anche manuale/LEGGIMI.md):
    # Titolo del capitolo          ## Sezione          ### Sottosezione
    **grassetto**  *corsivo*  `codice`  [testo](https://…)
    - elenco / 1. elenco numerato (sottoelenchi rientrati di 3 spazi)
    | tabella | … |
    > [!nota] testo   (anche [!attenzione] e [!suggerimento])
    ![Didascalia](nome.png){media}   immagine da manuale/immagini o manuale/illustrazioni; {media} = più stretta,
                                      {alta} = pagina lunga (una pagina a sé)
    {{marche_compatibili}} {{marche_non_compatibili}}   elenchi generati dal catalogo delle telecamere
"""
from __future__ import annotations

import datetime
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

QUI = Path(__file__).resolve().parent
CODE = QUI.parent
ICONA = CODE / "icona" / "SentiaVMS.png"
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")

# Lingue del manuale: l'italiano sta in manuale/ (testi/, immagini/, illustrazioni/), le altre in manuale/<lingua>/
# con la stessa forma. Un capitolo, una schermata o un disegno non ancora tradotti si prendono dall'italiano (avviso).
PAROLE = {
    "it": {"pdf": "SentiaVMS_Manuale.pdf", "manuale": "Manuale utente", "indice": "Indice", "capitolo": "Capitolo",
           "motto": "La videosorveglianza di casa che gira tutta sul tuo Mac", "edizione": "Edizione del {data}",
           "riquadri": {"nota": "Nota", "attenzione": "Attenzione", "suggerimento": "Suggerimento"},
           "mesi": ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre",
                    "ottobre", "novembre", "dicembre"], "data": "{g} {mese} {a}"},
    "en": {"pdf": "SentiaVMS_Manual.pdf", "manuale": "User manual", "indice": "Contents", "capitolo": "Chapter",
           "motto": "Home video surveillance that runs entirely on your Mac", "edizione": "Edition of {data}",
           "riquadri": {"nota": "Note", "attenzione": "Warning", "suggerimento": "Tip"},
           "mesi": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                    "November", "December"], "data": "{mese} {g}, {a}"},
}
LINGUA = "it"
BASE = QUI                      # cartella della lingua in uso
TESTI = QUI / "testi"
CARTELLE_IMMAGINI = [QUI / "immagini", QUI / "illustrazioni"]
PDF = QUI / "SentiaVMS_Manuale.pdf"
INDICE = QUI / "indice.json"
TITOLI_RIQUADRI = PAROLE["it"]["riquadri"]


def imposta_lingua(lg: str) -> None:
    global LINGUA, BASE, TESTI, CARTELLE_IMMAGINI, PDF, INDICE, TITOLI_RIQUADRI
    LINGUA = lg
    BASE = QUI if lg == "it" else QUI / lg
    TESTI = BASE / "testi"
    CARTELLE_IMMAGINI = list(dict.fromkeys([BASE / "immagini", BASE / "illustrazioni", QUI / "immagini",
                                            QUI / "illustrazioni"]))
    PDF = BASE / PAROLE[lg]["pdf"]
    INDICE = BASE / "indice.json"
    TITOLI_RIQUADRI = PAROLE[lg]["riquadri"]


def w(chiave: str) -> str:
    return PAROLE[LINGUA][chiave]


# ------------------------------------------------------------------------------------------------ contenuti generati
def marche(compatibili: bool) -> str:
    cat = json.loads((CODE / "catalogo_telecamere.json").read_text())
    nomi = sorted((m["nome"] for m in cat["marche"] if bool(m.get("compatibile", True)) == compatibili), key=str.lower)
    if compatibili:
        nomi = sorted(set(nomi) | {"Tuya / Smart Life", "EZVIZ"}, key=str.lower)   # marche con la loro ricerca
    return '<p class="marche">' + " · ".join(html.escape(n) for n in nomi) + "</p>"


GENERATI = {"marche_compatibili": lambda: marche(True), "marche_non_compatibili": lambda: marche(False)}


def testo_generato(nome: str) -> str:
    return re.sub(r"<[^>]+>", "", GENERATI[nome]()).strip()


# ------------------------------------------------------------------------------------------------ Markdown -> HTML
def slug(t: str) -> str:
    t = t.lower()
    for a, b in (("à", "a"), ("è", "e"), ("é", "e"), ("ì", "i"), ("ò", "o"), ("ù", "u")):
        t = t.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def inline(t: str) -> str:
    t = html.escape(t, quote=False)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2">\1</a>', t)
    return t


def trova_immagine(nome: str) -> Path:
    for c in CARTELLE_IMMAGINI:
        if (c / nome).exists():
            if LINGUA != "it" and not str(c).startswith(str(BASE)):
                print(f"  immagine non tradotta, uso l'italiano: {nome}")
            return c / nome
    sys.exit(f"immagine mancante: {nome}")


class Capitolo:
    def __init__(self, num: int, titolo: str):
        self.num, self.titolo, self.id = num, titolo, f"cap-{num}"
        self.sezioni: list[dict] = []        # per l'indice: {id, titolo, righe, immagini}
        self.html: list[str] = []


def parse_lista(righe: list[str], i: int, rientro: int) -> tuple[str, int]:
    """Elenco (puntato o numerato) che parte da righe[i] con il rientro dato; sottoelenchi con rientro maggiore,
    righe di continuazione rientrate, paragrafi in più nella voce dopo una riga vuota."""
    numerato = bool(re.match(r"\s*\d+\.\s", righe[i]))
    voci: list[list[str]] = []           # ogni voce: pezzi di HTML; l'ultimo testo si allunga con le continuazioni
    aperto = False                       # l'ultimo pezzo e' testo che si puo' continuare
    while i < len(righe):
        r = righe[i]
        m = re.match(r"(\s*)(?:[-*]|\d+\.)\s+(.*)", r)
        if m and len(m.group(1)) == rientro:
            voci.append([m.group(2)])
            aperto, i = True, i + 1
        elif m and len(m.group(1)) > rientro and voci:
            sotto, i = parse_lista(righe, i, len(m.group(1)))
            voci[-1].append(sotto)
            aperto = False
        elif r.strip() and r.startswith(" " * (rientro + 2)) and voci and aperto:
            voci[-1][-1] += " " + r.strip()
            i += 1
        elif (not r.strip() and voci and i + 1 < len(righe) and righe[i + 1].startswith(" " * (rientro + 2))
              and not re.match(r"\s*(?:[-*]|\d+\.)\s", righe[i + 1])):
            voci[-1].append("\x00" + righe[i + 1].strip())                    # nuovo paragrafo nella voce
            aperto, i = True, i + 2
        else:
            break

    def pezzo(x: str) -> str:
        if x.startswith("<ul>") or x.startswith("<ol>"):
            return x
        return "<p>" + inline(x[1:]) + "</p>" if x.startswith("\x00") else inline(x)
    tag = "ol" if numerato else "ul"
    return f"<{tag}>" + "".join("<li>" + "".join(pezzo(x) for x in v) + "</li>" for v in voci) + f"</{tag}>", i


def converti(md: str, num: int) -> Capitolo:
    righe = md.splitlines()
    cap: Capitolo | None = None
    sez: dict | None = None
    i = 0

    def nuova_sezione(titolo: str, livello: int) -> dict:
        nonlocal sez
        sez = {"id": f"{slug(cap.titolo)}/{slug(titolo)}" if livello else slug(cap.titolo), "titolo": titolo,
               "righe": [], "immagini": []}
        cap.sezioni.append(sez)
        return sez

    while i < len(righe):
        r = righe[i]
        if not r.strip():
            i += 1
            continue
        m = re.match(r"(#{1,3})\s+(.*)", r)
        if m:
            liv, titolo = len(m.group(1)), m.group(2).strip()
            if liv == 1:
                cap = Capitolo(num, titolo)
                cap.html.append(f'<section class="capitolo" id="{cap.id}"><div class="num-cap">{w("capitolo")} {num}</div>'
                                f'<h1>{inline(titolo)}<span class="segno">§§{cap.id}§§</span></h1>')
                nuova_sezione(titolo, 0)
            elif liv == 2:
                hid = f"{cap.id}-{slug(titolo)}"
                cap.html.append(f'<h2 id="{hid}">{inline(titolo)}<span class="segno">§§{hid}§§</span></h2>')
                nuova_sezione(titolo, 2)["hid"] = hid
            else:
                cap.html.append(f"<h3>{inline(titolo)}</h3>")
                sez["righe"].append(f"\n{titolo}:")
            i += 1
            continue
        m = re.match(r"!\[([^\]]*)\]\(([^)]+)\)(?:\{(\w+)\})?\s*$", r)
        if m:
            didascalia, nome, mod = m.group(1), m.group(2), m.group(3) or ""
            p = trova_immagine(nome)
            cap.html.append(f'<figure class="{mod}"><img src="{p.as_uri()}" alt="{html.escape(didascalia)}">'
                            f"<figcaption>{inline(didascalia)}</figcaption></figure>")
            sez["immagini"].append({"file": nome, "didascalia": didascalia})
            sez["righe"].append(f"[Immagine: {didascalia}]")
            i += 1
            continue
        m = re.match(r"\{\{(\w+)\}\}\s*$", r)
        if m:
            cap.html.append(GENERATI[m.group(1)]())
            sez["righe"].append(testo_generato(m.group(1)))
            i += 1
            continue
        if r.startswith(">"):
            blocco = []
            while i < len(righe) and righe[i].startswith(">"):
                blocco.append(righe[i][1:].strip())
                i += 1
            testo = " ".join(blocco)
            m = re.match(r"\[!(\w+)\]\s*(.*)", testo)
            tipo, testo = (m.group(1), m.group(2)) if m else ("nota", testo)
            cap.html.append(f'<aside class="riquadro {tipo}"><div class="titolo-riquadro">{TITOLI_RIQUADRI[tipo]}</div>'
                            f"<p>{inline(testo)}</p></aside>")
            sez["righe"].append(f"{TITOLI_RIQUADRI[tipo]}: {pulito(testo)}")
            continue
        if r.startswith("|"):
            tab = []
            while i < len(righe) and righe[i].startswith("|"):
                celle = [c.strip() for c in righe[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-+:?", c) for c in celle):
                    tab.append(celle)
                i += 1
            testa, corpo = tab[0], tab[1:]
            h = "<table>"
            if any(testa):
                h += "<thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in testa) + "</tr></thead>"
            h += "<tbody>" + "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in rr) + "</tr>"
                                     for rr in corpo) + "</tbody></table>"
            cap.html.append(h)
            for rr in ([testa] if any(testa) else []) + corpo:
                sez["righe"].append(" | ".join(pulito(c) for c in rr))
            continue
        if re.match(r"\s*(?:[-*]|\d+\.)\s", r):
            inizio = i
            h, i = parse_lista(righe, i, len(r) - len(r.lstrip()))
            cap.html.append(h)
            sez["righe"].extend(pulito(x) for x in righe[inizio:i] if x.strip())
            continue
        par = []
        while i < len(righe) and righe[i].strip() and not re.match(r"(#|!\[|>|\||\s*(?:[-*]|\d+\.)\s|\{\{)", righe[i]):
            par.append(righe[i].strip())
            i += 1
        cap.html.append("<p>" + inline(" ".join(par)) + "</p>")
        sez["righe"].append(pulito(" ".join(par)))
    cap.html.append("</section>")
    return cap


def pulito(t: str) -> str:
    """Testo per l'indice dell'assistente: niente segni del Markdown."""
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", t)
    t = re.sub(r"`([^`]+)`", r"\1", t)
    return re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1 (\2)", t).rstrip()


# ------------------------------------------------------------------------------------------------ pagina e PDF
STILE = (QUI / "stile.css")


def pagina(capitoli: list[Capitolo], numeri: dict[str, int], data: str) -> str:
    voci = []
    for c in capitoli:
        voci.append(f'<li class="voce-cap"><a href="#{c.id}"><span class="t">{c.num}. {html.escape(c.titolo)}</span>'
                    f'<span class="n">{numeri.get(c.id, "")}</span></a></li>')
        for s in c.sezioni[1:]:
            voci.append(f'<li class="voce-sez"><a href="#{s["hid"]}"><span class="t">{html.escape(s["titolo"])}</span>'
                        f'<span class="n">{numeri.get(s["hid"], "")}</span></a></li>')
    copertina = (f'<section class="copertina"><img class="icona" src="{ICONA.as_uri()}" alt="">'
                 f'<h1 class="titolo">SentiaVMS</h1><p class="sottotitolo">{w("manuale")}</p>'
                 f'<p class="motto">{w("motto")}</p>'
                 f'<p class="edizione">{w("edizione").format(data=data)}</p></section>')
    indice = f'<section class="indice"><h1 class="no-num">{w("indice")}</h1><ol>{"".join(voci)}</ol></section>'
    corpo = "".join("".join(c.html) for c in capitoli)
    piede = (f'@page {{ @bottom-left {{ content: "SentiaVMS · {w("manuale")}"; }} }} '
             '@page :first { @bottom-left { content: none; } }')
    return (f'<!DOCTYPE html><html lang="{LINGUA}"><head><meta charset="utf-8"><title>SentiaVMS — {w("manuale")}'
            f'</title><style>{STILE.read_text()}{piede}</style></head><body>{copertina}{indice}{corpo}</body></html>')


def stampa(html_testo: str, uscita: Path, lavoro: Path, segni: bool) -> None:
    if not segni:
        html_testo = re.sub(r'<span class="segno">§§[\w-]+§§</span>', "", html_testo)
    f = lavoro / "manuale.html"
    f.write_text(html_testo)
    subprocess.run([str(CHROME), "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                    "--generate-pdf-document-outline", f"--user-data-dir={lavoro / 'chrome'}",
                    f"--print-to-pdf={uscita}", f.as_uri()], check=True, capture_output=True, timeout=300)


def numeri_di_pagina(pdf: Path) -> dict[str, int]:
    if not shutil.which("pdftotext"):
        print("pdftotext non trovato: indice senza numeri di pagina")
        return {}
    testo = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True, check=True).stdout
    out = {}
    for n, p in enumerate(testo.split("\f"), start=1):
        for m in re.finditer(r"§§([\w-]+)§§", p):
            out.setdefault(m.group(1), n)
    return out


def rendi_svg(lavoro: Path) -> None:
    """Disegni .svg -> .png (2x) per l'indice dell'assistente: il modello legge immagini, non disegni vettoriali."""
    for svg in sorted([*(QUI / "illustrazioni").glob("*.svg"), *(QUI.glob("*/illustrazioni/*.svg"))]):
        vb = re.search(r'viewBox="0 0 (\d+) (\d+)"', svg.read_text())
        w, h = int(vb.group(1)), int(vb.group(2))
        pagina_svg = lavoro / (svg.stem + ".html")
        pagina_svg.write_text(f'<html><body style="margin:0;background:#fff"><img src="{svg.as_uri()}" '
                              f'style="width:{w}px;height:{h}px;display:block"></body></html>')
        png = svg.with_suffix(".png")
        subprocess.run([str(CHROME), "--headless=new", "--disable-gpu", "--hide-scrollbars",
                        "--force-device-scale-factor=2", f"--window-size={w},{h}",
                        f"--user-data-dir={lavoro / 'chrome'}", f"--screenshot={png}", pagina_svg.as_uri()],
                       check=True, capture_output=True, timeout=120)


def scrivi_indice(capitoli: list[Capitolo], data: str) -> None:
    sezioni = []
    for c in capitoli:
        for s in c.sezioni:
            testo = "\n".join(s["righe"]).strip()
            # percorsi relativi alla cartella del manuale (quella dell'italiano), anche per le altre lingue
            immagini = [{"file": str(trova_immagine(x["file"]).with_suffix(".png").relative_to(QUI))
                         if x["file"].endswith(".svg") else str(trova_immagine(x["file"]).relative_to(QUI)),
                         "didascalia": x["didascalia"]} for x in s["immagini"]]
            sezioni.append({"id": s["id"], "capitolo": c.titolo, "titolo": s["titolo"], "testo": testo,
                            "immagini": immagini})
    INDICE.write_text(json.dumps({"titolo": f"SentiaVMS — {w('manuale')}", "lingua": LINGUA, "edizione": data, "sezioni": sezioni},
                                 ensure_ascii=False, indent=1) + "\n")


def capitoli_della_lingua() -> list[Path]:
    """Capitoli in ordine: quelli tradotti, altrimenti l'italiano con lo stesso nome (avviso)."""
    out = []
    for f in sorted((QUI / "testi").glob("*.md")):
        tradotto = TESTI / f.name
        if tradotto.exists():
            out.append(tradotto)
        else:
            print(f"  capitolo non tradotto, uso l'italiano: {f.name}")
            out.append(f)
    return out


def main() -> None:
    lingue = ["it"]
    if "--lingua" in sys.argv:
        lingue = [sys.argv[sys.argv.index("--lingua") + 1]]
    elif "--tutte" in sys.argv:
        lingue = list(PAROLE)
    if any(lg not in PAROLE for lg in lingue):
        sys.exit("lingue disponibili: " + ", ".join(PAROLE))
    if not CHROME.exists():
        sys.exit("serve Google Chrome in Applicazioni per stampare il PDF")
    for lg in lingue:
        imposta_lingua(lg)
        BASE.mkdir(exist_ok=True)
        oggi = datetime.date.today()
        data = w("data").format(g=oggi.day, mese=w("mesi")[oggi.month - 1], a=oggi.year)
        capitoli = [converti(f.read_text(), n) for n, f in enumerate(capitoli_della_lingua(), start=1)]
        with tempfile.TemporaryDirectory(prefix="sentiavms-manuale-") as t:
            lavoro = Path(t)
            prova = lavoro / "prova.pdf"
            stampa(pagina(capitoli, {}, data), prova, lavoro, segni=True)         # 1° giro: dove cade ogni titolo
            numeri = numeri_di_pagina(prova)
            stampa(pagina(capitoli, numeri, data), PDF, lavoro, segni=False)      # 2° giro: indice con i numeri
            rendi_svg(lavoro)
        scrivi_indice(capitoli, data)
        n_sez = sum(len(c.sezioni) for c in capitoli)
        print(f"{PDF.relative_to(QUI)}: {len(capitoli)} capitoli, {n_sez} sezioni, {PDF.stat().st_size // 1024} KB; "
              f"{INDICE.relative_to(QUI)}")


if __name__ == "__main__":
    main()
