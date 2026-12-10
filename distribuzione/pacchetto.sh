#!/bin/bash
# Costruisce il pacchetto di installazione di SentiaVMS (9/12): SentiaVMS.app completa (app compilata, programma, Python con
# le librerie alle versioni esatte, ffmpeg) dentro SentiaVMS.dmg. I MODELLI NON ci sono: li scarica l'utente con
# l'assistente al primo avvio (modelli.json), nella cartella dei dati. Impostazioni, registrazioni e analisi stanno
# fuori dall'app: sostituire l'app con una versione nuova le lascia come sono.
#
#   distribuzione/pacchetto.sh [--sorgenti CARTELLA] [--versione 2.1] [--firma "Developer ID Application: …"]
#                              [--notarizza PROFILO] [--uscita CARTELLA]
#
#   --sorgenti    cartella dei sorgenti da impacchettare (predefinita: la cartella sopra questa)
#   --firma       identita' di firma «Developer ID» (facoltativa). Senza, firma senza certificato: l'app funziona su
#                 ogni Mac, ma al primo avvio l'utente la abilita da Privacy e sicurezza (GUIDA_INSTALLAZIONE.html)
#   --notarizza   profilo del Portachiavi creato con `xcrun notarytool store-credentials` (serve --firma)
#
# Da dove prende le parti che non si compilano qui (variabili):
#   SENTIAVMS_AMBIENTE   Python con le librerie di requirements.lock (predefinito: costruito/python, crea_ambiente.sh)
#   SENTIAVMS_FFMPEG     cartella con bin/ffmpeg e bin/ffprobe ridistribuibili (distribuzione/compila_ffmpeg.sh)
#   SENTIAVMS_MODELLI    cartella da cui copiare i file piccoli «inclusi» (predefinita: modelli_inclusi/ dei sorgenti)
set -euo pipefail
QUI="$(cd "$(dirname "$0")" && pwd)"
SRC="$(dirname "$QUI")"; VERSIONE="2.5.1"; FIRMA="-"; NOTAR=""; USCITA="$QUI/costruito"
while [ $# -gt 0 ]; do
    case "$1" in
        --sorgenti) SRC="$(cd "$2" && pwd)"; shift 2 ;;
        --versione) VERSIONE="$2"; shift 2 ;;
        --firma) FIRMA="$2"; shift 2 ;;
        --notarizza) NOTAR="$2"; shift 2 ;;
        --uscita) USCITA="$2"; shift 2 ;;
        *) echo "ERRORE: opzione sconosciuta $1" >&2; exit 2 ;;
    esac
done
AMB="${SENTIAVMS_AMBIENTE:-$QUI/costruito/python}"      # distribuzione/crea_ambiente.sh
FF="${SENTIAVMS_FFMPEG:-$QUI/costruito/ffmpeg}"
MOD="${SENTIAVMS_MODELLI:-$SRC/modelli_inclusi}"
ID=local.sentiavms.app
PYV=python3.12
say() { printf '%s\n' "$*"; }
die() { printf 'ERRORE: %s\n' "$*" >&2; exit 1; }
[ -x "$AMB/bin/$PYV" ] || die "ambiente Python non trovato in $AMB (distribuzione/crea_ambiente.sh)"
[ -x "$FF/bin/ffmpeg" ] || die "ffmpeg ridistribuibile non trovato in $FF (distribuzione/compila_ffmpeg.sh)"
"$FF/bin/ffmpeg" -version | grep -q -- "--enable-gpl" && die "questo ffmpeg contiene parti GPL: non va nel pacchetto"
otool -L "$FF/bin/ffmpeg" "$FF/bin/ffprobe" | grep -q "/opt/homebrew" && die "questo ffmpeg dipende da Homebrew"
[ -f "$SRC/modelli.json" ] || die "manca $SRC/modelli.json"

