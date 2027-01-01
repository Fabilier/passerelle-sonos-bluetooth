#!/usr/bin/env python3
"""Teste la regle « le dernier gagne » avec deux faux telephones. Ni son, ni Bluetooth, ni enceinte."""
import os, sys
os.environ.update(SONOS_IP="127.0.0.1", PI_IP="127.0.0.1", PORT="8093", VOLUME_MAX="50")
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import passerelle as p
H = "/org/bluez/hci0/dev_"
A, B = H + "02_00_00_00_00_0A", H + "02_00_00_00_00_0B"
objets, pauses, rappels, minuteurs = {}, [], [], []
refuse = False

class Objet:
    def __init__(self, chemin=""): self.chemin = chemin
    def get_object(self, _, chemin): return Objet(chemin)
    def add_signal_receiver(self, *a): pass
    def watch_name_owner(self, *a): pass
    def GetManagedObjects(self): return objets
    def ConnectProfile(self, *a, **k): rappels.append(self.chemin)
    def Pause(self, **k):
        pauses.append(self.chemin.rsplit("/", 1)[0])
        if not refuse: objets[self.chemin]["org.bluez.MediaPlayer1"]["Status"] = "paused"

class Sortie:
    veut, volumes, prises = False, [], 0
    def demande(self, v): self.veut = v
    def regle_volume(self, v): self.volumes.append(v)
    def nouvelle_source(self): self.prises += 1

p.dbus.SystemBus = Objet
p.dbus.Interface = lambda o, _: o
p.GLib.timeout_add_seconds = lambda d, f, *a: minuteurs.append((f, a)) or len(minuteurs)
p.GLib.source_remove = lambda n: minuteurs.__setitem__(n - 1, None)

def tel(d, etat="idle", statut="paused", volume=40):
    objets[d] = {"org.bluez.Device1": {"Connected": True, "Paired": True, "Trusted": True, "UUIDs": [p.A2DP_SOURCE]}}
    objets[d + "/fd1"] = {"org.bluez.MediaTransport1": {"Device": d, "State": etat, "Volume": volume}}
    objets[d + "/player0"] = {"org.bluez.MediaPlayer1": {"Device": d, "Status": statut}}
    b.evalue()

def part(d):
    del objets[d + "/fd1"], objets[d + "/player0"]; objets[d]["org.bluez.Device1"]["Connected"] = False; b.evalue()

def delai():
    """Fait passer le delai de pause."""
    if b.decision: f, a = minuteurs[b.decision - 1]; f(*a); b.evalue()

def ok(nom, c):
    print("OK " if c else "ECHEC", nom); global bilan; bilan &= bool(c)

bilan, e = True, Sortie()
b = p.Bluetooth(e)
tel(A); tel(B)
ok("deux telephones connectes sans lecture : rien", not e.veut and b.source is None)
tel(A, "active", "playing")
ok("A joue : il a l'enceinte", e.veut and b.source == A and p.capture.source == "02:00:00:00:00:0A" and not pauses)
tel(B, "active", "paused")
ok("simple notification sur B : A garde l'enceinte", b.source == A and not pauses)
tel(B, "active", "playing"); b.evalue()
ok("B joue : il prend l'enceinte, A mis en pause une fois", b.source == B and pauses == [A] and e.veut and p.capture.source[-1] == "B")
tel(A, "active", "paused", 60); tel(A, "idle", "paused", 80)
ok("volume de A ignore pendant que B joue", e.volumes == [])
tel(B, "active", "playing", 64); tel(A, "idle", "paused", 80); tel(B, "active", "playing", 70)
ok(f"volume de B transmis, sans melange {e.volumes}", e.volumes == [25, 28])
tel(B, "active", "paused"); tel(B, "active", "playing"); delai()
ok("changement de titre sur B : rien ne bouge", b.source == B and e.veut and pauses == [A])
tel(A, "active", "playing")
ok("A relance : il reprend, B mis en pause", b.source == A and pauses == [A, B])
tel(A, "idle", "paused"); delai()
ok("A en pause, B deja en pause : arret, B ne repart pas", not e.veut)
refuse = True
tel(A, "active", "playing"); tel(B, "active", "playing"); n = e.prises
ok("B joue mais A refuse la pause : B a l'enceinte", b.source == B)
tel(B, "idle", "paused"); delai()
ok("B s'arrete : A, qui joue encore, reprend sans voler une autre app", b.source == A and e.veut and e.prises == n)
refuse = False
tel(B, "active", "playing"); part(B); delai()
ok("B part pendant qu'il joue : arret, aucun rappel tant que A est la", not e.veut and b.source is None and not b.plan)
tel(A, "active", "playing"); minuteurs.clear(); b.decision = None; b.plan = []; part(A)
ok("signal de A perdu, plus personne : on cherche A, pas B", len(b.plan) == 6 and [b.tente(*a) for f, a in minuteurs if f == b.tente] and set(rappels) == {A})
rappels.clear(); [b.tente() for _ in range(4)]
ok("demarrage du Pi : les deux telephones sont rappeles a tour de role", sorted(rappels) == [A, A, B, B])
sys.exit(not bilan)
