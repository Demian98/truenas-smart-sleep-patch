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

[truenas-smart-sleep-patch.py](truenas-smart-sleep-patch.py) auf dem NAS ablegen.
Nur diese Datei wird benötigt; Python 3 und die verwendeten Systemwerkzeuge sind
auf TrueNAS vorhanden. Für den Autostart einen **unverschlüsselten, bei Post Init
verfügbaren Ablageort** wählen.

Beispielaufruf:

```bash
sudo python3 /mnt/pool/scripts/truenas-smart-sleep-patch.py check
```

| Befehl | Funktion |
|---|---|
| `check` | Erwartete Code-Stelle und Syntax prüfen, ohne den Patch anzuwenden. Vor `apply` ausführen; bei Fehlern zuerst die Ursache klären. Ersetzt keine Kompatibilitätsprüfung einer neuen TrueNAS-Version. |
| `apply` | RAM-Patch aktivieren und **Middleware neu starten**. Ist die Anpassung bereits aktiv, erfolgt kein weiterer Neustart. |
| `status` | Anzeigen, ob die RAM-Kopie eingebunden ist. Prüft nur den Mount, nicht den geladenen Middleware-Code oder die SMART-Funktion. |
| `remove` | Wartenden oder laufenden Boot-Job abbrechen und den Patch entfernen. Bei aktivem RAM-Mount wird die Originaldatei wieder eingeblendet und die **Middleware neu gestartet**. |
| `boot` | `apply` als separaten Job nach Post Init einplanen und sofort zurückkehren; für den Autostart. |

**Beim Middleware-Neustart** ist die Weboberfläche/API kurz unterbrochen.
Docker-Apps und entsperrte Datasets bleiben normalerweise verfügbar. Währenddessen
keine App-Updates oder Speicheränderungen durchführen.

## Bei jedem NAS-Start anwenden

Unter **System → Advanced Settings → Init/Shutdown Scripts** einen Eintrag anlegen:

| Einstellung | Wert |
|---|---|
| Type | `Command` |
| When | `Post Init` |
| Enabled | Aktiviert |
| Timeout | `10` Sekunden (nur für den kurzen Starter) |

**Command** – Dateipfad anpassen:

```bash
/usr/bin/python3 /mnt/pool/scripts/truenas-smart-sleep-patch.py boot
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

## TrueNAS-Updates

Vor einem TrueNAS-Update die Kompatibilität mit der Zielversion prüfen lassen;
Code-Grundlage ist **25.10.7**. Dabei auch den aktuellen Stand von
[TrueNAS-Tricks](https://github.com/itiligent/TrueNAS-Tricks) abgleichen.
Den Ablauf für diese Prüfung beschreibt die
[AGENTS.md](AGENTS.md#prüfung-einer-neuen-truenas-version).

## Hintergrund

Das Skript kopiert die aktuelle TrueNAS-Datei in den RAM, ergänzt den Parameter
und blendet die Kopie per Bind-Mount ein. SMART-Selbsttests, Prüfintervall,
Temperaturabfragen und Verschlüsselungsaufgaben bleiben unverändert. Andere
Aufweckursachen sind weiterhin möglich.

Inspiriert von [TrueNAS-Tricks](https://github.com/itiligent/TrueNAS-Tricks), dessen
[Standby-Patch](https://github.com/itiligent/TrueNAS-Tricks/blob/main/spindown-v25.patch)
als Kompatibilitätsreferenz dient. Dieser Helfer ist ein **inoffizieller Patch**.
