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
- Für den Post-Init-Autostart muss das Skript auf einem unverschlüsselten, zu
  diesem Zeitpunkt verfügbaren Dateisystem liegen. Eine SSD ist keine
  Voraussetzung; keine Abhängigkeit von einer manuellen Entsperrung schaffen.
- Unerwartete Code-Strukturen und fremde Mounts sichtbar ablehnen. Wiederholte
  Aufrufe müssen sicher bleiben; Fehler und fehlgeschlagene Rücknahmen melden.
- Keine leeren SMART-Erfolgsmeldungen erfinden oder SMART-Fehler pauschal
  unterdrücken. JSON- und Rückgabebehandlung des TrueNAS-Aufrufs berücksichtigen.
- Manuelle Befehle erhalten. `boot` ist der explizite Post-Init-Starter: per
  `systemd-run --no-block --on-active=…` einen einmaligen Timer für `apply`
  einplanen und sofort zurückkehren. `BOOT_DELAY_MINUTES` oben im Skript legt die
  Wartezeit in Minuten fest (Standard: 10); Timer und Ausgabe verwenden diesen Wert. Kein wartender Python-Prozess und kein
  dauerhafter Dienst. Die Service-Unit ordnet sich zusätzlich hinter
  `ix-postinit.service` sowie bereits eingeplante `docker.service`-Startjobs ein;
  Docker nicht selbst starten. Die Wartezeit zählt ab der Timer-Aktivierung,
  nicht ab Einschalten des NAS. Manuelles `apply` bleibt unverzögert.
- Den Middleware-Neustart nicht direkt aus dem Init-Auftrag ausführen. `boot`
  darf keine Dateisperre halten, die der getrennte Job selbst benötigt. `remove`
  stoppt zuerst den Timer und dann einen ausstehenden Boot-Service vor dem
  Übernehmen der RAM-Dateisperre, damit dieser die Rücknahme nicht später aufhebt.

## Prüfung einer neuen TrueNAS-Version

Diese Prüfung erfolgt auf Anfrage in der Entwicklungsumgebung, bevor ein Update
empfohlen wird. `check` prüft die erwartete Code-Stelle und Python-Syntax; es ist
weder eine Versionsfreigabe noch ein Test des SMART- oder Boot-Verhaltens.
Eine unveränderte Aufrufstelle allein beweist keine unveränderte Semantik.

