"""Client ONVIF minimo (solo libreria standard) per le telecamere che lo hanno, es. EZVIZ con RTSP acceso.

Serve a:
  - trovare le telecamere in rete locale (WS-Discovery, multicast 239.255.255.250:3702, nessuna password);
  - leggere i profili video (risoluzione, indirizzo RTSP, se hanno il PTZ);
  - muovere il PTZ (ContinuousMove / Stop).
Autenticazione: WS-Security UsernameToken (digest); se la camera la rifiuta, HTTP digest.
Utente e password sono quelli dell'url RTSP in config (EZVIZ: admin + codice di verifica sull'etichetta).
"""
import base64
import hashlib
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from xml.etree import ElementTree as ET

NS = {
    "s": "http://www.w3.org/2003/05/soap-envelope",
    "tds": "http://www.onvif.org/ver10/device/wsdl",
    "trt": "http://www.onvif.org/ver10/media/wsdl",
    "tptz": "http://www.onvif.org/ver20/ptz/wsdl",
    "tt": "http://www.onvif.org/ver10/schema",
}


class OnvifError(Exception):
    pass


def _security(user: str, password: str) -> str:
    nonce = os.urandom(16)
    created = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    digest = base64.b64encode(hashlib.sha1(nonce + created.encode() + password.encode()).digest()).decode()
    return (
        '<Security s:mustUnderstand="1" xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">'
        f"<UsernameToken><Username>{user}</Username>"
        '<Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">'
        f"{digest}</Password>"
        '<Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-soap-message-security-1.0#Base64Binary">'
        f"{base64.b64encode(nonce).decode()}</Nonce>"
        f'<Created xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">{created}</Created>'
        "</UsernameToken></Security>"
    )


