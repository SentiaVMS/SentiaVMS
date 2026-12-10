"""Notifiche Alexa (solo libreria standard): annuncio sugli Echo con la foto del rilevamento sugli Echo Show.

Come funziona
- L'annuncio passa da Voice Monkey (skill Alexa di terzi, https://voicemonkey.io): POST
  https://api-v3.voicemonkey.io/announce con token, dispositivi, frase, lingua e immagine. Gli Echo senza schermo
  dicono solo la frase. GET /devices elenca gli Echo ("speakers") di un account: li sceglie la procedura guidata.
- L'Echo Show scarica la foto da un indirizzo internet: la foto col riquadro (la stessa di Telegram) va su un
  contenitore Cloudflare R2 dell'utente (compatibile S3) con un nome casuale. Gli Echo Show NON aprono i link firmati
  di R2 (provato il 20/11: schermo nero anche con foto piccole), quindi si usa l'indirizzo pubblico di sviluppo del
  bucket (`indirizzo_pubblico`, https://pub-….r2.dev: elenco del bucket chiuso, si apre solo un nome esatto) con il
  nome casuale; senza indirizzo pubblico resta il link firmato che scade dopo `minuti_link`.
  Niente "media_scale" nell'annuncio: con quel parametro l'Echo Show resta nero. Le foto piu' vecchie di `minuti_conservazione_foto` vengono cancellate a ogni invio.

config.json -> "notifiche_alexa": {frase (vecchia, solo ripiego: vedi sotto), mostra_foto, secondi_a_schermo,
solo_persone_confermate (non letta dal 26/11), intervallo_minimo_secondi, minuti_link, minuti_conservazione_foto,
account: [{nome, token, dispositivi: [{id, nome}], cloudflare_r2: {account_id, access_key_id, secret_access_key,
bucket, indirizzo_pubblico}}]}; ogni account e' un blocco a se' (si aggiunge con la procedura e si elimina tutto insieme).
Per camera: canale «alexa» dell'evento in camera["notifiche"] (ripiego: la vecchia voce "notifica_alexa"). Frasi per
evento: "notifiche_alexa"."frasi" = {"estraneo": "...", "accecamento": "..."} con {camera} e {ora}, scritte dalla
pagina Alexa delle Impostazioni; se mancano events.py usa le frasi di base (uguali a alexaPhraseDefaults in
tray/AlexaUI.swift). La «frase» vale solo per un annuncio senza frase propria (oggi nessun evento).

Uso (dalle Impostazioni; i dati segreti arrivano in JSON sull'ingresso standard, mai sulla riga di comando):
  alexa.py --dispositivi     {"token"} -> Echo dell'account
  alexa.py --verifica-r2     {account_id, access_key_id, secret_access_key, bucket} -> prova di caricamento
  alexa.py --prova-account   {account} -> annuncio di prova su quell'account
  alexa.py --prova           annuncio di prova su tutti gli account del config
"""
import datetime as dt
import hashlib
import hmac
import json
import logging
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:   # l'app lancia gli script con python -I
    sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
import lingua  # noqa: E402
from lingua import t  # noqa: E402
CONFIG = percorsi.config()
PREFIX = "sentiavms/"            # tutte le foto nel contenitore stanno qui: la pulizia tocca solo questa cartella
log = logging.getLogger("sentiavms")
_last: dict = {}             # tipo di evento -> ultimo annuncio (monotonic)
_lock = threading.Lock()


# --------------------------------------------------------------------------- impostazioni
def settings(cfg: dict) -> dict:
    return cfg.get("notifiche_alexa") or {}


def voice_language() -> str:
    """Lingua dell'annuncio di Voice Monkey = lingua del programma."""
    return "it-IT" if lingua.attuale() == "it" else "en-GB"


