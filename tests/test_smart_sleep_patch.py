"""The host helper must reject changed code and leave unrelated mounts alone."""
import importlib.util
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


if __name__ == '__main__':
    unittest.main()
