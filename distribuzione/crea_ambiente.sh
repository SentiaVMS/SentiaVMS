#!/bin/bash
# Crea da zero l'ambiente Python di SentiaVMS (9/12): CPython 3.12 autonomo (python-build-standalone, versione e impronta
# fissate) + le librerie di requirements.lock alle versioni esatte. Serve a chi compila dai sorgenti e a pacchetto.sh.
#
#   distribuzione/crea_ambiente.sh [cartella di uscita]      (predefinita: distribuzione/costruito/python)
#
# Scarica circa 25 MB di Python e circa 1,5 GB di librerie da PyPI (una, mlx-vlm, da GitHub a un commit fissato: serve
# git). Non tocca il Python del sistema ne' un'app gia' installata.
set -euo pipefail
QUI="$(cd "$(dirname "$0")" && pwd)"; SRC="$(dirname "$QUI")"
OUT="${1:-$QUI/costruito/python}"
PBS_TAG=20260807
PBS_FILE="cpython-3.12.13+${PBS_TAG}-aarch64-apple-darwin-install_only.tar.gz"
PBS_SHA=4201588fc5051c2ba988abbe1f033d318965ee378fadf7fb7ef79882ba7be84b
die() { printf 'ERRORE: %s\n' "$*" >&2; exit 1; }
[ "$(uname -m)" = "arm64" ] || die "SentiaVMS funziona solo sui Mac con processore Apple"
[ -e "$OUT" ] && die "$OUT esiste già: cancellala o indica un'altra cartella"
W="$(mktemp -d "${TMPDIR:-/tmp}/sentiavms-ambiente.XXXXXX")"
trap 'rm -rf "$W"' EXIT
echo "Scarico Python 3.12.13…"
curl -fsSL -o "$W/python.tar.gz" "https://github.com/astral-sh/python-build-standalone/releases/download/$PBS_TAG/${PBS_FILE//+/%2B}"
[ "$(shasum -a 256 "$W/python.tar.gz" | cut -d' ' -f1)" = "$PBS_SHA" ] || die "il Python scaricato non è quello atteso"
tar -xzf "$W/python.tar.gz" -C "$W"
[ -x "$W/python/bin/python3.12" ] || die "archivio di Python inatteso"
echo "Installo le librerie di requirements.lock (qualche minuto)…"
# l'elenco è completo e alle versioni esatte: --no-deps impedisce che pip ne scelga altre
"$W/python/bin/python3.12" -I -m pip install --disable-pip-version-check --no-warn-script-location -q --no-deps \
    --no-cache-dir -r "$SRC/requirements.lock" || die "installazione delle librerie non riuscita"
"$W/python/bin/python3.12" -I -m pip check || die "le librerie installate non sono coerenti fra loro"
mkdir -p "$(dirname "$OUT")"
mv "$W/python" "$OUT"
echo "Fatto: $OUT ($(du -sh "$OUT" | cut -f1))"
