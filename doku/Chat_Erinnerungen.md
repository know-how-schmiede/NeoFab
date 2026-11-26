# E-Mail-Erinnerungen an ungelesene Chats (ab 0.9.71)

Nachrichten, die seit mindestens 24 Stunden ungelesen sind, werden einmalig per
persoenlicher Sammelmail mit Vorschauen von maximal 200 Zeichen gemeldet. Die Mail
fasst alle faelligen Nachrichten nach Auftrag zusammen und verlinkt den Chat.
Juengere Nachrichten erscheinen erst, wenn auch sie 24 Stunden ungelesen sind.
Es wird keine KI-Zusammenfassung erstellt.

Empfaenger sind aktive, nicht geloeschte Auftraggeber und zustaendige Mitarbeiter
beziehungsweise Admins mit Kategoriezuordnung. Bei ausgewaehlten Bereichen muss
der Auftrag zu einem dieser Bereiche gehoeren; ohne Bereichsauswahl gelten alle.
Eigene Nachrichten und archivierte Auftraege sind ausgeschlossen. Nicht
archivierte abgeschlossene Auftraege bleiben beruecksichtigt. Vor Versand werden
Lesestand, Empfaengerzuordnung und Einstellungen erneut geprueft.

## Einrichtung

1. In der Administration unter E-Mail die vorhandenen SMTP-Daten und die
   **oeffentliche NeoFab-Adresse** eintragen, beispielsweise
   `https://neofab.example.org` oder `https://example.org/neofab`.
   Ohne gueltige HTTP-/HTTPS-Adresse oder vollstaendige SMTP-Konfiguration wird
   nichts versendet; der Grund steht im Serverlog.
2. Die E-Mail-Aktion **Ungelesene Chat-Nachrichten** ist standardmaessig aktiviert.
   Sie kann global abgeschaltet werden. Benutzer koennen unabhaengig von
   Statusmails im eigenen Profil ihre Chat-Erinnerungen abschalten.
3. Bei Installation oder Update ueber `setupNeoFabService` beziehungsweise
   `upDateNeoFabService` wird ein systemd-Timer installiert und aktiviert.
   Er prueft alle 15 Minuten, auch wenn niemand die Anwendung besucht.
   Die erste Erinnerung erfolgt daher normalerweise zwischen 24 Stunden und
   24 Stunden 15 Minuten nach der Nachricht, sofern der Dienst verfuegbar ist.

Fuer vorhandene Dienste kann der Timer gesondert eingerichtet werden:

```bash
sudo bash script/setupChatReminders neofab /home/neofab/projects/neofab neofab production
systemctl status neofab-chat-reminders.timer
journalctl -u neofab-chat-reminders.service
```

Die Argumente sind Benutzer, Installationsverzeichnis, Name des Webdienstes ohne
`.service` und Flask-Umgebung. Benutzer, Arbeitsverzeichnis und die effektiven
Environment-/EnvironmentFile-Einstellungen des Webdienstes werden fuer den
Versanddienst uebernommen, insbesondere ein vorhandener `NEOFAB_CONFIG_KEY` zur
Entschluesselung der SMTP-Zugangsdaten. Nach Aenderungen der systemd-Umgebung den
Webdienst neu laden und das Einrichtungsskript erneut ausfuehren. Zugangsdaten
werden nicht ausgegeben.

Bei Updates werden Timer und Versanddienst vor Code- und Schemaaenderungen
angehalten und anschliessend wieder eingerichtet. Bei manuellen Updates ebenfalls
beide Dienste anhalten. Ein fehlgeschlagenes Update laesst den Timer angehalten,
bis Einrichtung oder Update erfolgreich wiederholt wird.

## Andere Installationen und Pruefmodus

Unter dem Anwendungsbenutzer mit derselben Umgebung wie der Webdienst aus dem
Verzeichnis `neofab` ausfuehren:

```bash
../.venv/bin/python -m flask --app app send-chat-reminders --dry-run
../.venv/bin/python -m flask --app app send-chat-reminders
```

`--dry-run` prueft Voraussetzungen und faellige Nachrichten, ohne E-Mails oder
Zustellnachweise zu erzeugen. Beim erstmaligen Anwendungsstart laufen wie bisher
die Schemaergaenzungen. Der echte Lauf protokolliert Empfaenger-/Nachrichtenzahl,
erfolgreiche Mails und Fehler, jedoch keine Nachrichtentexte oder Zugangsdaten.
Versandfehler ergeben einen Fehler-Exitcode; fehlende Konfiguration wird als
uebersprungener Lauf gemeldet.

Ohne systemd muss die Betriebssystem-Aufgabenplanung diesen Befehl alle
15 Minuten aufrufen, etwa per Cron oder Windows-Aufgabenplanung. Der Webdienst
allein startet keinen Hintergrundversand. Parallel gestartete Laeufe werden
ueber die SQLite-Schreibsperre abgesichert.

## Lesestatus, Update und Zustellung

Erst ein sichtbar geoeffneter Chat im aktiven Browserfenster bestaetigt die
angezeigten Nachrichten als gelesen. Andere Auftragsbereiche, versteckte
Chats und Hintergrundfenster tun dies nicht. Ohne JavaScript kann im Chat
**Als gelesen markieren** verwendet werden. Die Bestaetigung ist an Benutzer,
Auftrag und angezeigte Nachrichten-ID gebunden; nachtraeglich eingetroffene
Nachrichten werden damit nicht mitgelesen.

Beim erstmaligen Schema-Update wird der Einfuehrungszeitpunkt dauerhaft
gespeichert. Aeltere Nachrichten loesen keine nachtraegliche Mailwelle aus.
Bestehende Lesestaende werden uebernommen; erneute Starts setzen weder den
Einfuehrungszeitpunkt noch Zustellnachweise zurueck.

Zustellnachweise werden erst nach erfolgreicher SMTP-Annahme gespeichert.
Fehler werden beim naechsten Lauf erneut versucht; bereits erfolgreich
belieferte Benutzer erhalten dieselben Nachrichten nicht erneut. Bei einem
Prozessabbruch zwischen SMTP-Annahme und Datenbank-Commit oder einer unklaren
SMTP-Antwort kann ein erneuter Zustellversuch erfolgen. E-Mail-Versand markiert
die Nachrichten in der Anwendung nicht als gelesen.
