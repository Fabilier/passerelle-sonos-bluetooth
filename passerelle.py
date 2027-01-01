#!/usr/bin/env python3
"""Passerelle Bluetooth (A2DP) -> HTTP/MP3 -> Sonos.

Fil principal (GLib) : suit BlueZ et decide si le telephone joue.
Fil Sonos : lance, surveille et arrete la lecture sur l'enceinte.
Serveur HTTP : diffuse le son capture, uniquement a l'enceinte.
"""
import errno, html, json, logging, os, queue, re, signal, socket, struct, subprocess, sys, threading, time
import urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import dbus
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

SONOS = os.environ["SONOS_IP"]
PI = os.environ["PI_IP"]
PORT = int(os.environ.get("PORT", "8090"))
PAUSE = int(os.environ.get("PAUSE_S", "2"))  # delai avant arret : Deezer annonce ~1,5 s de pause entre deux titres
VOLUME_MAX = min(100, int(os.environ.get("VOLUME_MAX", "25")))   # volume Sonos quand le telephone est au maximum
FORMAT = os.environ.get("FORMAT", "mp3")                    # mp3 (sur, ~4 s de delai) ou wav (~0,5 s)
TYPE, SCHEMA = {"mp3": ("audio/mpeg", "x-rincon-mp3radio"), "wav": ("audio/wav", "http")}[FORMAT]
TAILLE_WAV = 0x7FFFFFFF // 4 * 4 - 44   # environ 3 h 20 ; au-dela, le service relance la lecture
DEBIT = 44100 * 4                     # octets par seconde, 16 bits stereo
A2DP_SOURCE = "0000110a-0000-1000-8000-00805f9b34fb"
PROPS = "org.freedesktop.DBus.Properties"
log = logging.getLogger("passerelle")


# --- Capture du son Bluetooth -------------------------------------------------
class Capture:
    """Lit le flux Bluetooth de PipeWire et le distribue aux connexions HTTP."""

    def __init__(self):
        self.clients, self.verrou = set(), threading.Lock()
        self.actif, self.proc, self.fil = False, None, None
        self.source = None                 # adresse du telephone a ecouter
        self.perdu = self.comble = 0       # octets jetes, octets de silence ajoutes

    @staticmethod
    def noeud(source):
        for o in json.loads(subprocess.check_output(["pw-dump"], timeout=5)):
            props = (o.get("info") or {}).get("props") or {}
            nom = str(props.get("node.name", ""))
            if nom.startswith("bluez_input.") and source in (None, props.get("api.bluez5.address")):
                return nom
        return None

    def suit(self, source):
        """Change de telephone : la capture en cours s'arrete, la boucle reprend sur le nouveau."""
        if source != self.source:
            self.source = source
            if self.proc:
                self.proc.terminate()

    def demarre(self):
        if not self.actif:
            self.actif = True
            self.fil = threading.Thread(target=self._boucle, daemon=True)
            self.fil.start()

    def arrete(self):
        self.actif = False
        if self.proc:
            self.proc.terminate()
        if self.fil:
            self.fil.join(6)          # jamais deux captures a la fois

    def _boucle(self):
        while self.actif:
            try:
                source = self.source
                nom = self.noeud(source)
                if nom:
                    self._lit(nom, source)
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                log.warning("capture : %s", e)
            if self.actif:
                time.sleep(0.5)

    def _lit(self, nom, source):
        log.info("capture de %s", nom)
        self.proc = p = subprocess.Popen(
            ["pw-record", "--target", nom, "-P", "{ node.dont-reconnect = true node.name = passerelle-sonos }",
             "--latency", "40ms", "--rate", "44100", "--channels", "2", "--format", "s16", "-"],
            stdout=subprocess.PIPE)
        reste = b""
        try:
            while self.actif and source == self.source and (bloc := p.stdout.read1(16384)):
                bloc = reste + bloc
                n = len(bloc) // 4 * 4         # jamais d'echantillon coupe en deux
                bloc, reste = bloc[:n], bloc[n:]
                with self.verrou:
                    for q in self.clients:
                        try:
                            q.put_nowait(bloc)
                        except queue.Full:
                            self.perdu += len(bloc)    # enceinte en retard : on perd du son, pas le direct
        finally:
            p.terminate()
            p.wait()


capture = Capture()


