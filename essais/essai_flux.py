#!/usr/bin/env python3
"""Essai sans Bluetooth : son de test du Pi vers la Play:3, mesure du delai, restauration.

Usage : essai_flux.py IP_SONOS IP_DU_PI [--etat]     (--etat : lecture seule)
Bips par seconde : 1 = MP3, 2 = FLAC, 3 = WAV (option --wav, a eviter : enceinte figee deux fois).
"""
import array, html, json, math, random, re, signal, subprocess, sys, threading, time
import urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SONOS, PI = sys.argv[1], sys.argv[2]
PORT, RATE, DUREE = 8090, 44100, 14
AVT = ("MediaRenderer/AVTransport/Control", "AVTransport")
RC = ("MediaRenderer/RenderingControl/Control", "RenderingControl")
FORMATS = {
    "mp3": ("audio/mpeg", ["-c:a", "libmp3lame", "-b:a", "320k", "-write_xing", "0", "-id3v2_version", "0", "-f", "mp3"], "x-rincon-mp3radio://"),
    "flac": ("audio/flac", ["-c:a", "flac", "-f", "flac"], "http://"),
    "wav": ("audio/wav", ["-c:a", "pcm_s16le", "-f", "wav"], "http://"),
}
conns, fin = [], threading.Event()


def soap(svc, action, **args):
    chemin, nom = svc
    corps = "".join(f"<{k}>{html.escape(str(v))}</{k}>" for k, v in {"InstanceID": 0, **args}.items())
    urn = f"urn:schemas-upnp-org:service:{nom}:1"
    xml = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
           's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
           f'<u:{action} xmlns:u="{urn}">{corps}</u:{action}></s:Body></s:Envelope>')
    req = urllib.request.Request(f"http://{SONOS}:1400/{chemin}", xml.encode(),
                                 {"Content-Type": 'text/xml; charset="utf-8"', "SOAPACTION": f'"{urn}#{action}"'})
    try:
        rep = urllib.request.urlopen(req, timeout=8).read().decode()
    except urllib.error.HTTPError as e:
        code = re.search(r"<errorCode>(\d+)", e.read().decode())
        raise RuntimeError(f"{action} : erreur UPnP {code and code[1]}") from None
    return {k: html.unescape(v) for k, v in re.findall(r"<(\w+)>([^<]*)</\1>", rep)}


def etat():
    m, p = soap(AVT, "GetMediaInfo"), soap(AVT, "GetPositionInfo")
    return {"transport": soap(AVT, "GetTransportInfo")["CurrentTransportState"],
            "uri": m.get("CurrentURI", ""), "meta": m.get("CurrentURIMetaData", ""), "titres": m.get("NrTracks"),
            "piste": p.get("Track"), "position": p.get("RelTime"), "piste_uri": p.get("TrackURI"),
            "mode": soap(AVT, "GetTransportSettings")["PlayMode"],
            "fondu": soap(AVT, "GetCrossfadeMode")["CrossfadeMode"],
            "volume": soap(RC, "GetVolume", Channel="Master")["CurrentVolume"],
            "muet": soap(RC, "GetMute", Channel="Master")["CurrentMute"]}


def resume(e):
    return {k: v for k, v in e.items() if k not in ("meta", "piste_uri", "uri")} | {"uri": e["uri"][:45]}


