# Hinweise für Coding-Agenten

## Ziel und Orientierung

Ein kleiner Host-Helfer für genau eine TrueNAS-Anpassung: SMART-Abfragen sollen
schlafende HDDs überspringen. Die [README](README.md) dokumentiert Betrieb und
Nutzung; `truenas-smart-sleep-patch.py` enthält den Helfer, `tests/` die Tests.

Die einfachste sinnvolle Gesamtlösung bevorzugen. Neue Abhängigkeiten, Dienste
oder Abstraktionen brauchen einen konkreten Nutzen. Python beschreibt den
aktuellen Stand und ist keine dauerhafte Sprachvorgabe. Den Helfer nicht zu einer
allgemeinen TrueNAS-Patchverwaltung oder eigenen Spindown-Steuerung ausbauen.
Bei wachsendem Umfang zuerst prüfen, ob
[TrueNAS-Tricks](https://github.com/itiligent/TrueNAS-Tricks) die bessere Wahl ist.

## Wichtige Eigenschaften erhalten

- Ausschließlich den SMART-Aufruf in `DiskEntry.smartctl_info` um `-n standby`
  ergänzen. SMART-Selbsttests, Prüfintervall, Temperaturabfragen und
  Verschlüsselungsaufgaben gehören nicht zum aktuellen Änderungsumfang.
- Keine zusätzlichen HDD-Abfragen, Dateiinhalt-Zugriffe oder Verzeichnis-Scans im
  Datenpool ergänzen. Systemdatei und RAM-Metadaten reichen für diesen Helfer.
- Das geschützte System unverändert lassen. Die aktuelle Datei frisch nach
  `/run/truenas-smart-standby` auf tmpfs kopieren und nur diese Kopie überlagern.
  Keine alten Systemkopien nach einem Neustart weiterverwenden.
- Unerwartete Code-Strukturen und fremde Mounts sichtbar ablehnen. Wiederholte
  Aufrufe müssen sicher bleiben; Fehler und fehlgeschlagene Rücknahmen melden.
- Keine leeren SMART-Erfolgsmeldungen erfinden oder SMART-Fehler pauschal
  unterdrücken. JSON- und Rückgabebehandlung des TrueNAS-Aufrufs berücksichtigen.
- Manuelle Befehle erhalten. `boot` ist der explizite Post-Init-Starter: per
  `systemd-run --no-block` eine separate One-Shot-Unit für `apply` einplanen und
  sofort zurückkehren. Keine feste Verzögerung und keinen dauerhaften Prozess
  ergänzen. Die Unit ordnet sich hinter `ix-postinit.service` sowie bereits
  eingeplante `docker.service`-Startjobs ein; Docker nicht selbst starten.
- Den Middleware-Neustart nicht direkt aus dem Init-Auftrag ausführen. `boot`
  darf keine Dateisperre halten, die der getrennte Job selbst benötigt. `remove`
  beendet einen ausstehenden Boot-Job vor dem Übernehmen der RAM-Dateisperre,
  damit dieser die Rücknahme nicht später wieder aufhebt.

## Kompatibilität und Prüfung

Quellcode-Grundlage ist TrueNAS **25.10.7**. Bei Updates die betroffene
[TrueNAS-Datei](https://github.com/truenas/middleware/blob/TS-25.10.7/src/middlewared/middlewared/utils/disks_/disk_class.py)
und den jeweiligen
[TrueNAS-Tricks-Patch](https://github.com/itiligent/TrueNAS-Tricks/blob/main/spindown-v25.patch)
vergleichen. Dessen Standby-Anpassung dient als bewährte Vorlage, ersetzt aber
keinen Test mit der konkreten TrueNAS-Version und Hardware. Eine passende
Aufrufstelle beweist keine unveränderte Semantik. Keine Downloads zur Laufzeit.

```bash
python3 -m unittest discover -s tests -v
```

Die Tests benötigen Python 3.11+ und nur die Standardbibliothek; unter Windows
kann `python` statt `python3` verwendet werden. Lokale Tests mit isolierten
Testdaten können selbstständig laufen. Sie müssen insbesondere unerwarteten Code,
Argumente, Wiederholung, fremde Mounts, Fehler bei der Rücknahme und die
asynchrone Boot-Einplanung samt Abbruch durch `remove` abdecken.

Der Patch wurde gegen den offiziellen Quellcode von `TS-25.10.7` geprüft. Ein
isolierter Linux-Container bestätigte echte tmpfs-/Bind-Mounts, unverändertes
Original, Wiederholung, Rücknahme und Rollback bei simuliertem Neustartfehler;
`systemctl` war ein Test-Dummy. Daraus keinen erfolgreichen Middleware-Neustart,
korrekte SMART-Alerts oder vermiedene HDD-Starts auf TrueNAS ableiten.
`status` prüft nur den Mount, nicht den geladenen Middleware-Code.
Die Post-Init-Reihenfolge stammt aus den Service-Units von `TS-25.10.7`;
`After=` ordnet vorhandene Startjobs, zieht aber keine Dienste herein. Dies ist
keine Garantie, dass jeder anwendungsinterne Startauftrag bereits abgeschlossen
ist. Die Boot-Einbindung muss mit einem tatsächlichen TrueNAS-Neustart geprüft
werden; lokale Tests nicht als diesen Nachweis ausgeben.

## Zusammenarbeit und Dokumentation

- Anwenderdokumentation knapp und auf die Nutzung ausrichten. Technische
  Begründungen festhalten, wenn sie sich nicht aus dem Code ergeben; keine
  Entwicklungschronik und keine doppelten Codebeschreibungen führen.
- Ungeprüfte Punkte offen benennen. Fremde Änderungen erhalten.
- Commits, Push, Deployments, Änderungen am laufenden NAS und Dienstneustarts nur
  ausführen, wenn der Nutzer sie beauftragt hat.