# --- Serveur HTTP ---------------------------------------------------------------
class Flux(BaseHTTPRequestHandler):
    timeout = 20

    def log_message(self, *a):
        pass

    def _entete(self):
        if self.client_address[0] != SONOS:
            self.send_error(403)
        elif not self.path.startswith("/flux-") or not capture.actif:
            self.send_error(404)
        else:
            self.send_response(200)
            self.send_header("Content-Type", TYPE)
            if FORMAT == "wav":                # Sonos attend une taille exacte pour un fichier
                self.send_header("Content-Length", str(TAILLE_WAV + 44))
            self.send_header("Connection", "close")
            self.end_headers()
            return True

    do_HEAD = _entete

    @staticmethod
    def _alimente(q, sortie):
        """Envoie le son a l'encodeur a cadence constante : du silence comble les trous Bluetooth."""
        debut, envoye, bilan, vus = time.monotonic(), 0, time.monotonic(), (capture.perdu, capture.comble)
        try:
            while capture.actif:
                if time.monotonic() - bilan > 10:
                    bilan, avant, vus = time.monotonic(), vus, (capture.perdu, capture.comble)
                    if vus != avant:
                        log.warning("qualite : %.2f s de son perdu, %.2f s de silence ajoute",
                                    (vus[0] - avant[0]) / DEBIT, (vus[1] - avant[1]) / DEBIT)
                try:
                    bloc = q.get(timeout=0.1)
                except queue.Empty:
                    retard = int((time.monotonic() - debut) * DEBIT) - envoye
                    if retard < DEBIT // 10:
                        continue
                    bloc = bytes(min(retard, DEBIT) // 4 * 4)
                    capture.comble += len(bloc)
                sortie.write(bloc)
                sortie.flush()
                envoye += len(bloc)
            sortie.close()
        except OSError:
            pass

    def _encode(self, q):
        mp3 = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-fflags", "nobuffer", "-probesize", "32", "-f", "s16le", "-ar", "44100", "-ac", "2",
             "-i", "pipe:0", "-c:a", "libmp3lame", "-b:a", "320k", "-write_xing", "0", "-id3v2_version", "0",
             "-flush_packets", "1", "-f", "mp3", "pipe:1"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        threading.Thread(target=self._alimente, args=(q, mp3.stdin), daemon=True).start()
        try:
            while bloc := mp3.stdout.read1(16384):
                self.wfile.write(bloc)
        finally:
            mp3.kill()
            mp3.wait()

    def do_GET(self):
        if not self._entete():
            return
        log.info("l'enceinte ouvre le flux%s", " " + self.headers["Range"] if self.headers["Range"] else "")
        q = queue.Queue(maxsize=50)            # environ 1 a 2 s
        with capture.verrou:
            capture.clients.add(q)
        try:
            if FORMAT == "wav":
                self.wfile.write(b"RIFF" + struct.pack("<I", TAILLE_WAV + 36) + b"WAVEfmt "
                                 + struct.pack("<IHHIIHH", 16, 1, 2, 44100, DEBIT, 4, 16)
                                 + b"data" + struct.pack("<I", TAILLE_WAV))
                self._alimente(q, self.wfile)
            else:
                self._encode(q)
        except OSError:
            pass                               # cas normal : l'enceinte a referme le flux
        finally:
            with capture.verrou:
                capture.clients.discard(q)
            # Fermeture nette : ne jamais laisser un flux a demi ferme dans la pile reseau de l'enceinte.
            self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))


# --- Commandes Sonos --------------------------------------------------------------
def soap(action, service="AVTransport", **args):
    urn = f"urn:schemas-upnp-org:service:{service}:1"
    corps = "".join(f"<{k}>{html.escape(str(v))}</{k}>" for k, v in {"InstanceID": 0, **args}.items())
    xml = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
           's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
           f'<u:{action} xmlns:u="{urn}">{corps}</u:{action}></s:Body></s:Envelope>')
    req = urllib.request.Request(f"http://{SONOS}:1400/MediaRenderer/{service}/Control", xml.encode(),
                                 {"Content-Type": 'text/xml; charset="utf-8"', "SOAPACTION": f'"{urn}#{action}"'})
    rep = urllib.request.urlopen(req, timeout=10 if action == "SetAVTransportURI" else 5).read().decode()
    return {k: html.unescape(v) for k, v in re.findall(r"<(\w+)>([^<]*)</\1>", rep)}


