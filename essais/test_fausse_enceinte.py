#!/usr/bin/env python3
"""Teste le fil Sonos et le serveur HTTP contre une fausse enceinte locale. Ni son, ni Bluetooth, ni vraie Sonos."""
import http.client, os, re, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
IP, PORT = "127.0.0.1", 8092 if os.environ.get("FORMAT") == "wav" else 8091
os.environ.update(SONOS_IP=IP, PI_IP=IP, PORT=str(PORT))
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import passerelle as p
OCTETS = p.DEBIT if p.FORMAT == "wav" else 40000

class F:
    volume = None
    uri, etat, conn, octets, fin, actions, panne, referme, refus = "", "STOPPED", None, 0, None, [], False, True, 0

def lit(uri):
    c = http.client.HTTPConnection(IP, PORT); F.octets = 0; F.fin = None
    c.request("GET", "/" + uri.split("/", 3)[3]); F.conn = c.sock; r = c.getresponse()
    try:
        while b := r.read1(8192): F.octets += len(b)
        F.fin = "fin"
    except (OSError, ValueError, AttributeError) as e: F.fin = type(e).__name__

class S(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        x = self.rfile.read(int(self.headers["Content-Length"])).decode()
        a = re.search(r"<u:(\w+)", x)[1]
        if F.panne: time.sleep(12); return
        if a[:3] != "Get": F.actions.append(a)
        if a == "SetAVTransportURI" and F.refus: F.refus -= 1; return self.send_error(500)
        if a == "SetAVTransportURI": F.uri = re.search("<CurrentURI>(.*?)<", x)[1]
        if a == "SetVolume": F.volume = int(re.search("<DesiredVolume>(.*?)<", x)[1])
        if a == "Play": F.etat = "PLAYING"; threading.Thread(target=lit, args=(F.uri,), daemon=True).start()
        if a == "Stop":
            F.etat = "STOPPED"; c = F.conn; F.referme and threading.Timer(.3, lambda: c.shutdown(2)).start()
        b = f"<CurrentURI>{F.uri}</CurrentURI><CurrentTransportState>{F.etat}</CurrentTransportState>".encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

def ok(nom, c):
    print("OK " if c else "ECHEC", nom); global bilan; bilan &= bool(c)
bilan = True
p.Capture.noeud = staticmethod(lambda source: None)     # aucun son : le serveur doit envoyer du silence
for port, h in ((1400, S), (PORT, p.Flux)):
    s = ThreadingHTTPServer((IP, port), h); s.daemon_threads = True; threading.Thread(target=s.serve_forever, daemon=True).start()
e = p.Enceinte(); e.start()
F.uri, F.refus = "x-rincon-queue:autre", 1; e.demande(True); time.sleep(3.5)
ok("depart refuse une fois : nouvel essai, sans croire a une autre app", F.etat == "PLAYING" and "flux-" in F.uri and not e.cede)
e.demande(False); time.sleep(1.5)
F.refus = 9; e.demande(True); time.sleep(.5); e.demande(False); time.sleep(1); F.refus = 0
ok("depart refuse puis pause : tout est referme", not e.actif and not p.capture.actif and F.etat == "STOPPED")
e.echecs = 0
e.demande(True); time.sleep(2.5)
ok(f"lecture, silence au debit reel ({F.octets/OCTETS:.1f} s en ~2,5 s)", F.etat == "PLAYING" and 1.8 < F.octets / OCTETS < 3)
p.VOLUME_MAX = 50
for v in (20, 30, 40): e.regle_volume(v)
time.sleep(.5); ok(f"volume : derniere valeur transmise ({F.volume})", F.volume == 40)
V = p.Volume(); suite = [("a", 127), ("a", 25), ("a", 25), ("a", 30), ("a", 127), ("a", 35), ("a", 0), ("b", 127), ("b", 25), ("b", 110), ("b", 127)]
vu = [V.recoit(*x) for x in suite]
ok(f"volume : connexion et sauts ignores {vu}", vu == [None, None, None, 12, None, 14, 0, None, None, 43, 50])
e.demande(False); time.sleep(2)
ok("arret : l'enceinte referme, plus aucun client ni capture", F.etat == "STOPPED" and not p.capture.clients and not p.capture.actif)
e.demande(True); time.sleep(1); F.etat = "STOPPED"; n = F.actions.count("Play"); time.sleep(3)
ok("coupure du flux : relance automatique", F.etat == "PLAYING" and F.actions.count("Play") == n + 1)
F.uri = "x-rincon-queue:autre"; n = F.actions.count("Stop"); time.sleep(5)
ok("autre source : on cede sans couper ni reprendre", not e.actif and e.cede and F.actions.count("Stop") == n and "autre" in F.uri)
e.demande(False); time.sleep(.3); e.demande(True); time.sleep(1)
ok("nouvelle lecture du telephone : on reprend l'enceinte", "flux-" in F.uri and e.actif)
F.panne = True; time.sleep(7); F.panne = False; time.sleep(16)
ok("enceinte muette puis revenue : toujours en lecture", F.etat == "PLAYING" and e.actif and e.echecs == 0)
F.referme = False; e.demande(False); time.sleep(4.5); ok(f"enceinte qui ne referme pas : flux coupe net ({F.fin})", F.etat == "STOPPED" and not p.capture.clients)
F.referme = True; e.demande(True); time.sleep(1.5); n = F.actions.count("Stop"); joue = F.etat == "PLAYING"; e.termine()
ok("arret du service en pleine lecture : l'enceinte recoit Stop", joue and F.etat == "STOPPED" and F.actions.count("Stop") == n + 1 and not p.capture.actif and not e.is_alive())
sys.exit(not bilan)
