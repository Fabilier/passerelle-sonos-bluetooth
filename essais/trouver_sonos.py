#!/usr/bin/env python3
"""Cherche les enceintes Sonos du reseau local (lecture seule) et affiche adresse, modele et piece."""
import re, socket, time, urllib.request
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
s.settimeout(1)
for _ in range(3):
    s.sendto(b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 2\r\n'
             b'ST: urn:schemas-upnp-org:device:ZonePlayer:1\r\n\r\n', ("239.255.255.250", 1900))
vues, debut = set(), time.time()
while time.time() - debut < 5:
    try:
        donnees, (ip, _) = s.recvfrom(4096)
    except socket.timeout:
        continue
    if ip in vues or b"Sonos" not in donnees:
        continue
    vues.add(ip)
    x = urllib.request.urlopen(f"http://{ip}:1400/xml/device_description.xml", timeout=5).read().decode()
    print(ip, *(re.search(f"<{b}>([^<]*)", x)[1] for b in ("modelName", "roomName")), sep="  ")
print(f"{len(vues)} enceinte(s) trouvee(s)")