META = ('<DIDL-Lite xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" '
        'xmlns:r="urn:schemas-rinconnetworks-com:metadata-1-0/" xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/">'
        '<item id="R:0/0/0" parentID="R:0/0" restricted="true"><dc:title>Bluetooth</dc:title>'
        '<upnp:class>object.item.audioItem.audioBroadcast</upnp:class>'
        '<desc id="cdudn" nameSpace="urn:schemas-rinconnetworks-com:metadata-1-0/">SA_RINCON65031_</desc></item></DIDL-Lite>')


class Volume:
    """Traduit le volume du telephone (AVRCP, 0 a 127) en volume Sonos, seulement sur un vrai reglage."""

    def __init__(self):
        self.connus = {}                       # un repere par liaison : deux telephones ne se melangent pas

    def oublie(self, presentes):
        self.connus = {k: v for k, v in self.connus.items() if k in presentes}

    def recoit(self, liaison, brut):
        connu = self.connus.get(liaison)
        if connu is None:                      # 127 est annonce par defaut avant la vraie valeur, qui sert de repere
            if brut != 127:
                self.connus[liaison] = brut
            return None
        if brut == connu or (brut == 127 and connu < 100):   # saut direct au maximum : suspect, ignore
            return None
        self.connus[liaison] = brut
        return round(brut * VOLUME_MAX / 127)


class Enceinte(threading.Thread):
    """Applique `veut` (le telephone joue) a l'enceinte, sans voler ni couper une autre source."""

    def __init__(self):
        super().__init__(daemon=True)
        self.veut, self.reveil, self.fin = False, threading.Event(), False
        self.actif = False        # nous avons lance la lecture
        self.cede = False         # une autre app a pris l'enceinte : attendre la prochaine lecture du telephone
        self.echecs, self.attente_depuis = 0, None
        self.volume = None        # volume demande par le telephone, pas encore transmis

    def regle_volume(self, volume):
        self.volume = volume
        self.reveil.set()

    def demande(self, veut):
        if veut != self.veut:
            log.info("telephone : %s", "lecture" if veut else "pause ou arret")
            self.veut = veut
            self.reveil.set()

    def nouvelle_source(self):
        """Un autre telephone lance la lecture : reprendre l'enceinte meme si on l'avait cedee."""
        self.cede = False
        self.reveil.set()

    @staticmethod
    def a_nous():
        return f"//{PI}:{PORT}/flux-" in soap("GetMediaInfo").get("CurrentURI", "")

    def lance(self):
        capture.demarre()
        self.actif = True
        soap("SetAVTransportURI", CurrentURI=f"{SCHEMA}://{PI}:{PORT}/flux-{int(time.time())}.{FORMAT}", CurrentURIMetaData=META)
        soap("Play", Speed=1)
        self.attente_depuis = time.monotonic()
        log.info("lecture lancee sur l'enceinte")

    def stoppe(self):
        try:
            if self.a_nous() and soap("GetTransportInfo")["CurrentTransportState"] != "STOPPED":
                soap("Stop")
                log.info("enceinte arretee")
                # Continuer a servir jusqu'a ce que l'enceinte referme elle-meme : la couper trop tot a pu la bloquer.
                limite = time.monotonic() + 3
                while capture.clients and time.monotonic() < limite:
                    time.sleep(0.05)
        finally:
            capture.arrete()      # ferme aussi le flux : l'enceinte s'arrete meme sans reponse
        self.actif = False

    def surveille(self):
        if not self.a_nous():
            log.info("une autre source a pris l'enceinte : je la laisse")
            capture.arrete()
            self.actif, self.cede = False, True
            return
        etat = soap("GetTransportInfo")["CurrentTransportState"]
        if etat == "PLAYING":
            self.echecs, self.attente_depuis = 0, None
        elif etat == "STOPPED" or time.monotonic() - (self.attente_depuis or time.monotonic()) > 15:
            self.echecs += 1
            log.warning("lecture interrompue (%s) : relance", etat)
            self.lance()
        elif self.attente_depuis is None:
            self.attente_depuis = time.monotonic()

    def etape(self):
        if self.actif and self.veut and self.volume is not None and self.a_nous():
            volume, self.volume = self.volume, None
            soap("SetVolume", "RenderingControl", Channel="Master", DesiredVolume=volume)
            log.info("volume de l'enceinte : %d", volume)
        if not self.veut:
            self.cede = False
            if self.actif:
                self.stoppe()
        elif self.actif:
            self.surveille()
        elif not self.cede:
            self.lance()

    def run(self):
        while not self.fin:
            try:
                self.etape()
                pause = min(30, 2 * 2 ** min(self.echecs, 4)) if self.actif else None
            except (OSError, KeyError) as e:    # URLError et HTTPError sont des OSError
                pause = (2, 5, 15, 30, 60)[min(self.echecs, 4)]
                self.echecs += 1
                log.warning("enceinte injoignable ou refus (%s) : nouvel essai dans %d s", e, pause)
            self.reveil.wait(pause)
            self.reveil.clear()