1. **Ziel und Quellen festhalten.** Exakte installierte Version und Zielversion
   ermitteln, einschließlich Patchlevel. Bisherige Quellcode-Grundlage ist
   [TS-25.10.7](https://github.com/truenas/middleware/blob/TS-25.10.7/src/middlewared/middlewared/utils/disks_/disk_class.py).
   Offizielle Release Notes, bekannte Probleme und den Quellcode des passenden
   Release-Tags lesen. Verwendete Tags bzw. Commits und Prüfdatum nennen; nicht
   den Entwicklungszweig mit der ausgelieferten Version gleichsetzen.
2. **TrueNAS-Tricks abgleichen.** Den aktuellen
   [Standby-Patch](https://github.com/itiligent/TrueNAS-Tricks/blob/main/spindown-v25.patch),
   unterstützte Versionen sowie relevante Änderungen, Issues und Pull Requests
   prüfen. Seine Standby-Anpassung ist die bewährte Referenz, aber kein pauschaler
   Nachweis für jede Version und Hardware. Nur Änderungen übernehmen, die unser
   enges Ziel benötigt; weitere Funktionen des Projekts nicht beiläufig übernehmen.
   Wurde noch nichts zur Zielversion veröffentlicht, diese Unsicherheit benennen.
3. **SMART-Aufruf und Verbraucher verfolgen.** In
   `middlewared/utils/disks_/disk_class.py` die Funktion `DiskEntry.smartctl_info`
   samt Hilfsfunktionen vergleichen: Argumente und Reihenfolge, Geräteerkennung,
   `-d`-Optionen, JSON-Ausgabe und Exitcode-Behandlung. Auch prüfen, wie die
   Aufrufer, insbesondere `middlewared/alert/source/smart.py`, übersprungene
   Standby-Platten behandeln. Fehlende SMART-Werte dürfen weder als erfundener
   Erfolg gelten noch echte Fehler oder Alerts pauschal ausblenden. Änderungen
   der mitgelieferten smartmontools-Version berücksichtigen. Selbsttests,
   Temperaturabfragen und sonstige bisher unabhängige Abläufe mit betrachten,
   ohne den Patch auf diese Bereiche auszuweiten.
4. **Host- und Boot-Anbindung prüfen.** Existieren Zielpfad und Importweg noch,
   und lädt ein Middleware-Neustart die überlagerte Datei weiterhin neu?
   RAM-/Bind-Mount-Verfahren, Dateirechte und verwendete Systemwerkzeuge prüfen.
   Die ausgelieferten Units `ix-postinit.service`, `middlewared.service` und
   `docker.service` sowie `init_shutdown_script.py` und die Docker-Startlogik
   vergleichen. Der getrennte Job muss die konfigurierte Verzögerung einhalten
   und nach dem Init-Auftrag laufen, ohne diesen durch seinen Middleware-Neustart
   abzubrechen oder eine Sperre zu blockieren. `After=` wartet nur auf vorhandene
   Startjobs; daraus keine Garantie für alle asynchronen Initialisierungen ableiten.
5. **Kleinste sinnvolle Lösung bewerten.** Prüfen, ob TrueNAS inzwischen eine
   unterstützte Einstellung bietet, die unseren Patch überflüssig macht. Sonst
   nur die nötige Anpassung vornehmen. Wird die Unterstützung deutlich größer
   oder komplexer, einen Wechsel zu TrueNAS-Tricks statt weiterer Eigenlogik
   vorschlagen. Keine Quellcode-Downloads oder automatischen Patch-Anpassungen
   zur Laufzeit ergänzen.
6. **Gezielt verifizieren.** Den unveränderten Zielversions-Quelltext isoliert
   mit unserer Patch-Funktion prüfen: genau die vorgesehene Änderung, gültige
   Syntax, Wiederholung und Ablehnung unerwarteter Strukturen. Bei Änderungen
   relevante Tests ergänzen bzw. aktualisieren und die lokalen Tests ausführen.
   Wenn verfügbar, Mount, Rücknahme und Boot-Job mit passenden Linux-/systemd-
   Tests prüfen. Simulierte Dienstneustarts sind kein echter Middleware-Test.
7. **Ergebnis und verbleibende Prüfung nennen.** Eine begründete Empfehlung
   geben: nach Quellcodeprüfung geeignet, erst nach benannten Anpassungen geeignet
   oder derzeit nicht empfehlen. Quellen und tatsächlich ausgeführte Prüfungen
   verlinken bzw. nennen. Offene Punkte ausdrücklich aufführen: Auf dem NAS sind
   insbesondere Post-Init-Ablauf und Journal, Middleware/API nach dem Neustart,
   Rücknahme sowie SMART-Erfassung bei aktiven und schlafenden HDDs einschließlich
   Alert-Verhalten zu prüfen. Bereits vorhandene Aufwachüberwachung verwenden;
   den Beobachtungstest nicht durch zusätzliche weckende Abfragen verfälschen.
   Nutzerberichte als solche kennzeichnen. Ohne diese Live-Prüfung keine
   vollständige Laufzeit-Kompatibilität behaupten; Updates oder NAS-Eingriffe
   nicht ohne Auftrag ausführen.

## Lokale Prüfungen und Grenzen

```bash
python3 -m unittest discover -s tests -v
```

Die Tests benötigen Python 3.11+ und nur die Standardbibliothek; unter Windows
kann `python` statt `python3` verwendet werden. Lokale Tests mit isolierten
Testdaten können selbstständig laufen. Sie müssen insbesondere unerwarteten Code,
Argumente, Wiederholung, fremde Mounts, Fehler bei der Rücknahme und die
asynchrone Timer-Einplanung mit konfigurierbarer Verzögerung sowie den Abbruch von
Timer und Service durch `remove` abdecken.

Der Patch wurde gegen den offiziellen Quellcode von `TS-25.10.7` geprüft. Ein
isolierter Linux-Container bestätigte echte tmpfs-/Bind-Mounts, unverändertes
Original, Wiederholung, Rücknahme und Rollback bei simuliertem Neustartfehler;
`systemctl` war ein Test-Dummy. Daraus keinen erfolgreichen Middleware-Neustart,
korrekte SMART-Alerts oder vermiedene HDD-Starts auf TrueNAS ableiten.
`status` prüft nur den Mount, nicht den geladenen Middleware-Code.
Die Post-Init-Reihenfolge stammt aus den Service-Units von `TS-25.10.7`;
`After=` ordnet vorhandene Startjobs, zieht aber keine Dienste herein. Dies ist
keine Garantie, dass jeder anwendungsinterne Startauftrag bereits abgeschlossen
ist. Ein unmittelbarer Middleware-Neustart nach Post Init hat laut Nutzer den
Apps-Start verhindert; daher die bewusst feste Reserve von zehn Minuten, ähnlich
dem optionalen verzögerten Neustart von TrueNAS-Tricks. Auch diese Wartezeit ist
keine Garantie bei ungewöhnlich langer Initialisierung. Die Timer-Einbindung muss
mit einem tatsächlichen TrueNAS-Neustart geprüft werden; lokale Tests nicht als
diesen Nachweis ausgeben.

## Zusammenarbeit und Dokumentation

- Anwenderdokumentation knapp und auf die Nutzung ausrichten. Technische
  Begründungen festhalten, wenn sie sich nicht aus dem Code ergeben; keine
  Entwicklungschronik und keine doppelten Codebeschreibungen führen.
- Ungeprüfte Punkte offen benennen. Fremde Änderungen erhalten.
- Commits, Push, Deployments, Änderungen am laufenden NAS und Dienstneustarts nur
  ausführen, wenn der Nutzer sie beauftragt hat.
