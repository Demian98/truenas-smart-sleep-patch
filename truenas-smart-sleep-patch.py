#!/usr/bin/env python3
# Verhindert SMART-bedingte HDD-Starts durch die regelmaessige TrueNAS-Abfrage:
# smartctl erhaelt -n standby und ueberspringt damit schlafende Laufwerke.
# Die aktuelle disk_class.py wird nach /run (RAM) kopiert, gezielt angepasst und
# per Bind-Mount eingeblendet. Anschliessend wird nur middlewared neu gestartet.
# Originaldatei, SMART-Takt, Temperaturabfragen und Verschluesselung bleiben gleich.
#
# Inspiriert von TrueNAS-Tricks und dessen bewaehrter Standby-Anpassung:
# https://github.com/itiligent/TrueNAS-Tricks
# https://github.com/itiligent/TrueNAS-Tricks/blob/main/spindown-v25.patch
# Dieses Projekt auch kuenftig als Referenz zur Code-Kompatibilitaet heranziehen,
# insbesondere nach TrueNAS-Updates. Es ersetzt keinen Test auf dem eigenen NAS.
# Quellcode-Grundlage: TrueNAS 25.10.7; noch kein Nachweis eines Live-Tests.
#
# Bewusst kleiner Helfer fuer genau diese Anpassung. Bei Erweiterungen pruefen,
# ob Aufwand und Komplexitaet noch passen oder TrueNAS-Tricks die bessere Wahl ist.
# Zunaechst manuell auf dem fertig gestarteten TrueNAS-Host verwenden (SSH):
#   sudo python3 truenas-smart-sleep-patch.py check   # Kompatibilitaet/Syntax pruefen
#   sudo python3 truenas-smart-sleep-patch.py apply   # RAM-Kopie aktivieren + Neustart
#   sudo python3 truenas-smart-sleep-patch.py status  # Mount pruefen
#   sudo python3 truenas-smart-sleep-patch.py remove  # Mount entfernen + Neustart
# Ohne Boot-Einbindung ist die Anpassung nach einem NAS-Neustart verschwunden.
# Das Skript auf SSD ablegen. Keine HDD-Abfragen oder Downloads zur Laufzeit.

import argparse
import ast
import os
from pathlib import Path
import stat
import subprocess
import sys


TARGET = Path('/usr/lib/python3/dist-packages/middlewared/utils/disks_/disk_class.py')
RUNTIME = Path('/run/truenas-smart-standby')
COPY = RUNTIME / 'disk_class.py'
ORIGINAL = 'cmd = ["smartctl", "-x", self.devpath]'
PATCHED = 'cmd = ["smartctl", "-n", "standby", "-x", self.devpath]'


def patch_source(source):
    """Change only the expected assignment in DiskEntry.smartctl_info; never execute it."""
    tree = ast.parse(source, filename=str(TARGET))
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'DiskEntry']
    functions = [n for c in classes for n in c.body
                 if isinstance(n, ast.FunctionDef) and n.name == 'smartctl_info']
    assignments = [n for f in functions for n in ast.walk(f) if isinstance(n, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == 'cmd' for t in n.targets)]
    if len(classes) != 1 or len(functions) != 1 or len(assignments) != 1:
        raise RuntimeError('Unerwarteter TrueNAS-Code; DiskEntry.smartctl_info manuell pruefen.')
    assignment = assignments[0]
    current = ast.get_source_segment(source, assignment)
    if current == PATCHED:
        return None
    if current != ORIGINAL or assignment.lineno != assignment.end_lineno:
        raise RuntimeError('SMART-Aufruf entspricht nicht der Vorlage; keine Aenderung vorgenommen.')
    lines = source.splitlines(keepends=True)
    index = assignment.lineno - 1
    lines[index] = lines[index].replace(ORIGINAL, PATCHED, 1)
    result = ''.join(lines)
    compile(result, str(TARGET), 'exec')
    return result


def command(*args):
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f'{" ".join(map(str, args))}: '
                           f'{result.stderr.strip() or result.stdout.strip() or result.returncode}')
    return result.stdout.strip()