W="$(mktemp -d "${TMPDIR:-/tmp}/sentiavms-pacchetto.XXXXXX")"
trap 'rm -rf "$W"' EXIT
APP="$W/dmg/SentiaVMS.app"; RES="$APP/Contents/Resources"
mkdir -p "$APP/Contents/MacOS" "$RES/codice" "$RES/ambiente"

say "Compilo l'app…"
swiftc -O -target arm64-apple-macos14.0 -o "$APP/Contents/MacOS/SentiaVMS" "$SRC"/tray/*.swift
# icona: dal disegno ufficiale (icona/SentiaVMS.png, 1024 px con trasparenza), in tutte le misure che macOS chiede
mkdir -p "$W/AppIcon.iconset"
for m in 16 32 128 256 512; do
    sips -z $m $m "$SRC/icona/SentiaVMS.png" --out "$W/AppIcon.iconset/icon_${m}x${m}.png" >/dev/null
    sips -z $((m * 2)) $((m * 2)) "$SRC/icona/SentiaVMS.png" --out "$W/AppIcon.iconset/icon_${m}x${m}@2x.png" >/dev/null
done
iconutil -c icns -o "$RES/AppIcon.icns" "$W/AppIcon.iconset"
cp -p "$SRC/icona/SentiaVMS.png" "$RES/icona.png"
for f in "$SRC"/*.py; do
    case "$(basename "$f")" in installa_*) continue ;; esac
    cp -p "$f" "$RES/codice/"
done
cp -p "$SRC/config.example.json" "$SRC/requirements.lock" "$SRC/modelli.json" "$SRC/catalogo_telecamere.json" "$RES/codice/"
# manuale utente: il PDF (menu Aiuto) e la versione a sezioni con immagini per l'assistente (strumento «manuale»)
mkdir -p "$RES/manuale/illustrazioni"
cp -p "$SRC/manuale/SentiaVMS_Manuale.pdf" "$SRC/manuale/indice.json" "$RES/manuale/"
cp -p "$SRC"/manuale/illustrazioni/*.png "$RES/manuale/illustrazioni/"
for d in "$SRC"/manuale/*/indice.json; do       # altre lingue: manuale/<lingua>/ con la stessa forma
    lg=$(basename "$(dirname "$d")"); mkdir -p "$RES/manuale/$lg"
    cp -p "$SRC/manuale/$lg"/*.pdf "$d" "$RES/manuale/$lg/"
    for sub in illustrazioni; do
        if ls "$SRC/manuale/$lg/$sub"/*.png >/dev/null 2>&1; then
            mkdir -p "$RES/manuale/$lg/$sub"; cp -p "$SRC/manuale/$lg/$sub"/*.png "$RES/manuale/$lg/$sub/"
        fi
    done
done
xattr -cr "$RES/manuale"      # il PDF stampato da Chrome porta la quarantena: la firma lo rifiuterebbe
# lingue dell'interfaccia: catalogo per il programma (lingua.py) e file di traduzione per l'app (<lingua>.lproj)
mkdir -p "$RES/codice/lingue"; cp -p "$SRC"/lingue/*.json "$RES/codice/lingue/"
/usr/bin/python3 "$SRC/lingue/genera.py" "$RES" >/dev/null || die "file di traduzione"
LINGUE=$(cd "$RES" && ls -d *.lproj | sed 's/.lproj//' | sed 's#.*#<string>&</string>#' | tr -d '\n')
for f in LICENSE MODELLI.md; do [ -f "$SRC/$f" ] && cp -p "$SRC/$f" "$RES/"; done
# avvertenze legali: l'assistente di installazione le mostra e chiede di accettarle (Installation.swift, DisclaimerText);
# senza, il pacchetto non si fa
for f in DISCLAIMER.md DISCLAIMER.it.md; do
    [ -f "$SRC/$f" ] || die "manca $f (avvertenze legali)"
    cp -p "$SRC/$f" "$RES/"
done
NUMERO=$(cd "$SRC" && git rev-list --count HEAD 2>/dev/null || echo 1)
cat > "$APP/Contents/Info.plist" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>$ID</string>
  <key>CFBundleName</key><string>SentiaVMS</string>
  <key>CFBundleDisplayName</key><string>SentiaVMS</string>
  <key>CFBundleExecutable</key><string>SentiaVMS</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
  <key>CFBundleShortVersionString</key><string>$VERSIONE</string>
  <key>CFBundleVersion</key><string>$NUMERO</string>
  <key>CFBundleDevelopmentRegion</key><string>en</string>
  <key>CFBundleLocalizations</key><array>$LINGUE</array>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>LSArchitecturePriority</key><array><string>arm64</string></array>
  <key>NSHighResolutionCapable</key><true/>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>LSUIElement</key><true/>
  <key>LSMultipleInstancesProhibited</key><true/>
  <key>NSLocalNetworkUsageDescription</key><string>SentiaVMS legge il video delle telecamere dalla rete di casa.</string>
</dict></plist>
PL

say "Copio Python e le librerie…"
cp -Rc "$AMB" "$RES/ambiente/python" 2>/dev/null || cp -R "$AMB" "$RES/ambiente/python"
PY="$RES/ambiente/python/bin/$PYV"
SP="$RES/ambiente/python/lib/$PYV/site-packages"
# le librerie devono essere quelle di requirements.lock, alla versione esatta
"$PY" -I - "$SRC/requirements.lock" <<'PYC' || die "l'ambiente Python non corrisponde a requirements.lock"
import importlib.metadata as m, re, sys
bad = []
for line in open(sys.argv[1]):
    line = line.split("#")[0].strip()
    if not line:
        continue
    name = re.split(r"[=@ ]", line)[0]
    want = line.split("==")[1].strip() if "==" in line else None
    try:
        have = m.version(name)
    except m.PackageNotFoundError:
        bad.append(f"{name}: manca"); continue
    if want and have != want:
        bad.append(f"{name}: {have} invece di {want}")
print("\n".join(bad))
sys.exit(1 if bad else 0)
PYC
cat > "$SP/sitecustomize.py" <<'PYS'
"""SentiaVMS: nessuna scrittura dentro l'app (la firma si romperebbe). Cache di Python, torch, Hugging Face e simili
in ~/Library/Caches/SentiaVMS; i modelli si leggono dalla cartella dei modelli, senza rete."""
import os
import sys

_CACHE = os.environ.get("SENTIAVMS_CACHE") or os.path.expanduser("~/Library/Caches/SentiaVMS")
sys.pycache_prefix = os.path.join(_CACHE, "pycache")
for _k, _v in (("XDG_CACHE_HOME", _CACHE), ("TORCH_HOME", os.path.join(_CACHE, "torch")),
               ("MPLCONFIGDIR", os.path.join(_CACHE, "matplotlib")), ("HF_HUB_OFFLINE", "1"),
               ("TRANSFORMERS_OFFLINE", "1"), ("HF_HUB_DISABLE_TELEMETRY", "1")):
    os.environ.setdefault(_k, _v)
PYS
find "$RES/ambiente/python" -name __pycache__ -type d -prune -exec rm -rf {} +
find "$RES/ambiente/python" -name .DS_Store -delete
# righe degli elenchi delle librerie che citano la cartella di chi ha costruito l'ambiente (file compilati nella cache)
IO="/Users/$(id -un)/"
find "$SP" -path "*.dist-info/RECORD" -exec grep -lF "$IO" {} + 2>/dev/null | while IFS= read -r f; do
    grep -vF "$IO" "$f" > "$f.pulito" || true; mv "$f.pulito" "$f"
done || true          # nessun elenco da ripulire (ambiente appena creato): non e' un errore
if grep -rIlF "$IO" "$RES/ambiente/python" >/dev/null 2>&1; then
    grep -rIlF "$IO" "$RES/ambiente/python" | head -5
    die "nell'ambiente Python ci sono percorsi della cartella di chi costruisce il pacchetto"
fi
"$PY" -I -c pass          # compila dentro l'app solo i moduli caricati prima di sitecustomize; poi piu' niente
# quei pochi file compilati non devono dipendere dalla data dei sorgenti: una copia che cambia le date (cp, zip) li
# farebbe riscrivere al primo avvio, dentro l'app, rompendo la firma (visto il 9/12 provando il pacchetto)
"$PY" -I - "$RES/ambiente/python" <<'PYC'
import importlib.util, py_compile, sys
from pathlib import Path
n = 0
for c in Path(sys.argv[1]).rglob("__pycache__/*.pyc"):
    src = Path(importlib.util.source_from_cache(str(c)))
    if src.exists():
        py_compile.compile(str(src), cfile=str(c), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
        n += 1
print(f"  {n} moduli di base precompilati")
PYC
mkdir -p "$RES/ambiente/ffmpeg/bin"
cp -p "$FF/bin/ffmpeg" "$FF/bin/ffprobe" "$RES/ambiente/ffmpeg/bin/"
[ -f "$FF/LICENZA_FFMPEG.txt" ] && cp -p "$FF/LICENZA_FFMPEG.txt" "$RES/ambiente/ffmpeg/"

say "Copio i file piccoli che accompagnano i modelli…"
"$PY" -I - "$SRC/modelli.json" "$MOD" "$RES/modelli_inclusi" <<'PYC' || die "file inclusi mancanti o diversi"
import hashlib, json, shutil, sys
from pathlib import Path
elenco, src, dst = json.load(open(sys.argv[1])), Path(sys.argv[2]), Path(sys.argv[3])
bad = n = 0
for g in elenco["gruppi"]:
    for f in g["file"]:
        if not f.get("incluso"):
            continue
        p = src / f["percorso"]
        if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != f["sha256"]:
            print("  manca o e' diverso:", f["percorso"]); bad += 1; continue
        (dst / f["percorso"]).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, dst / f["percorso"]); n += 1
print(f"  {n} file")
sys.exit(1 if bad else 0)
PYC
[ -e "$RES/modelli" ] && die "nel pacchetto non devono esserci modelli"
# installazione pulita: nel pacchetto nessuna impostazione e nessun dato di chi lo costruisce
# (ambiente e modelli_inclusi hanno i loro config.json di librerie e modelli: non sono impostazioni di SentiaVMS)
find "$APP" -path "$RES/ambiente" -prune -o -path "$RES/modelli_inclusi" -prune -o \( -name "config.json" -o -name "config.json.*" -o -name "*_dispositivi.json" -o -name "telegram_chat.json" \
    -o -name "smartlife_token.json" -o -name "*.sqlite" -o -name "CLAUDE.md" \) -print | grep -q . && die "nel pacchetto c'è un file di impostazioni o di dati"
/usr/bin/python3 "$QUI/controllo.py" "$RES/codice" || die "nel pacchetto ci sono dati personali"

say "Firmo l'app…"
if [ "$FIRMA" = "-" ]; then
    codesign --force -s - -r="designated => identifier \"$ID\"" "$APP" >/dev/null 2>&1
else
    cat > "$W/diritti.plist" <<'PL'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>com.apple.security.cs.allow-jit</key><true/>
  <key>com.apple.security.cs.allow-unsigned-executable-memory</key><true/>
  <key>com.apple.security.cs.disable-library-validation</key><true/>
</dict></plist>
PL
    # ogni eseguibile e libreria dentro l'app va firmato, dal piu' interno all'esterno
    find "$RES" -type f \( -name "*.so" -o -name "*.dylib" -o -perm +111 \) -print0 | while IFS= read -r -d '' f; do
        if file -b "$f" | grep -q "Mach-O"; then
            codesign --force --timestamp --options runtime --entitlements "$W/diritti.plist" -s "$FIRMA" "$f" >/dev/null 2>&1 || die "firma di $f"
        fi
    done
    codesign --force --timestamp --options runtime --entitlements "$W/diritti.plist" -s "$FIRMA" "$APP" || die "firma dell'app"
fi
codesign --verify --deep --strict "$APP" || die "firma dell'app non valida"

say "Creo SentiaVMS.dmg…"
# guida illustrata, un solo file bilingue (lingua del browser, selettore in alto) in due copie con il nome nelle due lingue
cp "$QUI/GUIDA_INSTALLAZIONE.html" "$W/Start here.html"
cp "$QUI/GUIDA_INSTALLAZIONE.html" "$W/Inizia da qui.html"
# finestra del disco: sfondo con i passi a vista (sfondo_dmg.py, normale + Retina in un .tiff) e icone al loro posto,
# scritte con dmgbuild (senza comandare il Finder: nessun permesso da chiedere)
"$PY" -I "$QUI/sfondo_dmg.py" "$W/sfondo"
tiffutil -cathidpicheck "$W/sfondo/sfondo.png" "$W/sfondo/sfondo@2x.png" -out "$W/sfondo/sfondo.tiff" >/dev/null 2>&1
cat > "$W/disco.py" <<PYD
import sys
sys.path.insert(0, "$QUI")
from sfondo_dmg import POSIZIONI, W, H, ICONA
volume_name = "SentiaVMS"
format = "ULFO"
files = ["$APP", "$W/Start here.html", "$W/Inizia da qui.html"]
symlinks = {"Applications": "/Applications"}
background = "$W/sfondo/sfondo.tiff"
icon_locations = POSIZIONI
icon_size = ICONA
text_size = 13
# il Finder di macOS recenti mostra comunque barra degli strumenti, percorso e stato (circa 124 punti in tutto, misurati
# il 9/12): la finestra è più alta del disegno di quel tanto, così lo sfondo si vede tutto senza barra di scorrimento
window_rect = ((200, 120), (W, H + 124))
default_view = "icon-view"
show_status_bar = show_tab_view = show_toolbar = show_pathbar = show_sidebar = False
show_icon_preview = False
arrange_by = None
PYD
mkdir -p "$USCITA"
rm -f "$USCITA/SentiaVMS.dmg"
STRUMENTI="$QUI/costruito/strumenti"
if [ ! -x "$STRUMENTI/bin/dmgbuild" ]; then
    say "Preparo lo strumento per la finestra del disco (una volta sola)…"
    "$PY" -I -m venv "$STRUMENTI" && "$STRUMENTI/bin/pip" install -q --disable-pip-version-check dmgbuild==1.6.7 \
        || die "strumento per il disco non installato (serve la rete la prima volta)"
fi
"$STRUMENTI/bin/dmgbuild" -s "$W/disco.py" SentiaVMS "$USCITA/SentiaVMS.dmg" >/dev/null || die "disco non creato"
if [ "$FIRMA" != "-" ]; then
    codesign --force --timestamp -s "$FIRMA" "$USCITA/SentiaVMS.dmg"
    if [ -n "$NOTAR" ]; then
        say "Mando il pacchetto ad Apple per la notarizzazione (può volerci qualche minuto)…"
        xcrun notarytool submit "$USCITA/SentiaVMS.dmg" --keychain-profile "$NOTAR" --wait || die "notarizzazione non riuscita"
        xcrun stapler staple "$USCITA/SentiaVMS.dmg"
    fi
fi
shasum -a 256 "$USCITA/SentiaVMS.dmg" | sed "s|$USCITA/||" > "$USCITA/SentiaVMS.dmg.sha256"
say "Fatto: $USCITA/SentiaVMS.dmg ($(du -h "$USCITA/SentiaVMS.dmg" | cut -f1)), app $(du -sh "$APP" | cut -f1)"
[ "$FIRMA" = "-" ] && say "Firma senza certificato Apple: su un altro Mac il primo avvio va abilitato da Impostazioni di Sistema › Privacy e sicurezza (spiegato in «Start here» / «Inizia da qui» dentro il pacchetto)."
exit 0
