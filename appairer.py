#!/usr/bin/env python3
"""Ouvre l'appairage Bluetooth 3 minutes au plus, pour UN telephone, puis le referme.

Le code s'affiche ici : ne l'accepter sur le telephone que s'il est identique.
Par defaut, confirmation au clavier. Avec --fichier CHEMIN, attend la creation de ce fichier.
"""
import os, signal, sys, time
import dbus, dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

DUREE = min(180, int(sys.argv[sys.argv.index("--duree") + 1])) if "--duree" in sys.argv else 180
CHEMIN = "/passerelle/agent"
AUTORISES = ("0000110d", "0000110a", "0000110b", "0000110c", "0000110e")  # A2DP et AVRCP
FICHIER = sys.argv[sys.argv.index("--fichier") + 1] if "--fichier" in sys.argv else None
DBusGMainLoop(set_as_default=True)
bus, boucle = dbus.SystemBus(), GLib.MainLoop()
PROPS = "org.freedesktop.DBus.Properties"
adapt = dbus.Interface(bus.get_object("org.bluez", "/org/bluez/hci0"), PROPS)
candidat = None


def dit(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class Refus(dbus.DBusException):
    _dbus_error_name = "org.bluez.Error.Rejected"


def infos(dev):
    return dbus.Interface(bus.get_object("org.bluez", dev), PROPS).GetAll("org.bluez.Device1")


class Agent(dbus.service.Object):
    @dbus.service.method("org.bluez.Agent1", in_signature="ou", out_signature="", async_callbacks=("ok", "ko"))
    def RequestConfirmation(self, dev, code, ok, ko):
        global candidat
        p = infos(dev)
        nom = str(p.get("Alias", "?"))
        if (int(p.get("Class", 0)) >> 8) & 0x1F != 2 or candidat not in (None, dev):
            dit("REFUSE (pas un telephone, ou second appareil) :", nom)
            return ko(Refus("refuse"))
        candidat = dev
        dit(f"CODE {int(code):06d} demande par {nom}")
        if not FICHIER:
            if input("Meme code sur le telephone ? [o/N] ").strip().lower() == "o":
                return ok()
            candidat = None
            return ko(Refus("refuse"))
        fin = time.monotonic() + 50

        def attend():
            if os.path.exists(FICHIER):
                os.unlink(FICHIER)
                dit("confirme cote Pi")
                ok()
            elif time.monotonic() > fin:
                dit("pas de confirmation : refuse")
                ko(Refus("delai"))
            else:
                return True
            return False
        GLib.timeout_add(200, attend)

    @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="")
    def RequestAuthorization(self, dev):
        raise Refus("appairage sans code refuse")

    @dbus.service.method("org.bluez.Agent1", in_signature="os", out_signature="")
    def AuthorizeService(self, dev, uuid):
        if dev != candidat or not str(uuid).startswith(AUTORISES):
            raise Refus("service refuse")

    @dbus.service.method("org.bluez.Agent1", in_signature="", out_signature="")
    def Cancel(self): dit("annule par le telephone")

    @dbus.service.method("org.bluez.Agent1", in_signature="", out_signature="")
    def Release(self): pass


def change(iface, modif, _, path=None):
    if iface == "org.bluez.Device1" and modif.get("Paired") and path == candidat:
        dbus.Interface(bus.get_object("org.bluez", path), PROPS).Set("org.bluez.Device1", "Trusted", True)
        dit("APPAIRE :", infos(path)["Alias"])
        GLib.timeout_add(500, boucle.quit)


def regle(nom, val):
    adapt.Set("org.bluez.Adapter1", nom, val)


agent = Agent(bus, CHEMIN)
gest = dbus.Interface(bus.get_object("org.bluez", "/org/bluez"), "org.bluez.AgentManager1")
bus.add_signal_receiver(change, "PropertiesChanged", PROPS, path_keyword="path")
for s in (signal.SIGTERM, signal.SIGINT):
    GLib.unix_signal_add(GLib.PRIORITY_HIGH, s, boucle.quit)
try:
    gest.RegisterAgent(CHEMIN, "DisplayYesNo")
    gest.RequestDefaultAgent(CHEMIN)
    regle("DiscoverableTimeout", dbus.UInt32(DUREE))  # BlueZ referme aussi de lui-meme
    regle("PairableTimeout", dbus.UInt32(DUREE))
    regle("Pairable", True)
    regle("Discoverable", True)
    dit("OUVERT", DUREE, "s, nom :", adapt.Get("org.bluez.Adapter1", "Alias"))
    GLib.timeout_add_seconds(DUREE, boucle.quit)
    boucle.run()
finally:
    # BlueZ repasse Pairable a vrai quand l'agent disparait : le retirer AVANT de refermer.
    try:
        gest.UnregisterAgent(CHEMIN)
    except dbus.DBusException:
        pass
    time.sleep(0.5)
    # Un simple ordre ne suffit pas toujours : on relit l'etat et on recommence.
    bons = 0
    for essai in range(20):
        for nom in ("Discoverable", "Pairable"):
            if adapt.Get("org.bluez.Adapter1", nom):
                bons = 0
                try:
                    regle(nom, False)
                except dbus.DBusException as e:
                    dit("nouvel essai :", e.get_dbus_name())
                time.sleep(0.3)
        bons += 1
        if bons >= 4:
            dit("FERME (verifie)")
            break
        time.sleep(0.5)
    else:
        dit("ERREUR : appairage encore ouvert. Lancer : bluetoothctl pairable off")
        sys.exit(1)