# --- Suivi Bluetooth ----------------------------------------------------------------
class Bluetooth:
    def __init__(self, enceinte):
        self.enceinte = enceinte
        self.bus = dbus.SystemBus()
        self.volume = Volume()
        self.connectes, self.plan, self.decision = set(), [], None
        self.flux, self.fin_flux = set(), {}          # telephones qui envoient du son, et instant de leur arret
        self.joueurs, self.source = set(), None       # telephones en lecture, et celui qui a l'enceinte
        self.tour = 0
        self.bus.add_signal_receiver(self.change, "PropertiesChanged", PROPS, "org.bluez")
        for s in ("InterfacesAdded", "InterfacesRemoved"):
            self.bus.add_signal_receiver(lambda *a: self.evalue(), s, "org.freedesktop.DBus.ObjectManager", "org.bluez")
        self.bus.watch_name_owner("org.bluez", self.bluez)
        GLib.timeout_add_seconds(5, self.evalue)           # filet de securite si un signal manque

    def bluez(self, proprio):
        """BlueZ (re)demarre : fermer l'appairage, puis tenter de retrouver le telephone."""
        if proprio:
            GLib.timeout_add_seconds(3, self.prepare)

    def prepare(self):
        for chemin, i in self.objets().items():
            if "org.bluez.Adapter1" in i:
                p = dbus.Interface(self.bus.get_object("org.bluez", chemin), PROPS)
                for nom in ("Discoverable", "Pairable"):
                    if i["org.bluez.Adapter1"].get(nom):
                        p.Set("org.bluez.Adapter1", nom, False)
        self.reconnecte((1, 15, 30, 60, 120))
        self.evalue()
        return False

    def objets(self):
        try:
            return dbus.Interface(self.bus.get_object("org.bluez", "/"),
                                  "org.freedesktop.DBus.ObjectManager").GetManagedObjects()
        except dbus.DBusException as e:
            log.warning("BlueZ : %s", e.get_dbus_name())
            return {}

    def change(self, iface, modif, _):
        if {"State", "Status", "Connected", "Volume"} & set(modif):
            self.evalue()

    def evalue(self):
        objets = self.objets()
        liaisons = {str(c): i["org.bluez.MediaTransport1"] for c, i in objets.items() if "org.bluez.MediaTransport1" in i}
        lecteurs = {str(c): i["org.bluez.MediaPlayer1"] for c, i in objets.items() if "org.bluez.MediaPlayer1" in i}
        flux = {str(t["Device"]) for t in liaisons.values() if t.get("State") in ("active", "pending")}
        joueurs = set()
        for d in flux:
            statuts = [s for s in (m.get("Status") for m in lecteurs.values() if m.get("Device") == d) if s]
            if not statuts or any(s in ("playing", "forward-seek", "reverse-seek") for s in statuts):
                joueurs.add(d)
        nouveaux = joueurs - self.joueurs
        self.joueurs = joueurs
        if nouveaux - {self.source}:           # le dernier qui lance la lecture gagne
            self.donne(min(nouveaux - {self.source}), lecteurs)
            self.enceinte.nouvelle_source()
        self.volume.oublie(liaisons)
        for chemin, t in liaisons.items():
            if t.get("Volume") is not None:
                cible = self.volume.recoit(chemin, int(t["Volume"]))
                if cible is not None and self.source in (None, t["Device"]):
                    self.enceinte.regle_volume(cible)
        for d in self.flux - flux:
            self.fin_flux[d] = time.monotonic()
        self.flux = flux
        connectes = {str(c) for c, i in objets.items() if i.get("org.bluez.Device1", {}).get("Connected")}
        for c in connectes - self.connectes:
            log.info("telephone connecte")
            self.annule()
        for c in self.connectes - connectes:
            log.info("telephone deconnecte")
            # Depart volontaire : le telephone ferme le son, puis la liaison 0,2 s plus tard au moins.
            # Perte de signal : tout tombe en meme temps. On ne rappelle le telephone que dans ce cas.
            ecart = time.monotonic() - self.fin_flux.get(c, -99)
            if not connectes and ecart < 0.1:
                log.info("signal perdu en pleine lecture (%.2f s) : je chercherai le telephone", ecart)
                self.reconnecte((5, 15, 30, 60, 120, 300), c)
            else:
                log.info("depart normal (%.2f s) : pas de reconnexion", ecart)
            if c == self.source:
                self.source = None
        self.connectes = connectes
        if self.source in joueurs:
            if self.decision:
                GLib.source_remove(self.decision)
                self.decision = None
            self.enceinte.demande(True)
        elif self.enceinte.veut and not self.decision:     # pause courte ou changement de titre : on garde le flux
            self.decision = GLib.timeout_add_seconds(PAUSE, self.confirme_arret)
        return True

    def donne(self, source, lecteurs):
        """Donne l'enceinte a ce telephone et met les autres en pause."""
        autres = self.joueurs - {source}
        if autres:
            log.info("un autre telephone prend l'enceinte")
        self.source = source
        capture.suit(source.rsplit("dev_", 1)[1].replace("_", ":"))
        for chemin, m in lecteurs.items():
            if m.get("Device") in autres and m.get("Status") == "playing":
                dbus.Interface(self.bus.get_object("org.bluez", chemin), "org.bluez.MediaPlayer1").Pause(
                    reply_handler=lambda: None,
                    error_handler=lambda e: log.info("pause refusee par l'autre telephone (%s)", e.get_dbus_name()))

    def confirme_arret(self):
        self.decision = None
        if self.joueurs - {self.source}:       # l'autre joue encore (pause refusee) : il reprend l'enceinte
            self.donne(min(self.joueurs - {self.source}), {})
        else:
            self.enceinte.demande(False)
        return False

    def annule(self):
        for s in self.plan:
            GLib.source_remove(s)
        self.plan = []

    def reconnecte(self, delais, cible=None):
        self.annule()
        self.plan = [GLib.timeout_add_seconds(d, self.tente, cible) for d in delais]

    def tente(self, cible=None):
        """Rappelle le telephone perdu ou, au demarrage, chaque telephone connu a tour de role."""
        self.plan = self.plan[1:]
        appareils = {str(c): i["org.bluez.Device1"] for c, i in self.objets().items() if "org.bluez.Device1" in i}
        connus = sorted(c for c, d in appareils.items() if d.get("Paired") and d.get("Trusted")
                        and A2DP_SOURCE in d.get("UUIDs", ()) and cible in (None, c))
        if connus and not any(d.get("Connected") for d in appareils.values()):
            log.info("tentative de reconnexion du telephone")
            dbus.Interface(self.bus.get_object("org.bluez", connus[self.tour % len(connus)]),
                           "org.bluez.Device1").ConnectProfile(
                A2DP_SOURCE, reply_handler=lambda: None, timeout=30,
                error_handler=lambda e: log.info("telephone absent (%s)", e.get_dbus_name()))
            self.tour += 1
        return False


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    DBusGMainLoop(set_as_default=True)
    while True:
        try:
            srv = ThreadingHTTPServer((PI, PORT), Flux)    # IPv4 locale seulement
            break
        except OSError as e:
            if e.errno != errno.EADDRNOTAVAIL:
                raise
            log.info("reseau pas encore pret (%s absente) : j'attends", PI)
            time.sleep(2)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    enceinte = Enceinte()
    enceinte.start()
    boucle = GLib.MainLoop()
    for s in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, s, boucle.quit)
    Bluetooth(enceinte)
    log.info("pret : %s:%d -> %s", PI, PORT, SONOS)
    boucle.run()
    enceinte.fin = True
    enceinte.demande(False)
    enceinte.reveil.set()
    enceinte.join(8)


if __name__ == "__main__":
    main()
