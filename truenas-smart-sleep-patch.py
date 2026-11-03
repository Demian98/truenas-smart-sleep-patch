#!/usr/bin/env python3
# TrueNAS SMART Sleep Patch: -n standby ergaenzen, damit schlafende HDDs ruhen.
# Aktuelle Systemdatei nach /run (RAM) kopieren, patchen, per Bind-Mount einblenden
# und middlewared neu starten. Original, SMART-Takt und Selbsttests bleiben gleich.
#
# Manuell: sudo python3 truenas-smart-sleep-patch.py check|apply|status|remove
# TrueNAS Post Init, Typ Command:
#   /usr/bin/python3 /mnt/ssdpool/plain/scripts/truenas-smart-sleep-patch.py boot
# boot plant apply per systemd-Timer ein und kehrt sofort zurueck.
# Wartezeit unten mit BOOT_DELAY_MINUTES einstellen (Standard: 10 Minuten).
# Ohne Boot-Eintrag verschwindet der Patch beim NAS-Neustart.
# remove bricht auch einen noch wartenden Boot-Job ab. Job-Log:
#   journalctl -b -u truenas-smart-sleep-patch.service
#
# Inspiriert von https://github.com/itiligent/TrueNAS-Tricks
# Kompatibilitaet weiter mit dessen spindown-v25.patch vergleichen (Basis: 25.10.7).
# Bei Erweiterungen klein bleiben; sonst den Umstieg auf TrueNAS-Tricks pruefen.

import argparse
import ast
import os
from pathlib import Path
import stat
import subprocess
import sys


# Wartezeit ab boot-Aufruf: Reserve fuer den TrueNAS-Apps-Start.
BOOT_DELAY_MINUTES = 10

TARGET = Path('/usr/lib/python3/dist-packages/middlewared/utils/disks_/disk_class.py')
RUNTIME = Path('/run/truenas-smart-standby')
COPY = RUNTIME / 'disk_class.py'
BOOT_UNIT = 'truenas-smart-sleep-patch.service'
BOOT_TIMER = 'truenas-smart-sleep-patch.timer'
ORIGINAL = 'cmd = ["smartctl", "-x", self.devpath]'
PATCHED = 'cmd = ["smartctl", "-n", "standby", "-x", self.devpath]'


def patch_source(source):
    """Change only the expected assignment in DiskEntry.smartctl_info; never execute it."""
    # Nach Updates lieber abbrechen, als eine aehnliche, aber falsche Stelle zu patchen.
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
    # Gleicher Inhalt reicht nicht: Der Mount muss genau unsere RAM-Datei verwenden.
    if not COPY.is_file() or not os.path.samefile(TARGET, COPY):
        raise RuntimeError(f'Fremder Mount auf {TARGET}; wird nicht veraendert.')
    return True


def boot():
    # Post Init kann noch mit dem asynchronen Apps-Start ueberlappen. Reserve geben,
    # ohne den Init-Auftrag oder einen Python-Prozess warten zu lassen.
    command('systemd-run', '--no-block', '--collect', f'--unit={BOOT_UNIT}',
            f'--on-active={BOOT_DELAY_MINUTES}min', '--timer-property=AccuracySec=1s',
            '--property=Type=oneshot', '--property=After=ix-postinit.service docker.service',
            sys.executable, '-u', str(Path(__file__).resolve()), 'apply')
    print(f'Boot-Timer eingeplant; apply in {BOOT_DELAY_MINUTES} Minuten, fruehestens nach Post Init. '
          f'Log: journalctl -b -u {BOOT_UNIT}')


def cancel_boot():
    # Erst den Timer stoppen, damit er beim Abbruch keinen neuen apply-Job startet.
    # Danach auch einen bereits gestarteten oder eingeplanten Service beenden.
    for unit in (BOOT_TIMER, BOOT_UNIT):
        query = ('systemctl', 'list-units', '--all', '--plain', '--no-legend', '--no-pager', unit)
        if command(*query):
            try:
                command('systemctl', 'stop', unit)
            except RuntimeError:
                # Eine transiente Unit kann zwischen Abfrage und stop verschwinden.
                if command(*query):
                    raise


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
        # Bei einem fehlgeschlagenen Neustart wieder die Originaldatei einblenden.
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
    parser = argparse.ArgumentParser(description='SMART-Standby-Patch fuer TrueNAS (Host-Helfer).')
    parser.add_argument('action', choices=('check', 'apply', 'status', 'remove', 'boot'))
    args = parser.parse_args()
    try:
        if sys.platform != 'linux' or os.geteuid() != 0:
            raise RuntimeError('Auf dem TrueNAS-Host als root bzw. mit sudo ausfuehren.')
        if args.action == 'boot':
            boot()  # Vor der Dateisperre einplanen: Der getrennte Job braucht sie selbst.
            return 0
        if args.action == 'remove':
            cancel_boot()  # Erst den Job beenden, dann seine Dateisperre uebernehmen.
        import fcntl

        # Nur private RAM-Dateien verwenden; parallele Aenderungen ausschliessen.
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