class Camera:
    def __init__(self, host: str, port: int, user: str, password: str, timeout: float = 5):
        self.host, self.port, self.user, self.password, self.timeout = host, port, user, password, timeout
        self.device_url = f"http://{host}:{port}/onvif/device_service"
        self.http_digest = False  # True dopo un rifiuto del WS-Security
        self._services: dict[str, str] | None = None

    @classmethod
    def from_rtsp(cls, rtsp_url: str, port: int = 80, timeout: float = 5) -> "Camera":
        u = urllib.parse.urlsplit(rtsp_url)
        if not u.hostname:
            raise OnvifError("IP non trovato nell'url RTSP")
        return cls(u.hostname, port, urllib.parse.unquote(u.username or "admin"),
                   urllib.parse.unquote(u.password or ""), timeout)

    def call(self, url: str, body: str) -> ET.Element:
        header = "" if self.http_digest else f"<s:Header>{_security(self.user, self.password)}</s:Header>"
        env = (f'<?xml version="1.0" encoding="UTF-8"?><s:Envelope xmlns:s="{NS["s"]}" '
               f'xmlns:tds="{NS["tds"]}" xmlns:trt="{NS["trt"]}" xmlns:tptz="{NS["tptz"]}" xmlns:tt="{NS["tt"]}">'
               f"{header}<s:Body>{body}</s:Body></s:Envelope>")
        req = urllib.request.Request(url, env.encode(), {"Content-Type": "application/soap+xml; charset=utf-8"})
        opener = urllib.request.build_opener()
        if self.http_digest:
            pm = urllib.request.HTTPPasswordMgrWithDefaultRealm()
            pm.add_password(None, url, self.user, self.password)
            opener = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(pm))
        try:
            data = opener.open(req, timeout=self.timeout).read()
        except urllib.error.HTTPError as e:
            data = e.read()
            if e.code in (400, 401, 500) and not self.http_digest and (e.code == 401 or b"NotAuthorized" in data):
                self.http_digest = True
                return self.call(url, body)
            if e.code == 401 or b"NotAuthorized" in data:
                raise OnvifError("utente o password ONVIF rifiutati (EZVIZ: admin + codice di verifica)") from None
            fault = re.search(rb"<[^>]*Text[^>]*>([^<]+)<", data)
            raise OnvifError(f"errore ONVIF {e.code}: {fault.group(1).decode() if fault else ''}".strip()) from None
        except (urllib.error.URLError, OSError) as e:
            raise OnvifError(f"camera non raggiungibile su {self.host}:{self.port} ({getattr(e, 'reason', e)})") from None
        root = ET.fromstring(data)
        return root.find("s:Body", NS)

    def services(self) -> dict[str, str]:
        if self._services is None:
            b = self.call(self.device_url, "<tds:GetCapabilities><tds:Category>All</tds:Category></tds:GetCapabilities>")
            out = {}
            for name in ("Device", "Media", "PTZ"):
                x = b.find(f".//tt:{name}/tt:XAddr", NS)
                if x is not None and x.text:
                    # alcune camere rispondono con l'IP interno o senza porta: si tiene il percorso, host nostro
                    path = urllib.parse.urlsplit(x.text.strip()).path or "/onvif/device_service"
                    out[name] = f"http://{self.host}:{self.port}{path}"
            self._services = out
        return self._services

    def device_info(self) -> dict:
        b = self.call(self.device_url, "<tds:GetDeviceInformation/>")
        r = b.find("tds:GetDeviceInformationResponse", NS)
        return {c.tag.split("}")[1]: (c.text or "") for c in (r if r is not None else [])}

    def profiles(self) -> list[dict]:
        media = self.services().get("Media")
        if not media:
            raise OnvifError("la camera non dichiara il servizio Media")
        b = self.call(media, "<trt:GetProfiles/>")
        out = []
        for p in b.findall(".//trt:Profiles", NS):
            w = p.find(".//tt:VideoEncoderConfiguration/tt:Resolution/tt:Width", NS)
            h = p.find(".//tt:VideoEncoderConfiguration/tt:Resolution/tt:Height", NS)
            enc = p.find(".//tt:VideoEncoderConfiguration/tt:Encoding", NS)
            src = p.find(".//tt:VideoSourceConfiguration/tt:SourceToken", NS)
            out.append({
                "token": p.get("token"),
                "nome": (p.findtext("tt:Name", "", NS) or "").strip(),
                "risoluzione": f"{w.text}x{h.text}" if w is not None and h is not None else "?",
                "codifica": enc.text if enc is not None else "?",
                "sorgente": src.text if src is not None else "",
                "ptz": p.find("tt:PTZConfiguration", NS) is not None,
            })
        return out

    def stream_uri(self, token: str) -> str:
        b = self.call(self.services()["Media"],
                      "<trt:GetStreamUri><trt:StreamSetup><tt:Stream>RTP-Unicast</tt:Stream><tt:Transport>"
                      f"<tt:Protocol>RTSP</tt:Protocol></tt:Transport></trt:StreamSetup><trt:ProfileToken>{token}"
                      "</trt:ProfileToken></trt:GetStreamUri>")
        return (b.findtext(".//tt:Uri", "", NS) or "").strip()

    def ptz_profile(self, wanted: str = "") -> str:
        """Token del profilo da usare per il PTZ: quello indicato in config, altrimenti il primo con il PTZ."""
        profs = self.profiles()
        if wanted:
            for p in profs:
                if wanted in (p["token"], p["nome"]):
                    return p["token"]
            raise OnvifError(f"profilo ONVIF '{wanted}' non trovato")
        for p in profs:
            if p["ptz"]:
                return p["token"]
        raise OnvifError("nessun profilo ONVIF con il PTZ")

    def continuous_move(self, token: str, x: float, y: float):
        ptz = self.services().get("PTZ")
        if not ptz:
            raise OnvifError("la camera non dichiara il servizio PTZ")
        self.call(ptz, f"<tptz:ContinuousMove><tptz:ProfileToken>{token}</tptz:ProfileToken><tptz:Velocity>"
                       f'<tt:PanTilt x="{x:.2f}" y="{y:.2f}"/></tptz:Velocity></tptz:ContinuousMove>')

    def stop(self, token: str):
        ptz = self.services().get("PTZ")
        if not ptz:
            raise OnvifError("la camera non dichiara il servizio PTZ")
        self.call(ptz, f"<tptz:Stop><tptz:ProfileToken>{token}</tptz:ProfileToken>"
                       "<tptz:PanTilt>true</tptz:PanTilt><tptz:Zoom>false</tptz:Zoom></tptz:Stop>")


def discover(wait: float = 3.0) -> list[dict]:
    """Telecamere ONVIF in rete locale (WS-Discovery): IP, indirizzo del servizio, nome/modello se dichiarati."""
    msg = ('<?xml version="1.0" encoding="UTF-8"?><e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
           'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
           'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" xmlns:dn="http://www.onvif.org/ver10/network/wsdl">'
           f"<e:Header><w:MessageID>uuid:{uuid.uuid4()}</w:MessageID>"
           "<w:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>"
           "<w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action></e:Header>"
           "<e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body></e:Envelope>")
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
    s.settimeout(0.5)
    found: dict[str, dict] = {}
    try:
        for _ in range(2):
            s.sendto(msg.encode(), ("239.255.255.250", 3702))
        end = time.monotonic() + wait
        while time.monotonic() < end:
            try:
                data, (ip, _) = s.recvfrom(65535)
            except socket.timeout:
                continue
            text = data.decode(errors="replace")
            xaddrs = re.search(r"<[^>]*XAddrs>([^<]+)<", text)
            scopes = re.search(r"<[^>]*Scopes>([^<]+)<", text)
            info = {"ip": ip, "servizio": xaddrs.group(1).split()[0] if xaddrs else ""}
            for sc in (scopes.group(1).split() if scopes else []):
                m = re.match(r"onvif://www\.onvif\.org/(name|hardware|MAC)/(.+)", sc)
                if m:
                    info[m.group(1).lower()] = urllib.parse.unquote(m.group(2))
            found[ip] = info
    finally:
        s.close()
    return sorted(found.values(), key=lambda d: tuple(int(x) for x in d["ip"].split(".")))