def event_phrase(cfg: dict, kind: str, default_it: str, default: str | None = None) -> str:
    """Frase dell'annuncio di un evento (notifiche_alexa.frasi.<kind>, con {camera} e {ora}). Vuota o uguale alla
    frase di base italiana (quella che le Impostazioni scrivono da sole): la frase di base nella lingua del programma
    (`default`, gia' tradotta; senza: t(default_it)). Una frase scritta dall'utente resta com'e'."""
    v = str((settings(cfg).get("frasi") or {}).get(kind) or "").strip()
    if not v or v == default_it:
        return default if default is not None else t(default_it)
    return v


def _filled(v) -> bool:
    return bool(str(v or "").strip()) and "INSERISCI" not in str(v)


def accounts(cfg: dict) -> list[dict]:
    return [a for a in settings(cfg).get("account", []) if isinstance(a, dict)]


def devices(acc: dict) -> list[str]:
    out = []
    for d in acc.get("dispositivi", []):
        v = d.get("id") if isinstance(d, dict) else d
        if _filled(v):
            out.append(str(v).strip())
    return out


def acc_ready(acc: dict) -> bool:
    return _filled(acc.get("token")) and bool(devices(acc))


def ready(cfg: dict) -> bool:
    """Almeno un account con codice ed Echo (a prescindere da acceso/spento)."""
    return any(acc_ready(a) for a in accounts(cfg))


def configured(cfg: dict) -> bool:
    """Alexa e' un canale: configurata = un account pronto (nessun interruttore, 2/12; si sceglie sulla telecamera)."""
    return ready(cfg)


def live(cfg: dict) -> dict:
    """Configurazione attuale su disco: le notifiche Alexa si accendono e spengono dal bot senza riavvio."""
    try:
        return json.loads(CONFIG.read_text())
    except Exception:
        return cfg


def r2_ok(r2: dict | None) -> bool:
    return isinstance(r2, dict) and all(_filled(r2.get(k)) for k in ("account_id", "access_key_id", "secret_access_key", "bucket"))


def photo_enabled(cfg: dict, acc: dict) -> bool:
    return bool(settings(cfg).get("mostra_foto", True)) and r2_ok(acc.get("cloudflare_r2"))


# --------------------------------------------------------------------------- Cloudflare R2 (firma S3 v4)
def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode(), hashlib.sha256).digest()


def _signing_key(secret: str, date: str, region: str, service: str = "s3") -> bytes:
    k = _sign(("AWS4" + secret).encode(), date)
    k = _sign(k, region)
    k = _sign(k, service)
    return _sign(k, "aws4_request")


def _quote(s: str, safe: str = "-_.~") -> str:
    return urllib.parse.quote(s, safe=safe)


