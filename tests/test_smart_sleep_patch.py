"""The host helper must reject changed code and leave unrelated mounts alone."""
import contextlib
import importlib.util
import io
import sys
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import call, patch


SPEC = importlib.util.spec_from_file_location(
    'smart_sleep_patch', Path(__file__).resolve().parents[1] / 'truenas-smart-sleep-patch.py')
helper = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(helper)

SOURCE = '''import json
class DiskEntry:
    def __init__(self):
        self.devpath = "/dev/sdb"

    def smartctl_info(self, return_json=False, raise_alert=True):
        cmd = ["smartctl", "-x", self.devpath]
        if return_json:
            cmd.extend(["-jc"])
        stdout = self.__run_smartctl_cmd_impl(cmd, raise_alert)
        if return_json:
            return json.loads(stdout)
        else:
            return stdout

    def smartctl_test(self, ttype, raise_alert=True):
        self.__run_smartctl_cmd_impl(["smartctl", self.devpath, "-t", ttype], raise_alert)

    def __run_smartctl_cmd_impl(self, cmd, raise_alert):
        self.last_command = cmd
        self.last_raise_alert = raise_alert
        return '{"test_value": 7}'
'''


class SmartStandbyPatchTests(unittest.TestCase):
    def test_arguments_json_and_self_tests(self):
        namespace = {}
        patched = helper.patch_source(SOURCE)
        exec(patched, namespace)
        disk = namespace['DiskEntry']()
        self.assertEqual(disk.smartctl_info(True, False), {'test_value': 7})
        self.assertEqual(disk.last_command, ['smartctl', '-n', 'standby', '-x', '/dev/sdb', '-jc'])
        self.assertFalse(disk.last_raise_alert)
        self.assertEqual(disk.smartctl_info(), '{"test_value": 7}')
        self.assertTrue(disk.last_raise_alert)
        disk.smartctl_test('long')
        self.assertEqual(disk.last_command, ['smartctl', '/dev/sdb', '-t', 'long'])
        self.assertIsNone(helper.patch_source(patched))

    def test_only_changes_the_assignment_in_the_expected_method(self):
        source = SOURCE + '\n' + helper.ORIGINAL + '\n'
        result = helper.patch_source(source)
        self.assertTrue(result.endswith(helper.ORIGINAL + '\n'))
        self.assertEqual(result.count(helper.PATCHED), 1)

    def test_refuses_changed_missing_or_ambiguous_code(self):
        variants = [
            SOURCE.replace('class DiskEntry:', 'class AnotherDisk:'),
            SOURCE.replace('def smartctl_info(', 'def different_method('),
            SOURCE.replace('"-x"', '"-a"'),
            SOURCE.replace('        if return_json:', '        ' + helper.ORIGINAL + '\n        if return_json:', 1),
            SOURCE + '\n' + SOURCE,
        ]
        for source in variants:
            with self.subTest(source=source):
                with self.assertRaises(RuntimeError):
                    helper.patch_source(source)
        with self.assertRaises(SyntaxError):
            helper.patch_source(SOURCE + '\ninvalid python !')


class SmartStandbyMountTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.target = Path(temporary.name) / 'original.py'
        self.copy = Path(temporary.name) / 'copy.py'
        self.target.write_text(SOURCE, encoding='utf-8')
        self.enterContext(patch.object(helper, 'TARGET', self.target))
        self.enterContext(patch.object(helper, 'COPY', self.copy))

    def test_apply_uses_fresh_source_instead_of_an_old_copy(self):
        self.copy.write_text('old system code', encoding='utf-8')
        self.target.write_text(SOURCE + '\n# upstream update\n', encoding='utf-8')
        with patch.object(helper, 'own_mount', side_effect=[False, True]), \
                patch.object(helper, 'command') as command:
            helper.apply()
        self.assertTrue(self.copy.read_text(encoding='utf-8').endswith('# upstream update\n'))
        self.assertIn(helper.PATCHED, self.copy.read_text(encoding='utf-8'))
        self.assertEqual(command.call_args_list, [
            call('mount', '--bind', str(self.copy), str(self.target)),
            call('systemctl', 'restart', 'middlewared.service'),
        ])
        self.assertEqual(self.target.read_text(encoding='utf-8'), SOURCE + '\n# upstream update\n')

    def test_restart_failure_removes_overlay_and_restarts_original(self):
        with patch.object(helper, 'own_mount', side_effect=[False, True, True]), \
                patch.object(helper, 'command', side_effect=[None, RuntimeError('restart failed'), None, None]) as cmd:
            with self.assertRaisesRegex(RuntimeError, 'zurueckgenommen'):
                helper.apply()
        self.assertEqual(cmd.call_args_list[-2:], [
            call('umount', str(self.target)), call('systemctl', 'restart', 'middlewared.service')])

    def test_rollback_failure_is_reported(self):
        with patch.object(helper, 'own_mount', side_effect=[False, True, True]), \
                patch.object(helper, 'command', side_effect=[None, RuntimeError('restart failed'),
                                                           RuntimeError('unmount failed')]):
            with self.assertRaisesRegex(RuntimeError, 'Ruecknahme ebenfalls fehlgeschlagen'):
                helper.apply()

    def test_refuses_foreign_mount_without_unmount_or_restart(self):
        self.copy.write_text(SOURCE, encoding='utf-8')  # Same contents do not imply the same inode.
        with patch.object(helper.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')) as run:
            with self.assertRaisesRegex(RuntimeError, 'Fremder Mount'):
                helper.remove()
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0][0], 'findmnt')

    def test_repeated_apply_and_remove_without_mount_do_not_restart(self):
        with patch.object(helper, 'own_mount', return_value=True), patch.object(helper, 'command') as command:
            helper.apply()
            command.assert_not_called()
        with patch.object(helper, 'own_mount', return_value=False), patch.object(helper, 'command') as command:
            helper.remove()
            command.assert_not_called()

    def test_changed_source_is_rejected_before_copy_mount_or_restart(self):
        self.target.write_text(SOURCE.replace('"-x"', '"-a"'), encoding='utf-8')
        with patch.object(helper, 'own_mount', return_value=False), patch.object(helper, 'command') as command:
            with self.assertRaises(RuntimeError):
                helper.apply()
            command.assert_not_called()
        self.assertFalse(self.copy.exists())

    def test_already_patched_original_needs_no_overlay(self):
        self.target.write_text(helper.patch_source(SOURCE), encoding='utf-8')
        with patch.object(helper, 'own_mount', return_value=False), patch.object(helper, 'command') as command:
            helper.apply()
            command.assert_not_called()
        self.assertFalse(self.copy.exists())

    def test_remove_reports_if_original_could_not_be_reloaded(self):
        with patch.object(helper, 'own_mount', return_value=True), \
                patch.object(helper, 'command', side_effect=[None, RuntimeError('restart failed')]):
            with self.assertRaisesRegex(RuntimeError, 'Originaldatei wieder sichtbar'):
                helper.remove()