def pcm(bips):
    """Une seconde de bips + bruit tres faible (debit FLAC realiste)."""
    a = array.array("h")
    for i in range(RATE):
        t = i / RATE
        v = random.gauss(0, 60)
        k = int(t / 0.2)
        d = t - k * 0.2
        if k < bips and d < 0.1:
            v += 16000 * math.sin(2 * math.pi * 660 * t) * math.sin(math.pi * d / 0.1)
        a.extend((int(v), int(v)))
    return a.tobytes()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_HEAD(self): self.entete()

    def entete(self):
        f = self.path.rsplit(".", 1)[-1]
        if self.client_address[0] != SONOS or f not in FORMATS:
            self.send_error(403)
            return None
        self.send_response(200)
        self.send_header("Content-Type", FORMATS[f][0])
        self.send_header("Connection", "close")
        self.end_headers()
        return f

    def do_GET(self):
        f = self.entete()
        if not f:
            return
        c = {"f": f, "t0": time.monotonic(), "octets": 0, "max_attente": 0.0}
        conns.append(c)
        ff = subprocess.Popen(["ffmpeg", "-v", "error", "-fflags", "nobuffer", "-probesize", "32", "-f", "s16le",
                               "-ar", str(RATE), "-ac", "2", "-i", "pipe:0", *FORMATS[f][1], "-flush_packets", "1", "pipe:1"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE)

        def alimente():  # cadence temps reel, comme une capture Bluetooth
            sec, pas, n = SECONDES[f], RATE // 50 * 4, 0
            try:
                while not fin.is_set():
                    ff.stdin.write(sec[n * pas % len(sec):][:pas])
                    ff.stdin.flush()
                    n += 1
                    time.sleep(max(0, c["t0"] + n / 50 - time.monotonic()))
            except (OSError, ValueError):
                pass
        threading.Thread(target=alimente, daemon=True).start()
        try:
            while bloc := ff.stdout.read1(16384):
                t = time.monotonic()
                self.wfile.write(bloc)
                c["max_attente"] = max(c["max_attente"], time.monotonic() - t)
                c["octets"] += len(bloc)
        except OSError:
            pass
        c["fin"] = time.monotonic()
        ff.kill()
        ff.wait()


def essai(f):
    debut = len(conns)
    uri = f"{FORMATS[f][2]}{PI}:{PORT}/essai.{f}"
    meta = ('<DIDL-Lite xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" '
            'xmlns:r="urn:schemas-rinconnetworks-com:metadata-1-0/" xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/">'
            '<item id="R:0/0/0" parentID="R:0/0" restricted="true"><dc:title>Essai Pi</dc:title>'
            '<upnp:class>object.item.audioItem.audioBroadcast</upnp:class>'
            '<desc id="cdudn" nameSpace="urn:schemas-rinconnetworks-com:metadata-1-0/">SA_RINCON65031_</desc></item></DIDL-Lite>')
    print(f"\n== {f.upper()}", flush=True)
    t = time.monotonic()
    try:
        soap(AVT, "SetAVTransportURI", CurrentURI=uri, CurrentURIMetaData=meta)
        soap(AVT, "Play", Speed=1)
    except RuntimeError as e:
        print("  refuse :", e)
        return
    joue, prec, mesures, etats = None, None, [], []
    while time.monotonic() - t < DUREE:
        s = soap(AVT, "GetTransportInfo")["CurrentTransportState"]
        now = time.monotonic()
        if not etats or etats[-1][1] != s:
            etats.append((round(now - t, 2), s))
        if s == "PLAYING" and joue is None:
            joue = now
        pos = soap(AVT, "GetPositionInfo").get("RelTime", "")
        now = time.monotonic()
        if re.fullmatch(r"\d+:\d\d:\d\d", pos):
            h, m, x = map(int, pos.split(":"))
            x += 60 * m + 3600 * h
            if prec is not None and x == prec + 1 and len(conns) > debut:
                mesures.append(now - x)
            prec = x
        time.sleep(0.05)
    mes = conns[debut:]
    # La Play:3 ouvre aussi de breves connexions de sondage : on retient la plus longue.
    flux = max(mes, key=lambda c: c.get("fin", time.monotonic()) - c["t0"], default=None)
    t_stop = time.monotonic()
    try:
        soap(AVT, "Stop")
    except RuntimeError as e:
        print("  Stop :", e)
    while time.monotonic() - t_stop < 5 and soap(AVT, "GetTransportInfo")["CurrentTransportState"] not in ("STOPPED", "PAUSED_PLAYBACK"):
        time.sleep(0.05)
    print("  etats :", etats)
    print("  connexions :", [{"a": round(c["t0"] - t, 2), "duree": round(c.get("fin", time.monotonic()) - c["t0"], 1),
                              "kbit/s": round(c["octets"] * 8 / 1000 / max(.1, c.get("fin", time.monotonic()) - c["t0"])),
                              "attente_max_s": round(c["max_attente"], 2)} for c in mes])
    if joue and mes:
        print(f"  commande -> PLAYING : {joue - t:.2f} s ; flux ouvert -> PLAYING : {joue - flux['t0']:.2f} s")
    print("  delai selon position (s) :", [round(m - flux["t0"], 2) for m in mesures] if flux else [])
    print(f"  arret effectif en {time.monotonic() - t_stop:.2f} s", flush=True)


def restaure(e):
    actuel = soap(AVT, "GetMediaInfo").get("CurrentURI", "")
    if f"{PI}:{PORT}" not in actuel:
        print("\nSource deja changee par quelqu'un d'autre : je n'y touche pas.")
        return
    def tente(*a, **k):
        try:
            soap(*a, **k)
        except (RuntimeError, OSError) as x:
            print("  restauration,", x)
    tente(AVT, "SetAVTransportURI", CurrentURI=e["uri"], CurrentURIMetaData=e["meta"])
    if e["uri"].startswith("x-rincon-queue:"):
        tente(AVT, "SetPlayMode", NewPlayMode=e["mode"])
        tente(AVT, "SetCrossfadeMode", CrossfadeMode=e["fondu"])
        tente(AVT, "Seek", Unit="TRACK_NR", Target=e["piste"])
        if re.fullmatch(r"\d+:\d\d:\d\d", e["position"] or ""):
            tente(AVT, "Seek", Unit="REL_TIME", Target=e["position"])
    tente(RC, "SetVolume", Channel="Master", DesiredVolume=e["volume"])
    tente(RC, "SetMute", Channel="Master", DesiredMute=e["muet"])
    if e["transport"] in ("PLAYING", "TRANSITIONING"):
        tente(AVT, "Play", Speed=1)


def main():
    avant = etat()
    print("AVANT :", resume(avant), flush=True)
    if "--etat" in sys.argv:
        return
    if avant["transport"] in ("PLAYING", "TRANSITIONING"):
        sys.exit("De la musique est en cours : essai annule, rien n'a ete touche.")
    if int(avant["volume"]) > 20:
        sys.exit("Volume superieur a 20 : essai annule.")
    if avant["uri"].startswith("x-rincon:"):
        sys.exit("Enceinte esclave d'un groupe : essai annule.")
    with open("etat_avant.json", "w") as f:
        json.dump(avant, f, indent=1)
    global SECONDES
    SECONDES = {"mp3": pcm(1), "flac": pcm(2), "wav": pcm(3)}
    srv = ThreadingHTTPServer((PI, PORT), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(1))
    try:
        # Le WAV a ete implique dans deux blocages de la Play:3 : seulement sur demande explicite.
        for f in [f for f in FORMATS if f != "wav" or "--wav" in sys.argv]:
            essai(f)
    finally:
        fin.set()
        restaure(avant)
        srv.shutdown()
    time.sleep(4)
    apres = etat()
    print("\nAPRES :", resume(apres))
    print("meme titre :", apres["piste_uri"] == avant["piste_uri"])


main()
