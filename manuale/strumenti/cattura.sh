#!/bin/bash
# Schermate del manuale con dati di FANTASIA (dati_di_prova.py) e telecamere finte (rtsp_finto.py).
# Usa una COPIA dell'app installata: l'app in funzione, le sue impostazioni e le registrazioni vere non si toccano.
#   manuale/strumenti/cattura.sh [nome ...]     (senza nomi: tutte)  ->  manuale/immagini/<nome>.png
# Serve: SentiaVMS in Applicazioni, ffmpeg di Homebrew (libx264), Xcode (swiftc). Lo schermo deve restare acceso.
set -euo pipefail
QUI="$(cd "$(dirname "$0")" && pwd)"; CODE="$(dirname "$(dirname "$QUI")")"
LAVORO="${MANUALE_LAVORO:-/tmp/SentiaVMS}"; export MANUALE_LAVORO="$LAVORO"
APP=/Applications/SentiaVMS.app; PY="$APP/Contents/Resources/ambiente/python/bin/python3"
USCITA="$CODE/manuale/immagini"; mkdir -p "$USCITA" "$LAVORO/catture"
export PATH="/opt/homebrew/bin:$PATH"

# dati di fantasia nella lingua delle schermate (rifatti se la lingua cambia)
[ "$(cat "$LAVORO/dati/.lingua_di_prova" 2>/dev/null)" = "${MANUALE_LINGUA:-it}" ] || MANUALE_LINGUA="${MANUALE_LINGUA:-it}" "$PY" -I "$QUI/dati_di_prova.py"
swiftc -O -o "$LAVORO/finestre" "$QUI/finestre.swift" 2>/dev/null
rm -rf "$LAVORO/app"; mkdir -p "$LAVORO/app"; cp -R "$APP" "$LAVORO/app/"
COPIA="$LAVORO/app/SentiaVMS.app/Contents/MacOS/SentiaVMS"
# l'interfaccia della copia si compila dai sorgenti di CODE (le schermate mostrano la versione in sviluppo)
swiftc -O -target "$(uname -m)-apple-macos14.0" -o "$COPIA" "$CODE"/tray/*.swift
codesign -f -s - -r='designated => identifier "local.sentiavms.app"' "$LAVORO/app/SentiaVMS.app" 2>/dev/null
cp "$CODE"/*.py "$CODE/catalogo_telecamere.json" "$LAVORO/app/SentiaVMS.app/Contents/Resources/codice/" 2>/dev/null || true
mkdir -p "$LAVORO/app/SentiaVMS.app/Contents/Resources/codice/lingue"
cp "$CODE"/lingue/*.json "$LAVORO/app/SentiaVMS.app/Contents/Resources/codice/lingue/"
/usr/bin/python3 "$CODE/lingue/genera.py" "$LAVORO/app/SentiaVMS.app/Contents/Resources" >/dev/null
/usr/libexec/PlistBuddy -c "Set :CFBundleDevelopmentRegion en" "$LAVORO/app/SentiaVMS.app/Contents/Info.plist"
# nella copia, Voice Monkey risponde con l'Echo inventato (niente richieste vere con il codice finto)
cat > "$LAVORO/app/SentiaVMS.app/Contents/Resources/codice/alexa.py" <<'PY'
import json, os, sys
if "--dispositivi" in sys.argv:
    nome = "Kitchen Echo Show" if os.environ.get("SENTIAVMS_LINGUA") == "en" else "Echo Show cucina"
    print(json.dumps({"ok": True, "dispositivi": [{"id": "echo-1", "nome": nome}]}))
else:
    print(json.dumps({"ok": True}))
PY

# lingua delle schermate: MANUALE_LINGUA=en -> app in inglese (le scritte ancora senza traduzione compaiono in
# MAIUSCOLO) e immagini in manuale/en/immagini
LINGUA="${MANUALE_LINGUA:-it}"; LINGUA_ARGS=""
if [ "$LINGUA" != it ]; then
    LINGUA_ARGS="-AppleLanguages ($LINGUA) -NSShowNonLocalizedStrings YES"
    export SENTIAVMS_LINGUA="$LINGUA"
    USCITA="$QUI/../$LINGUA/immagini"; mkdir -p "$USCITA"
fi
codesign -f -s - -r='designated => identifier "local.sentiavms.app"' "$LAVORO/app/SentiaVMS.app" 2>/dev/null

# telecamere finte
pkill -f "rtsp_finto.py 48554" 2>/dev/null || true
/usr/bin/python3 "$QUI/rtsp_finto.py" 48554 $(for f in "$LAVORO"/live/*.h264; do b=$(basename "$f" .h264); echo "$b=$f"; done) &
RTSP=$!
# servizio delle segnalazioni finto: risponde sempre «inviata» (schermata di conferma)
/usr/bin/python3 -c '
import http.server, json
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["content-length"] or 0)); b = json.dumps({"ok": True, "codice": "20261209T101500-esempio"}).encode()
        self.send_response(200); self.send_header("content-type", "application/json"); self.end_headers(); self.wfile.write(b)
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", 48555), H).serve_forever()' &
SEGN=$!
trap 'kill $RTSP $SEGN 2>/dev/null; pkill -f "$LAVORO/app/SentiaVMS" 2>/dev/null || true' EXIT
export SENTIAVMS_SEGNALAZIONI=http://127.0.0.1:48555/segnalazione

export SENTIAVMS_CONFIG="$LAVORO/dati/config.json" SENTIAVMS_LOG="$LAVORO/log" SENTIAVMS_PROVA_LAUNCHD="$LAVORO/launchd"
export SENTIAVMS_MODELLI="${SENTIAVMS_MODELLI:-$HOME/Library/Application Support/SentiaVMS/modelli}"
mkdir -p "$LAVORO/modelli_vuoti"     # per le pagine dell'assistente di installazione: modelli ancora da scaricare
mkdir -p "$LAVORO/log" "$LAVORO/launchd"

# nome | attesa (s) | finestra: «grande» = la piu' grande, «foglio» = il foglio al centro della piu' grande (620x560
# punti), oppure una larghezza in punti | argomenti
ELENCO=$(cat <<'L'
iniziare|8|grande|--impostazioni --sezione iniziare
generale|8|grande|--impostazioni --sezione generale
avvisi|8|grande|--impostazioni --sezione avvisi
telecamera|9|grande|--impostazioni --sezione cam:0 --alta 1480x2700
aggiungi_marca|8|foglio|--impostazioni --aggiungi nessuna
aggiungi_collegamento|8|foglio|--impostazioni --aggiungi hikvision hikvision.ip
aggiungi_riepilogo|10|foglio|--impostazioni --aggiungi hikvision hikvision.ip --riepilogo
telegram|8|grande|--impostazioni --sezione sec:notifiche_telegram
alexa|8|grande|--impostazioni --sezione sec:notifiche_alexa
allarme|8|grande|--impostazioni --sezione sec:allarme_tuya
automazioni|8|grande|--impostazioni --sezione sec:azioni_tuya
programmazioni|8|grande|--impostazioni --sezione programmazioni
presenza|8|grande|--impostazioni --sezione sec:simulazione_presenza --alta 1480x1900
spazio|12|grande|--impostazioni --sezione spazio --alta 1480x1700
mcp|8|grande|--impostazioni --sezione mcp
live|14|grande|--live
live_pieno|14|grande|--live --pieno Ingresso
eventi|10|grande|--eventi --eventi-primo
da_classificare|12|grande|--forense --forense-scheda 2
persone|10|grande|--forense --forense-scheda 3 --elementi-apri Anna
assistente|8|grande|--assistente --assistente-apri esempio
segnalazione|7|620|--segnalazione
segnalazione_inviata|25|620|--segnalazione --segnalazione-testo Esempio
installazione_1|8|720|--installazione --installazione-passo 0 @vuoti
installazione_avvertenze|8|720|--installazione --installazione-passo 1 @vuoti
installazione_2|8|720|--installazione --installazione-passo 2 @vuoti
installazione_3|8|720|--installazione --installazione-passo 3 @vuoti
installazione_4|8|720|--installazione --installazione-passo 4 @vuoti
installazione_6|8|720|--installazione --installazione-passo 6
L
)
SCELTI=" $* "
while IFS='|' read -r NOME ATTESA FIN ARGS; do
    [ -z "$NOME" ] && continue
    [ $# -gt 0 ] && [[ "$SCELTI" != *" $NOME "* ]] && continue
    [ "$LINGUA" = en ] && ARGS="${ARGS/--pieno Ingresso/--pieno Entrance}"
    MOD="$SENTIAVMS_MODELLI"
    if [[ "$ARGS" == *@vuoti* ]]; then ARGS="${ARGS/ @vuoti/}"; MOD="$LAVORO/modelli_vuoti"; fi
    # shellcheck disable=SC2086
    SENTIAVMS_MODELLI="$MOD" "$COPIA" --cartella-dati "$LAVORO/dati" $ARGS $LINGUA_ARGS >/dev/null 2>&1 &
    PID=$!; sleep "$ATTESA"
    if [ "$FIN" = grande ] || [ "$FIN" = foglio ]; then
        RIGA=$("$LAVORO/finestre" $PID | sort -k2,2n -k3,3n | tail -1); W=$(echo "$RIGA" | cut -d' ' -f1)
        [ "$FIN" = foglio ] && echo "$RIGA" | cut -d' ' -f2,3 > "$LAVORO/catture/$NOME.foglio"
    else W=$("$LAVORO/finestre" $PID | awk -v w="$FIN" '$2==w{print $1}' | head -1); fi
    if [ -n "${W:-}" ]; then screencapture -x -o -l"$W" "$LAVORO/catture/$NOME.png"; echo "ok $NOME"; else echo "NESSUNA FINESTRA: $NOME"; fi
    kill $PID 2>/dev/null; sleep 1; kill -9 $PID 2>/dev/null || true
done <<< "$ELENCO"

# riduzione: al massimo 1600 px di larghezza, colori ridotti (file piccoli nel repository e nel pacchetto)
"$PY" -I - "$LAVORO/catture" "$USCITA" $* <<'P'
import sys
from pathlib import Path
from PIL import Image
src, dst, only = Path(sys.argv[1]), Path(sys.argv[2]), set(sys.argv[3:])
for p in sorted(src.glob("*.png")):
    if only and p.stem not in only:
        continue
    im = Image.open(p).convert("RGB")
    f = p.with_suffix(".foglio")
    if f.exists():                                   # solo il foglio, al centro della finestra
        ww, wh = map(int, f.read_text().split())
        k = im.width / ww
        x0, y0 = (ww - 620) / 2 * k, (wh - 560) / 2 * k
        im = im.crop((round(x0), round(y0), round(x0 + 620 * k), round(y0 + 560 * k)))
    elif im.height > im.width:                       # pagine lunghe: via lo spazio vuoto in fondo
        g = im.convert("L")
        cut = im.height
        for y in range(im.height - round(im.height * 0.04) - 1, 0, -2):
            row = g.crop((round(im.width * 0.38), y, round(im.width * 0.97), y + 1))
            lo, hi = row.getextrema()
            if hi - lo > 18:
                cut = min(im.height, y + round(im.width * 0.03))
                break
        im = im.crop((0, 0, im.width, cut))
    if im.width > 1600:
        im = im.resize((1600, round(im.height * 1600 / im.width)), Image.LANCZOS)
    im.quantize(colors=256, method=Image.MEDIANCUT, dither=Image.NONE).save(dst / p.name, optimize=True)
    print(p.name, im.size, (dst / p.name).stat().st_size // 1024, "KB")
P