class SmartStandbyBootTests(unittest.TestCase):
    def test_boot_queues_apply_after_ten_minutes_without_blocking(self):
        with patch.object(helper, 'command') as cmd, patch.object(helper, 'apply') as apply:
            helper.boot()
        args = cmd.call_args.args
        self.assertEqual(cmd.call_count, 1)
        self.assertEqual(args[0], 'systemd-run')
        self.assertIn('--no-block', args)
        self.assertIn('--on-active=10min', args)
        self.assertIn('--timer-property=AccuracySec=1s', args)
        self.assertIn('--property=Type=oneshot', args)
        self.assertIn('--property=After=ix-postinit.service docker.service', args)
        self.assertEqual(args[-4:], (sys.executable, '-u', str(Path(helper.__file__).resolve()), 'apply'))
        self.assertFalse(any(a.startswith(('--on-boot', '--on-calendar', '--wait', '--scope', '--pipe')) for a in args))
        self.assertFalse(any('Requires=' in a or 'Wants=' in a for a in args))
        apply.assert_not_called()

    def test_configured_boot_delay_is_used_by_timer_and_message(self):
        output = io.StringIO()
        with patch.object(helper, 'BOOT_DELAY_MINUTES', 15), \
                patch.object(helper, 'command') as cmd, contextlib.redirect_stdout(output):
            helper.boot()
        self.assertIn('--on-active=15min', cmd.call_args.args)
        self.assertIn('apply in 15 Minuten', output.getvalue())

    def test_boot_entry_returns_before_creating_ram_files_or_taking_a_lock(self):
        with patch.object(sys, 'argv', ['helper.py', 'boot']), \
                patch.object(sys, 'platform', 'linux'), \
                patch.object(helper.os, 'geteuid', return_value=0, create=True), \
                patch.object(helper, 'boot') as boot, \
                patch.object(Path, 'mkdir', side_effect=AssertionError('boot must only schedule')):
            self.assertEqual(helper.main(), 0)
        boot.assert_called_once_with()

    def test_cancel_stops_timer_before_a_queued_or_running_service(self):
        with patch.object(helper, 'command', side_effect=['timer', '', 'service', '']) as cmd:
            helper.cancel_boot()
        stops = [c for c in cmd.call_args_list if c.args[:2] == ('systemctl', 'stop')]
        self.assertEqual(stops, [call('systemctl', 'stop', helper.BOOT_TIMER),
                                 call('systemctl', 'stop', helper.BOOT_UNIT)])
        with patch.object(helper, 'command', return_value='') as cmd:
            helper.cancel_boot()
        self.assertEqual(cmd.call_count, 2)  # Both units may already be gone.

    def test_cancel_stops_timer_even_if_service_has_not_started(self):
        with patch.object(helper, 'command', side_effect=['timer', '', '']) as cmd:
            helper.cancel_boot()
        self.assertEqual(cmd.call_args_list[1], call('systemctl', 'stop', helper.BOOT_TIMER))
        self.assertEqual(cmd.call_count, 3)

    def test_cancel_stops_service_even_if_timer_is_already_gone(self):
        with patch.object(helper, 'command', side_effect=['', 'service', '']) as cmd:
            helper.cancel_boot()
        self.assertEqual(cmd.call_args_list[-1], call('systemctl', 'stop', helper.BOOT_UNIT))

    def test_cancel_handles_a_unit_disappearing_between_query_and_stop(self):
        with patch.object(helper, 'command', side_effect=['timer', RuntimeError('gone'), '', '']):
            helper.cancel_boot()
        with patch.object(helper, 'command', side_effect=['timer', RuntimeError('stop failed'), 'timer']):
            with self.assertRaisesRegex(RuntimeError, 'stop failed'):
                helper.cancel_boot()

    def test_remove_stops_if_the_boot_job_could_not_be_cancelled(self):
        with patch.object(sys, 'argv', ['helper.py', 'remove']), \
                patch.object(sys, 'platform', 'linux'), \
                patch.object(helper.os, 'geteuid', return_value=0, create=True), \
                patch.object(helper, 'cancel_boot', side_effect=RuntimeError('stop failed')), \
                patch.object(helper, 'remove') as remove, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(helper.main(), 1)
        remove.assert_not_called()

    def test_schedule_failure_is_reported_without_applying_the_patch(self):
        with patch.object(sys, 'argv', ['helper.py', 'boot']), \
                patch.object(sys, 'platform', 'linux'), \
                patch.object(helper.os, 'geteuid', return_value=0, create=True), \
                patch.object(helper, 'command', side_effect=OSError('systemd-run unavailable')), \
                patch.object(helper, 'apply') as apply, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(helper.main(), 1)
        apply.assert_not_called()


if __name__ == '__main__':
    unittest.main()