class S3:
    """Client S3 minimo (PUT, DELETE, elenco, link firmato) per Cloudflare R2 o qualsiasi servizio compatibile."""

    def __init__(self, access_key: str, secret_key: str, host: str, bucket: str, region: str = "auto",
                 virtual_host: bool = False):
        self.ak, self.sk, self.region, self.bucket = access_key.strip(), secret_key.strip(), region, bucket.strip()
        # R2 usa indirizzi "host/contenitore/oggetto"; virtual_host (contenitore.host) serve solo per la prova con
        # l'esempio della documentazione AWS
        self.host = f"{self.bucket}.{host}" if virtual_host else host
        self.base_path = "" if virtual_host else "/" + _quote(self.bucket)

    @classmethod
    def from_r2(cls, r: dict) -> "S3":
        return cls(str(r["access_key_id"]), str(r["secret_access_key"]),
                   f"{str(r['account_id']).strip()}.r2.cloudflarestorage.com", str(r["bucket"]))

    def _path(self, key: str) -> str:
        return self.base_path + "/" + _quote(key, safe="-_.~/")

    def presign(self, key: str, expires: int, now: dt.datetime | None = None, method: str = "GET") -> str:
        now = now or dt.datetime.now(dt.timezone.utc)
        amz, date = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
        scope = f"{date}/{self.region}/s3/aws4_request"
        q = {"X-Amz-Algorithm": "AWS4-HMAC-SHA256", "X-Amz-Credential": f"{self.ak}/{scope}", "X-Amz-Date": amz,
             "X-Amz-Expires": str(int(expires)), "X-Amz-SignedHeaders": "host"}
        cq = "&".join(f"{_quote(k)}={_quote(v)}" for k, v in sorted(q.items()))
        path = self._path(key)
        creq = f"{method}\n{path}\n{cq}\nhost:{self.host}\n\nhost\nUNSIGNED-PAYLOAD"
        sts = f"AWS4-HMAC-SHA256\n{amz}\n{scope}\n{hashlib.sha256(creq.encode()).hexdigest()}"
        sig = hmac.new(_signing_key(self.sk, date, self.region), sts.encode(), hashlib.sha256).hexdigest()
        return f"https://{self.host}{path}?{cq}&X-Amz-Signature={sig}"

    def _request(self, method: str, path: str, query: dict | None = None, body: bytes = b"",
                 headers: dict | None = None, timeout: float = 30) -> tuple[int, bytes]:
        now = dt.datetime.now(dt.timezone.utc)
        amz, date = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
        scope = f"{date}/{self.region}/s3/aws4_request"
        payload = hashlib.sha256(body).hexdigest()
        h = {"host": self.host, "x-amz-content-sha256": payload, "x-amz-date": amz, **{k.lower(): v for k, v in (headers or {}).items()}}
        signed = ";".join(sorted(h))
        cq = "&".join(f"{_quote(k)}={_quote(v)}" for k, v in sorted((query or {}).items()))
        creq = "\n".join([method, path, cq, "".join(f"{k}:{str(h[k]).strip()}\n" for k in sorted(h)), signed, payload])
        sts = f"AWS4-HMAC-SHA256\n{amz}\n{scope}\n{hashlib.sha256(creq.encode()).hexdigest()}"
        sig = hmac.new(_signing_key(self.sk, date, self.region), sts.encode(), hashlib.sha256).hexdigest()
        h["authorization"] = f"AWS4-HMAC-SHA256 Credential={self.ak}/{scope}, SignedHeaders={signed}, Signature={sig}"
        url = f"https://{self.host}{path}" + (f"?{cq}" if cq else "")
        req = urllib.request.Request(url, data=body if method in ("PUT", "POST") else None, method=method,
                                     headers={k: v for k, v in h.items() if k != "host"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def put(self, key: str, data: bytes, ctype: str = "image/jpeg"):
        code, body = self._request("PUT", self._path(key), body=data, headers={"content-type": ctype})
        if code != 200:
            raise RuntimeError(f"caricamento su R2 non riuscito (HTTP {code}): {_s3_error(body)}")

    def delete(self, key: str):
        code, body = self._request("DELETE", self._path(key))
        if code not in (200, 204, 404):
            raise RuntimeError(f"cancellazione su R2 non riuscita (HTTP {code}): {_s3_error(body)}")

    def list(self, prefix: str) -> list[tuple[str, dt.datetime]]:
        out, token = [], None
        while True:
            q = {"list-type": "2", "prefix": prefix, **({"continuation-token": token} if token else {})}
            code, body = self._request("GET", self.base_path or "/", q)
            if code != 200:
                raise RuntimeError(f"elenco R2 non riuscito (HTTP {code}): {_s3_error(body)}")
            root = ET.fromstring(body)
            ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""
            for c in root.findall(f"{ns}Contents"):
                when = dt.datetime.fromisoformat(c.findtext(f"{ns}LastModified").replace("Z", "+00:00"))
                out.append((c.findtext(f"{ns}Key"), when))
            if root.findtext(f"{ns}IsTruncated") != "true":
                return out
            token = root.findtext(f"{ns}NextContinuationToken")


def _s3_error(body: bytes) -> str:
    try:
        root = ET.fromstring(body)
        return root.findtext("Code", "") + " " + root.findtext("Message", "")
    except Exception:
        return body[:200].decode(errors="replace")


def public_url(r2: dict, key: str) -> str | None:
    base = str(r2.get("indirizzo_pubblico") or "").strip().rstrip("/")
    return f"{base}/{key}" if base.startswith("https://") else None


def upload_photo(r2: dict, photo: bytes, minutes: float) -> str:
    """Carica la foto con un nome casuale; restituisce l'indirizzo pubblico (se c'e') o il link firmato a scadenza."""
    s3 = S3.from_r2(r2)
    key = f"{PREFIX}{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}-{secrets.token_urlsafe(18)}.jpg"
    s3.put(key, photo)
    return public_url(r2, key) or s3.presign(key, int(minutes * 60))


def cleanup(r2: dict, keep_minutes: float) -> int:
    """Cancella le foto piu' vecchie di keep_minutes (solo nella cartella delle camere)."""
    s3 = S3.from_r2(r2)
    limit = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=keep_minutes)
    n = 0
    for key, when in s3.list(PREFIX):
        if key.startswith(PREFIX) and when < limit:
            s3.delete(key)
            n += 1
    return n


# --------------------------------------------------------------------------- Voice Monkey
def _vm(path: str, body: dict, timeout: float = 20) -> tuple[bool, str]:
    req = urllib.request.Request("https://api-v3.voicemonkey.io/" + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return True, r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read()[:300].decode(errors='replace')}"
    except Exception as e:
        return False, str(e)


def list_speakers(token: str) -> list[dict]:
    """Echo ("speakers") dell'account Voice Monkey: [{id, nome}]."""
    req = urllib.request.Request("https://api-v3.voicemonkey.io/devices",
                                 headers={"Authorization": f"Bearer {token.strip()}"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise RuntimeError("codice non valido")
        raise RuntimeError(f"Voice Monkey non risponde (HTTP {e.code})")
    if not data.get("success", True):
        raise RuntimeError(str(data.get("message") or "codice non valido"))
    return [{"id": str(d.get("id")), "nome": str(d.get("name") or d.get("id"))}
            for d in data.get("data", []) if d.get("capability", "speakers") == "speakers"]


def announce(cfg: dict, acc: dict, speech: str, image_url: str | None = None) -> tuple[bool, str]:
    s = settings(cfg)
    body = {"token": str(acc["token"]).strip(), "device": devices(acc), "speech": speech, "language": voice_language()}
    if image_url:
        body["image"] = image_url
        body["display_seconds"] = int(float(s.get("secondi_a_schermo", 60)))
    return _vm("announce", body)


def _send_account(cfg: dict, acc: dict, speech: str, photo: bytes | None, cam: str):
    s = settings(cfg)
    who = acc.get("nome") or "Alexa"
    url = None
    if photo is not None and photo_enabled(cfg, acc):
        try:
            url = upload_photo(acc["cloudflare_r2"], photo, float(s.get("minuti_link", 15)))
        except Exception as e:
            log.warning("[%s] Alexa (%s): foto non caricata (%s), annuncio solo a voce", cam, who, e)
    for attempt in range(3):
        ok, info = announce(cfg, acc, speech, url)
        if ok:
            log.info("[%s] Alexa (%s): annuncio consegnato%s", cam, who, " con foto" if url else "")
            break
        log.warning("[%s] Alexa (%s): annuncio non riuscito: %s (tentativo %d)", cam, who, info, attempt + 1)
        if info.startswith(("HTTP 400", "HTTP 401", "HTTP 403", "HTTP 404")):
            break   # codice o dispositivo sbagliati: inutile riprovare
        time.sleep(3 * (attempt + 1))
    if photo_enabled(cfg, acc):
        try:
            n = cleanup(acc["cloudflare_r2"], float(s.get("minuti_conservazione_foto", 60)))
            if n:
                log.info("Alexa (%s): cancellate %d foto vecchie", who, n)
        except Exception as e:
            log.warning("Alexa (%s): pulizia dello spazio foto non riuscita: %s", who, e)


def notify(cfg: dict, cam: str, when: str, photo: Path | None, speech: str | None = None, kind: str = "persona"):
    """Evento che notifica (26/11: «estraneo» o «accecamento», notifiche.py): annuncio a ogni account, in thread a parte
    (la rete non rallenta mai il riconoscimento). speech: frase dell'evento con {camera}/{ora} (senza: la «frase» del
    config); intervallo_minimo_secondi vale per tipo di evento (un accecamento non e' zittito da un estraneo appena
    annunciato)."""
    cfg = live(cfg)
    if not configured(cfg):
        log.info("[%s] Alexa: notifiche spente, nessun annuncio", cam)
        return
    s = settings(cfg)
    gap = float(s.get("intervallo_minimo_secondi", 60))
    with _lock:
        ago = time.monotonic() - _last.get(kind, -1e9)
        if ago < gap:
            log.info("[%s] Alexa: annuncio non inviato, l'ultimo %.0f s fa (intervallo minimo %.0f s)", cam, ago, gap)
            return
        _last[kind] = time.monotonic()
    speech = str(speech or s.get("frase") or t("Persona vista da {camera} alle {ora}"))
    speech = speech.replace("{camera}", cam).replace("{ora}", when[:5])
    data = photo.read_bytes() if photo and photo.exists() else None   # letta subito: il file poi viene rinominato
    for acc in accounts(cfg):
        if acc_ready(acc):
            threading.Thread(target=_send_account, args=(cfg, acc, speech, data, cam), daemon=True).start()


# --------------------------------------------------------------------------- uso da terminale
def _last_event_photo() -> bytes:
    jpgs = sorted(Path("~/Movies/SentiaVMS").expanduser().glob("*/20*/*/*/EVENTS/*.jpg"), key=lambda p: p.stat().st_mtime)
    return jpgs[-1].read_bytes() if jpgs else _test_image()


def verify_r2(r2: dict) -> None:
    """Carica una foto di prova, controlla che il link firmato si apra da internet e la cancella."""
    s3 = S3.from_r2(r2)
    key = f"{PREFIX}prova-{secrets.token_urlsafe(12)}.jpg"
    s3.put(key, _test_image())
    try:
        url = public_url(r2, key) or s3.presign(key, 120)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        for attempt in range(6):   # l'indirizzo pubblico appena acceso puo' metterci qualche secondo
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    r.read(16)
                break
            except urllib.error.HTTPError as e:
                if e.code != 404 or attempt == 5:
                    raise
                time.sleep(5)
    except urllib.error.HTTPError as e:
        what = "l'indirizzo pubblico non apre la foto" if public_url(r2, key) else "il link alla foto non si apre"
        raise RuntimeError(f"{what} (HTTP {e.code})")
    finally:
        s3.delete(key)


def test_account(cfg: dict, acc: dict) -> list[str]:
    lines = []
    url = None
    if photo_enabled(cfg, acc):
        try:
            url = upload_photo(acc["cloudflare_r2"], _last_event_photo(), float(settings(cfg).get("minuti_link", 15)))
            lines.append(t("Foto caricata."))
        except Exception as e:
            lines.append(t("Foto non riuscita: {errore}", errore=e))
    ok, info = announce(cfg, acc, t("Prova delle notifiche delle telecamere."), url)
    lines.append(t("Annuncio inviato agli Echo.") if ok else t("Annuncio non riuscito: {errore}", errore=info))
    if photo_enabled(cfg, acc):
        try:
            cleanup(acc["cloudflare_r2"], float(settings(cfg).get("minuti_conservazione_foto", 60)))
        except Exception:
            pass
    return lines


# errori della verifica di R2 -> frase per la procedura e passo da correggere (la procedura offre «Torna al passo»)
_R2_ERRORS = [   # frasi come funzioni: tradotte al momento, nella lingua del programma
    (("InvalidAccessKeyId", "SignatureDoesNotMatch", "InvalidArgument"), "chiave",
     lambda: t("La chiave d'accesso non è giusta: ricopia «Access Key ID» e «Secret Access Key» (passo «Crea la chiave d'accesso»).")),
    (("NoSuchBucket",), "spazio",
     lambda: t("Non esiste uno spazio con questo nome: controlla il nome nel passo «Crea lo spazio per le foto».")),
    (("AccessDenied",), "chiave",
     lambda: t("La chiave d'accesso non può scrivere in questo spazio: nel passo «Crea la chiave d'accesso» scegli «Object Read & Write» e proprio questo spazio (passo «Crea lo spazio per le foto»).")),  # noqa: E501
    (("nodename nor servname", "Name or service not known", "getaddrinfo", "No address associated"), "account_id",
     lambda: t("L'Account ID non è giusto: ricopialo nel passo «Copia l'Account ID».")),
    (("l'indirizzo pubblico non apre la foto",), "indirizzo",
     lambda: t("L'indirizzo pubblico non apre la foto: controlla di averlo acceso e copiato per intero (passo «Accendi l'indirizzo pubblico»).")),  # noqa: E501
]


def r2_error_text(text: str) -> tuple[str, str | None]:
    """Errore grezzo di --verifica-r2 -> (frase per l'utente, passo da correggere o None se non riconosciuto)."""
    for keys, step, msg in _R2_ERRORS:
        if any(k in text for k in keys):
            return msg(), step
    return text, None


def _stdin_json() -> dict:
    try:
        return json.loads(sys.stdin.read() or "{}")
    except Exception:
        return {}


def _cli() -> int:
    a = sys.argv
    if "--dispositivi" in a:
        try:
            print(json.dumps({"ok": True, "dispositivi": list_speakers(str(_stdin_json().get("token", "")))}))
        except Exception as e:
            print(json.dumps({"ok": False, "errore": str(e)}))
        return 0
    if "--verifica-r2" in a:
        try:
            verify_r2(_stdin_json())
            print(json.dumps({"ok": True}))
        except Exception as e:
            text = str(e)
            # R2 appena attivato: Cloudflare non ha ancora il certificato dell'indirizzo dell'account (problema
            # noto, da minuti a qualche ora); succede prima di qualsiasi chiave, quindi i dati possono essere giusti
            pending = "HANDSHAKE_FAILURE" in text.upper() or "handshake failure" in text
            if pending:
                print(json.dumps({"ok": False, "in_attesa": True,
                                  "errore": t("Cloudflare non ha ancora attivato l'accesso al tuo spazio R2")},
                                 ensure_ascii=False))
            else:
                msg, step = r2_error_text(text)
                print(json.dumps({"ok": False, "in_attesa": False, "errore": msg, "passo": step}, ensure_ascii=False))
        return 0
    if "--prova-account" in a:
        cfg = json.loads(CONFIG.read_text())
        lines = test_account(cfg, _stdin_json().get("account", {}))
        print(json.dumps({"ok": lines[-1] == t("Annuncio inviato agli Echo."), "righe": lines}, ensure_ascii=False))
        return 0
    if "--prova" in a:
        cfg = json.loads(CONFIG.read_text())
        if not accounts(cfg):
            print(t("Nessun account Alexa: aggiungilo dalle Impostazioni."))
            return 1
        out = []
        for acc in accounts(cfg):
            out.append(f"{acc.get('nome', 'Alexa')}: " + " ".join(test_account(cfg, acc)))
        print("\n".join(out))
        return 0
    print(__doc__)
    return 0


def _test_image() -> bytes:
    """Immagine grigia 640x360 fatta con ffmpeg, se non c'e' ancora nessuna foto di evento."""
    import subprocess
    return subprocess.run([percorsi.ffmpeg(), "-loglevel", "error", "-f", "lavfi", "-i", "color=gray:s=640x360",
                           "-frames:v", "1", "-f", "mjpeg", "pipe:1"], capture_output=True, check=True).stdout


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    sys.exit(_cli())