def own_mount():
    result = subprocess.run(['findmnt', '-rn', '--mountpoint', str(TARGET)],
                            capture_output=True, text=True)
    if result.returncode == 1:
        return False
    if result.returncode:
        raise RuntimeError(f'Mount-Pruefung fehlgeschlagen: {result.stderr.strip()}')
    if not COPY.is_file() or not os.path.samefile(TARGET, COPY):
        raise RuntimeError(f'Fremder Mount auf {TARGET}; wird nicht veraendert.')
    return True


def restart_middleware():
    print('Starte middlewared neu; TrueNAS-Weboberflaeche/API kurz unterbrochen.', flush=True)
    command('systemctl', 'restart', 'middlewared.service')


def apply():
    if own_mount():
        print('Eigener Mount bereits aktiv; kein weiterer Neustart.')
        return
    source = patch_source(TARGET.read_text(encoding='utf-8'))
    if source is None:
        print('Systemdatei enthaelt die Anpassung bereits; kein Mount/Neustart erforderlich.')
        return
    COPY.write_text(source, encoding='utf-8')
    COPY.chmod(0o644)  # Other system users also import this module through TARGET.
    try:
        command('mount', '--bind', str(COPY), str(TARGET))
        if not own_mount():
            raise RuntimeError('Bind-Mount wurde nicht aktiv.')
        restart_middleware()
    except (OSError, RuntimeError) as error:
        try:
            if own_mount():
                command('umount', str(TARGET))
                restart_middleware()
        except (OSError, RuntimeError) as rollback_error:
            raise RuntimeError(f'Anwenden fehlgeschlagen: {error}; '
                               f'Ruecknahme ebenfalls fehlgeschlagen: {rollback_error}') from error
        raise RuntimeError(f'Anwenden fehlgeschlagen: {error}; '
                           'eigene Ueberlagerung zurueckgenommen.') from error
    print('RAM-Kopie aktiv; middlewared neu gestartet. Wirkung im Dashboard pruefen.')


def remove():
    if not own_mount():
        print('Kein eigener Mount aktiv; kein Neustart erforderlich.')
        return
    command('umount', str(TARGET))
    try:
        restart_middleware()
    except (OSError, RuntimeError) as error:
        raise RuntimeError('Originaldatei wieder sichtbar, aber Middleware-Neustart fehlgeschlagen. '
                           'middlewared pruefen und gezielt neu starten.') from error
    print('Originaldatei wieder aktiv; middlewared neu gestartet.')


def main():
    parser = argparse.ArgumentParser(description='SMART-Standby-Patch fuer TrueNAS (manueller Host-Helfer).')
    parser.add_argument('action', choices=('check', 'apply', 'status', 'remove'))
    args = parser.parse_args()
    try:
        if sys.platform != 'linux' or os.geteuid() != 0:
            raise RuntimeError('Auf dem TrueNAS-Host als root bzw. mit sudo ausfuehren.')
        import fcntl

        RUNTIME.mkdir(mode=0o700, exist_ok=True)
        info = RUNTIME.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o077:
            raise RuntimeError(f'{RUNTIME} muss ein echtes, nur fuer root zugaengliches Verzeichnis sein.')
        if command('findmnt', '-rn', '-T', str(RUNTIME), '-o', 'FSTYPE') != 'tmpfs':
            raise RuntimeError(f'{RUNTIME} liegt nicht auf tmpfs; RAM-Kopie verweigert.')
        with (RUNTIME / 'lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if args.action == 'apply':
                apply()
            elif args.action == 'remove':
                remove()
            elif args.action == 'status':
                active = own_mount()
                print('Eigener RAM-Mount aktiv.' if active else 'Kein eigener RAM-Mount aktiv.')
                print('Dies prueft den Mount, nicht den bereits geladenen Middleware-Code.')
            else:
                own_mount()  # Refuse to inspect an unrelated overlay as the original.
                changed = patch_source(TARGET.read_text(encoding='utf-8'))
                print('Vorlage und Python-Syntax passen; Patch anwendbar.' if changed is not None
                      else 'SMART-Aufruf enthaelt die Anpassung bereits.')
        return 0
    except BlockingIOError:
        print('FEHLER: Eine andere Ausfuehrung des Helfers laeuft bereits.', file=sys.stderr)
    except (OSError, RuntimeError, SyntaxError) as error:
        print(f'FEHLER: {error}', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
