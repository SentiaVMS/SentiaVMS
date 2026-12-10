#!/bin/bash
# Disinstalla SentiaVMS.app (docs/APP_NATIVA.md). Sostituisce uninstall.sh.
# Toglie l'app (con dentro Python, librerie, ffmpeg e modelli), l'avvio all'accesso e le cache.
# TIENE: registrazioni, archivio dell'analisi, impostazioni e dati dell'app (~/Library/Application Support/SentiaVMS)
# e il registro del programma (~/Library/Logs/SentiaVMS).
set -euo pipefail
APP="${SENTIAVMS_APP:-/Applications/SentiaVMS.app}"
UIDN=$(id -u)
printf 'Disinstallo %s? Le registrazioni, l'"'"'archivio e le impostazioni restano. [s/N] ' "$APP"
read -r r
[ "$r" = "s" ] || [ "$r" = "S" ] || { echo "Annullato."; exit 0; }
for L in local.sentiavms.accesso local.sentiavms.servizio; do      # prima l'app (icona), poi la sorveglianza (chiude gli eventi)
    launchctl bootout "gui/$UIDN/$L" 2>/dev/null || true
    for _ in $(seq 1 70); do launchctl print "gui/$UIDN/$L" >/dev/null 2>&1 || break; sleep 0.5; done
done
pkill -x SentiaVMS 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/local.sentiavms.accesso.plist" "$HOME/Library/LaunchAgents/local.sentiavms.servizio.plist"
rm -rf "$APP" "$HOME/Library/Caches/SentiaVMS"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -u "$APP" \
    >/dev/null 2>&1 || true
echo "SentiaVMS disinstallata. Restano i dati in ~/Library/Application Support/SentiaVMS e le registrazioni."
