# TrueNAS SMART Sleep Patch

**Schlafende HDDs bei TrueNAS' regelmäßigen SMART-Abfragen überspringen.**

TrueNAS 25.10 fragt SMART-Werte regelmäßig ab und kann dadurch HDDs aus dem
Standby wecken. Dieser kleine Host-Helfer ergänzt den Aufruf um `-n standby`:
Laufende Platten werden weiterhin abgefragt, schlafende übersprungen.

## Funktionsumfang

- Eine gezielte Änderung am SMART-Aufruf; Prüfintervall, geplante SMART-Selbsttests,
  Temperaturabfragen und Verschlüsselungsaufgaben bleiben unverändert.
- Aktuelle Systemdatei in den RAM kopieren, patchen und per Bind-Mount einblenden.
  Die Originaldatei im geschützten System bleibt unverändert.
- Erwartete Code-Stelle und Python-Syntax prüfen; bei Abweichungen abbrechen.
- Wiederholtes Anwenden erkennen, fremde Mounts schützen und die Anpassung mit
  einem Befehl zurücknehmen. Bei einem Fehler nach dem Mount wird die Rücknahme
  automatisch versucht; auch deren Fehler werden gemeldet.

Die Wirkung ist auf diesen SMART-Aufruf begrenzt. Andere Ursachen für HDD-Starts
bleiben möglich. Es handelt sich um einen **inoffiziellen TrueNAS-Patch**.

## Voraussetzungen

TrueNAS SCALE mit vorhandenem Python 3 und den Systemwerkzeugen `findmnt`,
`mount`, `umount` und `systemctl`. Keine zusätzlichen Python-Pakete, kein Docker
und kein Entwicklermodus erforderlich.

Das Projekt auf einer **SSD** ablegen und über **SSH** auf dem fertig gestarteten
TrueNAS-Host aufrufen. Die Befehle benötigen Root-Rechte. Das Arbeitsverzeichnis
`/run/truenas-smart-standby` muss auf `tmpfs` liegen; der Helfer prüft das selbst.

## Nutzung

Alle Befehle im Projektverzeichnis ausführen. Zuerst die vorhandene TrueNAS-Datei
auf die erwartete Aufrufstelle und gültige Python-Syntax prüfen:

```bash
sudo python3 truenas-smart-sleep-patch.py check
```

Wenn diese Prüfung erfolgreich ist, die RAM-Kopie aktivieren:

```bash
sudo python3 truenas-smart-sleep-patch.py apply
```

`apply` kopiert die aktuelle `disk_class.py`, ergänzt den Parameter, setzt den
Bind-Mount und startet `middlewared.service` neu. Die TrueNAS-Weboberfläche/API
ist dabei kurz unterbrochen. Entsperrte Datasets und laufende Docker-Anwendungen
bleiben im normalen Betrieb verfügbar; laufende Verwaltungsaufträge können
unterbrochen werden. Daher währenddessen keine App-Updates oder Änderungen an
Pools und Datasets durchführen.

Den Mount anschließend prüfen und die Wirkung auf HDD-Starts in der vorhandenen
Überwachung beobachten:

```bash
sudo python3 truenas-smart-sleep-patch.py status
```

`status` bestätigt den Mount, nicht den bereits geladenen Code der Middleware.
Ein erneutes `apply` bei vorhandenem eigenen Mount löst keinen weiteren Neustart
aus. Bei Fehlern Meldung beachten; der Helfer beendet sich mit Rückgabecode 1.

### Rückgängig machen

```bash
sudo python3 truenas-smart-sleep-patch.py remove
```

Der Mount wird entfernt und die Middleware mit der Originaldatei neu gestartet.
Auch nach einem **NAS-Neustart** ist die Anpassung verschwunden, solange keine
Boot-Einbindung eingerichtet wurde. Eine solche Automatik ist derzeit nicht
enthalten; zunächst ist der manuelle Praxistest vorgesehen.

### Nach TrueNAS-Updates

Die Code-Grundlage ist **TrueNAS 25.10.7**. Nach Updates die betroffene Stelle mit
TrueNAS und TrueNAS-Tricks vergleichen, `check` ausführen und das Verhalten erneut
testen. Eine passende Code-Stelle allein beweist keine vollständige Kompatibilität.
Es werden keine alten Systemkopien über einen Neustart hinweg wiederverwendet.

## Herkunft und Prüfstand

Inspiriert von [TrueNAS-Tricks](https://github.com/itiligent/TrueNAS-Tricks), dessen
[Standby-Patch](https://github.com/itiligent/TrueNAS-Tricks/blob/main/spindown-v25.patch)
auch künftig als Kompatibilitätsreferenz dient. Dieser Helfer beschränkt sich auf
die einzelne SMART-Anpassung. Bei wachsendem Umfang soll erneut geprüft werden,
ob das fertige Projekt die sinnvollere Lösung ist.

Der Patch wurde gegen den offiziellen Quellcode von TrueNAS 25.10.7 geprüft.
Elf Regressionstests bestehen. Echte Bind-Mounts, Wiederholung und Rücknahme
wurden zusätzlich in einem isolierten Linux-Container geprüft; der
Middleware-Neustart war dabei simuliert. **Der Praxistest auf TrueNAS steht noch aus.**

Tests lokal mit Python 3.11 oder neuer ausführen, ohne Root-Rechte:

```bash
python3 -m unittest discover -s tests -v
```
