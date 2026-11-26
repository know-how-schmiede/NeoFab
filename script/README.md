# NeoFab Setup-Skripte (Debian 13, LXC/VM/Server)

## Wohin kopieren?

- Empfohlener Pfad: `/home/neofab/projects/neofab/script`
- Wenn du das gesamte Repository klonst, liegen die Skripte automatisch dort. Kein separates Kopieren nötig.

## Schnellstart (als root im Debian-Container)

Ausgangs-Situation:
Neu erstellter LXC-Container mit Debain13 auf einem Proxmox-Server (8.4.14) (Stand Ende Dezember 2025)

in der Konsole des Servers (Proxmox-Oberfläche) als root angemeldet:

```bash
# Sudo installieren und weitere Vorbereitungen für Installation
apt install sudo -y
sudo apt update -y
sudo apt upgrade -y
sudo apt install -y python3 python3-venv python3-pip git

# Repo (falls noch nicht vorhanden) nach /home/neofab/projects/neofab holen
adduser neofab               # falls Benutzer noch nicht existiert
sudo -u neofab mkdir -p /home/neofab/projects
sudo -u neofab git clone https://github.com/Know-How-Schmiede/neofab.git /home/neofab/projects/neofab

# Ausführbar machen
chmod +x /home/neofab/projects/neofab/script/setupNeoFab
chmod +x /home/neofab/projects/neofab/script/setupNeoFabService
chmod +x /home/neofab/projects/neofab/script/upDateNeoFabService
chmod +x /home/neofab/projects/neofab/script/resetAdminPassword

# Basis-Setup & Test-Run (interaktiv, startet Server optional im Terminal)
sudo bash /home/neofab/projects/neofab/script/setupNeoFab

# Wenn alles passt: als Service (Gunicorn + systemd) einrichten
sudo bash /home/neofab/projects/neofab/script/setupNeoFabService

# Update NeoFab als Service
sudo bash /home/neofab/projects/neofab/script/upDateNeoFabService

# Admin-Passwort im Notfall zuruecksetzen
sudo bash /home/neofab/projects/neofab/script/resetAdminPassword
```

## Hinweis

- Alle drei Skripte müssen als `root`/`sudo` laufen (legen Benutzer an, installieren Pakete, schreiben systemd-Unit).
- `setupNeoFab` fragt dich nach User/Installationspfad/Admin-Zugang und kann den Dev-Server direkt im Terminal starten.
- Zu Beginn des Script`s werden einige Infos abgefragt, bei einfach Return werden die Standard-Einstellugnen übernommen.
- `setupNeoFabService` setzt auf der Basisinstallation auf und erstellt den systemd-Dienst (`/etc/systemd/system/<name>.service`).
- Ab 0.9.71 richten Dienstinstallation und Update auch `<name>-chat-reminders.timer` fuer ungelesene Chat-Nachrichten ein. Voraussetzung sind SMTP und eine oeffentliche NeoFab-Adresse in der Administration. Einrichtung, Pruefmodus und andere Aufgabenplanungen: [Chat-Erinnerungen](../doku/Chat_Erinnerungen.md).
- `upDateNeoFabService` stopt den systemd-Dienst, holt sich den aktuellen Stand auf Git von NeoFab, installiert neue Abhängigkeiten, migriert bei Bedarf die Datenbank und startet den Dienst neu.

- `resetAdminPassword` liest die vorhandenen Admin-User aus der Datenbank, laesst einen User auswaehlen und setzt dessen Passwort standardmaessig auf `ChangePass`. Wer dieses Notfallscript auf einem Produktivserver nicht vorhalten moechte, kann es nach der Installation dort loeschen.

## Installation auf Proxmox LXC-Container

![Proxmox LXC Container - Allgemein](../images/Proxmox_LXC_01.png)
![Proxmox LXC Container - Template](../images/Proxmox_LXC_02.png)
![Proxmox LXC Container - Disks](../images/Proxmox_LXC_03.png)
![Proxmox LXC Container - CPU](../images/Proxmox_LXC_04.png)
![Proxmox LXC Container - Speicher](../images/Proxmox_LXC_05.png)
![Proxmox LXC Container - Netzwerk](../images/Proxmox_LXC_06.png)
![Proxmox LXC Container - DNS](../images/Proxmox_LXC_07.png)
![Proxmox LXC Container - Bestätigen](../images/Proxmox_LXC_08.png)

![Proxmox LXC Container - Konsole aufrufen](../images/Proxmox_LXC_Konsole.png)
