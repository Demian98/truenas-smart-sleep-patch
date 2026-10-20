# TrueNAS SMART Sleep Patch

![Codebasis: TrueNAS 25.10.7](https://img.shields.io/badge/Codebasis-TrueNAS_25.10.7-0095D5)
![Python 3](https://img.shields.io/badge/Python-3-3776AB?logo=python&logoColor=white)

**Schlafende HDDs sollen schlafen bleiben.**

TrueNAS kann Festplatten durch regelmäßige SMART-Abfragen aufwecken. Dieser
kleine Patch ergänzt `smartctl` um `-n standby`: Laufende Platten werden abgefragt,
schlafende übersprungen.

- **Gezielt:** Ergänzt nur die Standby-Option im SMART-Aufruf.
- **Temporär:** Verwendet eine RAM-Kopie; die Originaldatei bleibt erhalten.
- **Reversibel:** Mit einem Befehl entfernen, ohne das NAS neu zu starten.

## Auf dem NAS verwenden

### 1. Datei bereitstellen

Lade [truenas-smart-sleep-patch.py](truenas-smart-sleep-patch.py) herunter und lege
sie auf einer **SSD im NAS** ab. Nur diese Datei wird benötigt; Python 3 und die
verwendeten Systemwerkzeuge sind auf TrueNAS vorhanden.

Verbinde dich per **SSH** mit dem fertig gestarteten NAS und wechsle in den
Ablageordner. Beispiel – den Pfad an deinen SSD-Pool anpassen:

```bash
cd /mnt/ssd/scripts
```

### 2. Prüfen und aktivieren

```bash
sudo python3 truenas-smart-sleep-patch.py check
```

Wenn die Prüfung erfolgreich ist, den Patch aktivieren und den Mount prüfen:

```bash
sudo python3 truenas-smart-sleep-patch.py apply
sudo python3 truenas-smart-sleep-patch.py status
```

`check` prüft die erwartete Code-Stelle und Syntax. `status` bestätigt den Mount.
Bei einer Fehlermeldung abbrechen und deren Ursache prüfen.

> [!NOTE]
> `apply` und `remove` starten die TrueNAS-Middleware neu. Die Weboberfläche/API
> ist kurz unterbrochen; Docker-Apps und entsperrte Datasets bleiben normalerweise
> verfügbar. Währenddessen keine App-Updates oder Speicheränderungen durchführen.

### 3. Bei Bedarf entfernen

```bash
sudo python3 truenas-smart-sleep-patch.py remove
```

Die Originaldatei wird wieder eingeblendet und die Middleware neu gestartet.

## Bei jedem NAS-Start anwenden

Unter **System → Advanced Settings → Init/Shutdown Scripts** einen Eintrag anlegen:

| Einstellung | Wert |
|---|---|
| Type | `Command` |
| When | `Post Init` |
| Enabled | Aktiviert |
| Timeout | `10` Sekunden (nur für den kurzen Starter) |

**Command** – SSD-Pfad anpassen:

```bash
/usr/bin/python3 /mnt/ssd/scripts/truenas-smart-sleep-patch.py boot
```

`boot` kehrt nach dem Einplanen sofort zurück. Ein separater systemd-Einmaljob
führt `apply` nach Abschluss der Post-Init-Phase aus, ohne feste Wartezeit.
Bereits eingeplante Docker-Startjobs werden ebenfalls berücksichtigt; Docker
wird dafür nicht gestartet. Das Ergebnis steht im Journal:

```bash
journalctl -b -u truenas-smart-sleep-patch.service --no-pager
```

Zum Abschalten den Eintrag deaktivieren und `remove` ausführen. `remove` bricht
auch einen noch wartenden oder laufenden Boot-Job ab.

## Neustarts und Updates

- **NAS-Neustart:** Mit aktiviertem Post-Init-Eintrag wird der Patch frisch
  angewendet. Ohne diesen Eintrag verschwindet er beim Neustart.
- **TrueNAS-Update:** Kompatibilität erneut prüfen. Code-Grundlage ist **25.10.7**;
  bei abweichendem SMART-Aufruf bricht der Helfer ab. Ein erfolgreiches `check`
  ersetzt keinen Funktionstest mit der neuen Version.

## Hintergrund

Das Skript kopiert die aktuelle TrueNAS-Datei in den RAM, ergänzt den Parameter
und blendet die Kopie per Bind-Mount ein. SMART-Selbsttests, Prüfintervall,
Temperaturabfragen und Verschlüsselungsaufgaben bleiben unverändert. Andere
Aufweckursachen sind weiterhin möglich.

Inspiriert von [TrueNAS-Tricks](https://github.com/itiligent/TrueNAS-Tricks), dessen
[Standby-Patch](https://github.com/itiligent/TrueNAS-Tricks/blob/main/spindown-v25.patch)
als Kompatibilitätsreferenz dient. Dieser Helfer ist ein **inoffizieller Patch**.
