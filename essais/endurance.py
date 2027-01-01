#!/usr/bin/env python3
"""Observe 30 minutes de lecture, sans rien commander. Usage : endurance.py [minutes]. Lit config/passerelle.env."""
import os, subprocess, sys, time
ICI = os.path.dirname(os.path.abspath(__file__))
os.environ.update(l.strip().split("=", 1) for l in open(os.path.join(ICI, "../config/passerelle.env")) if "=" in l)
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(ICI, ".."))
import dbus
import passerelle as p
BUT = float(sys.argv[1] if len(sys.argv) > 1 else 30) * 60
bus = dbus.SystemBus()

def telephone():
    try:
        o = dbus.Interface(bus.get_object("org.bluez", "/"), "org.freedesktop.DBus.ObjectManager").GetManagedObjects()
        return next((str(i["org.bluez.MediaPlayer1"].get("Status")) for i in o.values() if "org.bluez.MediaPlayer1" in i), "absent")
    except dbus.DBusException: return "erreur"

def enceinte():
    try: return p.soap("GetTransportInfo")["CurrentTransportState"] if p.Enceinte.a_nous() else "AUTRE SOURCE"
    except OSError: return "INJOIGNABLE"

def dit(*a): print(time.strftime("%H:%M:%S"), *a, flush=True)
debut = time.time()
while (telephone(), enceinte()) != ("playing", "PLAYING"):
    if time.time() - debut > 900: sys.exit("Pas de lecture en 15 minutes : essai non fait.")
    time.sleep(1)
debut = prec_t = time.time(); joue = 0; avant = None; alertes = 0; dit("debut")
while joue < BUT and time.time() - debut < BUT + 900:
    e = (telephone(), enceinte()); t = time.time()
    if e != avant:
        dit("telephone", e[0], "| enceinte", e[1])
        if avant and e[0] == "playing" and avant == ("playing", "PLAYING"): alertes += 1
        avant = e
    if e == ("playing", "PLAYING"): joue += t - prec_t
    prec_t = t; time.sleep(1)
dit(f"fin : {joue / 60:.1f} min de lecture, {alertes} interruption(s) de l'enceinte alors que le telephone jouait")
dit("temperature", subprocess.run(["vcgencmd", "measure_temp"], capture_output=True, text=True).stdout.strip(), subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True).stdout.strip())
j = subprocess.run(["journalctl", "--user", "-u", "passerelle-sonos", "--since", f"@{int(debut)}", "-o", "cat", "--no-pager"], capture_output=True, text=True).stdout
print("journal du service :"); print("\n".join(l for l in j.splitlines() if "ouvre le flux" not in l and "capture de" not in l) or "rien a signaler")
