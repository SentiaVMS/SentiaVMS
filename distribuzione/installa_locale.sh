#!/bin/bash
# Installa su QUESTO Mac il pacchetto costruito da pacchetto.sh, come farebbe un utente trascinando l'app in
# Applicazioni, ma aspettando che SentiaVMS abbia finito cio' che sta facendo. Impostazioni, registrazioni, analisi e
# modelli scaricati stanno fuori dall'app e restano come sono. La versione di prima resta da parte finche' non la si
# cancella (--cancella-precedente), per poter tornare indietro.
#
#   distribuzione/installa_locale.sh [--chiusa] [SentiaVMS.dmg]      installa e riapre l'app (--chiusa: la lascia chiusa)
#   distribuzione/installa_locale.sh --cancella-precedente        cancella la versione di prima messa da parte
#   distribuzione/installa_locale.sh --torna-indietro             rimette la versione di prima
set -euo pipefail
QUI="$(cd "$(dirname "$0")" && pwd)"; CODE="$(dirname "$QUI")"
APP=/Applications/SentiaVMS.app
DATI="$HOME/Library/Application Support/SentiaVMS"
PREC="$HOME/Library/Application Support/SentiaVMS.versione_precedente/SentiaVMS.app"
UIDN=$(id -u); SERVICE=local.sentiavms.servizio; TRAY=local.sentiavms.accesso
AGENT="$HOME/Library/LaunchAgents/$TRAY.plist"
say() { printf '%s\n' "$*"; }
die() { printf 'ERRORE: %s\n' "$*" >&2; exit 1; }
stop_job() {
    launchctl bootout "gui/$UIDN/$1" 2>/dev/null || true
    for _ in $(seq 1 70); do launchctl print "gui/$UIDN/$1" >/dev/null 2>&1 || return 0; sleep 0.5; done
}
ferma() {
    say "Aspetto che SentiaVMS abbia finito ciò che sta facendo…"
    calm=0
    while [ $calm -lt 10 ]; do
        b=""
        r=$(curl -s -m 3 http://127.0.0.1:47811/carico 2>/dev/null || true)
        [ -n "$r" ] && b=$(/usr/bin/python3 -c 'import json,sys
d=json.loads(sys.argv[1]); print("; ".join(d.get("eventi_aperti",[])+d.get("interventi",[])+d.get("occupato",[])))' "$r" 2>/dev/null || true)
        [ -e "$DATI/.modifiche_non_salvate" ] && b="$b modifiche non salvate nelle Impostazioni"
        [ -e "$DATI/.spostamento_in_corso" ] && b="$b spostamento delle cartelle in corso"
        if [ -n "$b" ]; then calm=0; say "  in corso: $b"; sleep 5; else calm=$((calm + 1)); sleep 1; fi
    done
    stop_job "$TRAY"; pkill -x SentiaVMS 2>/dev/null || true; stop_job "$SERVICE"
}
avvia() {
    if [ -f "$AGENT" ]; then launchctl bootstrap "gui/$UIDN" "$AGENT"; else open -g "$APP"; fi
    say "Controllo che il programma sia ripartito…"
    for _ in $(seq 1 90); do
        if launchctl print "gui/$UIDN/$SERVICE" >/dev/null 2>&1 && curl -s -m 2 http://127.0.0.1:47811/carico >/dev/null; then say "Il programma risponde."; return 0; fi
        sleep 2
    done
    say "ATTENZIONE: il programma non risponde dopo 3 minuti (con telecamere accese e modelli mancanti aspetta l'assistente)."
    return 1
}
collega() {   # sviluppo: .venv e models di questa cartella puntano all'app e alla cartella dei modelli
    rm -f "$CODE/.venv" "$CODE/models"
    ln -s "$APP/Contents/Resources/ambiente/python" "$CODE/.venv"
    if [ -d "$APP/Contents/Resources/modelli" ]; then ln -s "$APP/Contents/Resources/modelli" "$CODE/models"; else ln -s "$DATI/modelli" "$CODE/models"; fi
}
case "${1:-}" in
    --cancella-precedente)
        [ -d "$PREC" ] || { say "Non c'è nessuna versione di prima da cancellare."; exit 0; }
        say "Cancello la versione di prima ($(du -sh "$PREC" | cut -f1))…"; rm -rf "$(dirname "$PREC")"; say "Fatto."; exit 0 ;;
    --torna-indietro)
        [ -d "$PREC" ] || die "non c'è nessuna versione di prima"
        ferma; rm -rf "$APP"; mv "$PREC" "$APP"; rmdir "$(dirname "$PREC")" 2>/dev/null || true; collega; avvia; exit $? ;;
esac
CHIUSA=""; [ "${1:-}" = "--chiusa" ] && { CHIUSA=1; shift; }
DMG="${1:-$QUI/costruito/SentiaVMS.dmg}"
[ -f "$DMG" ] || die "pacchetto non trovato: $DMG (distribuzione/pacchetto.sh)"
M="$(mktemp -d "${TMPDIR:-/tmp}/sentiavms-installa.XXXXXX")"
trap 'hdiutil detach -quiet "$M" 2>/dev/null || true; rmdir "$M" 2>/dev/null || true' EXIT
hdiutil attach -quiet -nobrowse -readonly -mountpoint "$M" "$DMG"
codesign --verify --deep --strict "$M/SentiaVMS.app" || die "il pacchetto ha una firma non valida"
[ -d "$APP" ] && ferma
if [ -d "$APP" ]; then
    [ -d "$PREC" ] && die "c'è già una versione di prima da parte: prima --cancella-precedente o --torna-indietro"
    mkdir -p "$(dirname "$PREC")"; mv "$APP" "$PREC"
    say "Versione di prima messa da parte."
fi
say "Copio la nuova app in Applicazioni…"
ditto "$M/SentiaVMS.app" "$APP"
codesign --verify --deep --strict "$APP" || die "firma dell'app installata non valida"
LSR=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
touch "$APP"; "$LSR" -f "$APP" >/dev/null 2>&1 || true
collega
if [ -n "$CHIUSA" ]; then say "App installata e lasciata chiusa."; exit 0; fi
avvia
