#!/bin/bash
# ffmpeg ridistribuibile per il pacchetto pubblico di SentiaVMS (9/12). Quello di Homebrew e' compilato con parti GPL
# (x264, x265) e con molte librerie esterne: qui si compila dai sorgenti ufficiali SOLO con le parti proprie di ffmpeg
# (licenza LGPL 2.1+), in un solo eseguibile senza librerie di Homebrew. SentiaVMS usa: lettura RTSP, copia dei flussi,
# decodifica H.264/HEVC (anche VideoToolbox), AAC, MPEG-TS, MP4, JPEG, PNG, fps/scale/curves: tutto nativo.
#
#   distribuzione/compila_ffmpeg.sh <cartella di uscita>     ->  <uscita>/bin/ffmpeg, ffprobe e <uscita>/LICENZA_FFMPEG.txt
#
# I sorgenti si scaricano da ffmpeg.org (circa 11 MB) e si verificano con l'impronta fissata qui sotto.
set -euo pipefail
V=8.1
SHA="${FFMPEG_SHA256:-b072aed6871998cce9b36e7774033105ca29e33632be5b6347f3206898e0756a}"   # ffmpeg-8.1.tar.xz scaricato il 9/12 da ffmpeg.org
OUT="${1:?cartella di uscita}"
W="$(mktemp -d "${TMPDIR:-/tmp}/sentiavms-ffmpeg.XXXXXX")"
trap 'rm -rf "$W"' EXIT
curl -fsSL -o "$W/ffmpeg.tar.xz" "https://ffmpeg.org/releases/ffmpeg-$V.tar.xz"
GOT="$(shasum -a 256 "$W/ffmpeg.tar.xz" | cut -d' ' -f1)"
if [ -n "$SHA" ] && [ "$SHA" != "$GOT" ]; then echo "ERRORE: i sorgenti scaricati non sono quelli attesi ($GOT)" >&2; exit 1; fi
[ -n "$SHA" ] || echo "Impronta dei sorgenti (da fissare in questo script): $GOT"
tar -xf "$W/ffmpeg.tar.xz" -C "$W"
cd "$W/ffmpeg-$V"
# il kit degli Strumenti da riga di comando puo' essere piu' nuovo del compilatore di Xcode (9/12: «unknown architecture»
# al collegamento): si usa quello di Xcode
X="$(xcode-select -p)/Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk"
[ -d "$X" ] && export SDKROOT="$X"
# niente --enable-gpl / --enable-nonfree; --disable-autodetect: nessuna libreria esterna trovata per caso
./configure --cc=clang --prefix="$W/out" --disable-autodetect --enable-zlib --enable-videotoolbox --enable-audiotoolbox \
    --enable-static --disable-shared --disable-doc --disable-ffplay --disable-debug \
    --extra-cflags="-mmacosx-version-min=14.0" --extra-ldflags="-mmacosx-version-min=14.0" > "$W/registro.txt" 2>&1 || { tail -5 "$W/registro.txt"; tail -25 ffbuild/config.log; exit 1; }
nice -n 10 make -j"${FFMPEG_JOBS:-6}" > "$W/registro.txt" 2>&1 || { tail -15 "$W/registro.txt"; exit 1; }
make install > "$W/registro.txt" 2>&1 || { tail -15 "$W/registro.txt"; exit 1; }
mkdir -p "$OUT/bin"
cp "$W/out/bin/ffmpeg" "$W/out/bin/ffprobe" "$OUT/bin/"
{ echo "ffmpeg $V, compilato dai sorgenti ufficiali (https://ffmpeg.org/releases/ffmpeg-$V.tar.xz) senza parti GPL."
  echo "Licenza: GNU Lesser General Public License 2.1 o successiva. Opzioni:"; "$OUT/bin/ffmpeg" -version | sed -n 3p; echo
  cat COPYING.LGPLv2.1; } > "$OUT/LICENZA_FFMPEG.txt"
"$OUT/bin/ffmpeg" -version | head -1
if "$OUT/bin/ffmpeg" -version | grep -q -- "--enable-gpl"; then echo "ERRORE: compilato con parti GPL" >&2; exit 1; fi
if otool -L "$OUT/bin/ffmpeg" | grep -q "/opt/homebrew"; then echo "ERRORE: dipende da Homebrew" >&2; exit 1; fi
echo "Fatto: $OUT"
