"""Telecamere FINTE per le schermate del manuale: un piccolo server RTSP (solo libreria standard) che manda in ciclo
un filmato H.264 come se fosse una telecamera di rete.

    python rtsp_finto.py PORTA nome=filmato.h264 [nome=filmato.h264 ...]     ->  rtsp://127.0.0.1:PORTA/nome

Il filmato deve essere H.264 «Annex B» senza fotogrammi B, una fetta per fotogramma, 15 fotogrammi al secondo:
    ffmpeg -i x.mp4 -an -c:v libx264 -bf 0 -g 30 -r 15 -x264-params slices=1 -bsf:v h264_mp4toannexb x.h264
Basta per ffmpeg con -rtsp_transport tcp (quello che usa l'app): niente UDP, niente autenticazione.
"""
import base64
import socket
import struct
import sys
import threading
import time

FPS = 15


def nals(data: bytes) -> list[bytes]:
    out, i, n = [], 0, len(data)
    starts = []
    while True:
        j = data.find(b"\x00\x00\x01", i)
        if j < 0:
            break
        starts.append(j + 3)
        i = j + 3
    for k, s in enumerate(starts):
        e = starts[k + 1] - 3 if k + 1 < len(starts) else n
        nal = data[s:e].rstrip(b"\x00")
        if nal:
            out.append(nal)
    return out


class Clip:
    def __init__(self, path: str):
        self.sps = self.pps = b""
        self.frames: list[list[bytes]] = []
        cur: list[bytes] = []
        for nal in nals(open(path, "rb").read()):
            t = nal[0] & 0x1F
            if t == 7:
                self.sps = nal
            elif t == 8:
                self.pps = nal
            elif t in (1, 5):
                cur.append(nal)
                self.frames.append(cur)
                cur = []
        for f in self.frames:            # SPS/PPS davanti a ogni fotogramma chiave: si aggancia in qualsiasi momento
            if f[0][0] & 0x1F == 5:
                f.insert(0, self.pps)
                f.insert(0, self.sps)

    def sdp(self) -> str:
        sp = base64.b64encode(self.sps).decode() + "," + base64.b64encode(self.pps).decode()
        prof = self.sps[1:4].hex()
        return ("v=0\r\no=- 0 0 IN IP4 127.0.0.1\r\ns=Telecamera finta\r\nt=0 0\r\nm=video 0 RTP/AVP 96\r\n"
                f"c=IN IP4 0.0.0.0\r\na=rtpmap:96 H264/90000\r\na=fmtp:96 packetization-mode=1;profile-level-id={prof};"
                f"sprop-parameter-sets={sp}\r\na=control:trackID=0\r\n")


def packets(nal: bytes, mtu=1400) -> list[bytes]:
    if len(nal) <= mtu:
        return [nal]
    hdr, body, out = nal[0], nal[1:], []
    ind = (hdr & 0xE0) | 28
    for i in range(0, len(body), mtu):
        part = body[i:i + mtu]
        fu = hdr & 0x1F
        if i == 0:
            fu |= 0x80
        if i + mtu >= len(body):
            fu |= 0x40
        out.append(bytes([ind, fu]) + part)
    return out


def serve(conn: socket.socket, clips: dict):
    f = conn.makefile("rb")
    clip, playing, seq, session = None, False, 0, "12345678"
    try:
        while True:
            head = b""
            while not head.endswith(b"\r\n\r\n"):
                b = f.read(1)
                if not b:
                    return
                if b == b"$" and not head:          # pacchetti dal client (RTCP): si saltano
                    ln = struct.unpack(">xH", f.read(3))[0]
                    f.read(ln)
                    continue
                head += b
            lines = head.decode(errors="replace").split("\r\n")
            method, url = lines[0].split(" ")[:2]
            h = {l.split(":", 1)[0].lower(): l.split(":", 1)[1].strip() for l in lines[1:] if ":" in l}
            cseq = h.get("cseq", "0")
            name = url.split("://", 1)[-1].split("/", 1)[-1].split("/")[0]
            extra, body = "", ""
            if method == "OPTIONS":
                extra = "Public: OPTIONS, DESCRIBE, SETUP, PLAY, TEARDOWN\r\n"
            elif method == "DESCRIBE":
                clip = clips.get(name)
                if not clip:
                    conn.sendall(f"RTSP/1.0 404 Not Found\r\nCSeq: {cseq}\r\n\r\n".encode())
                    continue
                body = clip.sdp()
                extra = f"Content-Base: {url.rstrip('/')}/\r\nContent-Type: application/sdp\r\n"
            elif method == "SETUP":
                extra = f"Transport: RTP/AVP/TCP;unicast;interleaved=0-1\r\nSession: {session}\r\n"
            elif method == "PLAY":
                extra = f"Session: {session}\r\nRange: npt=0.000-\r\n"
                playing = True
            elif method == "TEARDOWN":
                conn.sendall(f"RTSP/1.0 200 OK\r\nCSeq: {cseq}\r\n\r\n".encode())
                return
            msg = f"RTSP/1.0 200 OK\r\nCSeq: {cseq}\r\n{extra}"
            msg += f"Content-Length: {len(body.encode())}\r\n\r\n{body}" if body else "\r\n"
            conn.sendall(msg.encode())
            if playing:
                break
        t0, k = time.time(), 0
        while True:
            fr = clip.frames[k % len(clip.frames)]
            ts = (k * 90000 // FPS) & 0xFFFFFFFF
            pk = [p for nal in fr for p in packets(nal)]
            for i, p in enumerate(pk):
                rtp = struct.pack(">BBHII", 0x80, (0x80 if i == len(pk) - 1 else 0) | 96, seq & 0xFFFF, ts, 0x5E17A) + p
                conn.sendall(b"$\x00" + struct.pack(">H", len(rtp)) + rtp)
                seq += 1
            k += 1
            delay = t0 + k / FPS - time.time()
            if delay > 0:
                time.sleep(delay)
    except (OSError, ValueError):
        pass
    finally:
        conn.close()


def main():
    port = int(sys.argv[1])
    clips = {a.split("=", 1)[0]: Clip(a.split("=", 1)[1]) for a in sys.argv[2:]}
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", port))
    s.listen(16)
    while True:
        c, _ = s.accept()
        threading.Thread(target=serve, args=(c, clips), daemon=True).start()


if __name__ == "__main__":
    main()
