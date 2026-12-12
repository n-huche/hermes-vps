"""Regression tests without SSH, Tailscale credentials, Docker or systemd."""

import datetime as dt
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from host import control


def production(node_id="old", **fields):
    return dict(nodeId=node_id, name=control.NAME + ".example", os="linux",
                tags=[control.TAG], **fields)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"HOST": "192.0.2.1", "FENCED": ""}))
        self.new = {"id": "new", "host": "100.64.0.1"}
        self.enterContext(patch.object(control, "MAC", False))
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(control, "LOCAL", directory))
        self.enterContext(patch.object(control, "DESKTOP_PLIST", directory / "desktop"))
        for fn in ("devices", "bootstrap", "converge", "restore", "remote", "device",
                   "ts_call", "verify", "output"):
            setattr(self, fn, self.enterContext(patch.object(control, fn)))
        self.bootstrap.return_value = self.new
        self.output.return_value = '{"Self":{"ID":"operator"}}'
        self.device.return_value = production("new")

    def test_requires_confirmation_before_bootstrap(self):
        for peers in ([], [production()], [production(connectedToControl=False)],
                      [production(connectedToControl=True)], [production(connectedToControl=None)]):
            for value in ("", "wrong"):
                with self.subTest(peers=peers, value=value):
                    self.devices.return_value = peers
                    os.environ["FENCED"] = value
                    with self.assertRaisesRegex(ValueError, "FENCED="):
                        control.recover()
                    self.assertEqual(os.environ["FENCED"], value)
        self.bootstrap.assert_not_called()
        self.ts_call.assert_not_called()

    def test_change_during_recovery_prevents_activation(self):
        old = [production(connectedToControl=False)]
        for after in ([], [production("other")], [production(connectedToControl=True)],
                      [production()]):
            with self.subTest(after=after):
                self.devices.side_effect = [old, after]
                os.environ["FENCED"] = "old"
                with self.assertRaises(ValueError):
                    control.recover()
        self.ts_call.assert_not_called()
        self.assertTrue(all(call.args[1] == "ready" for call in self.remote.call_args_list))

    def test_absence_cannot_confirm_an_unidentified_or_new_node(self):
        os.environ["FENCED"] = "ausente"
        self.devices.return_value = [production(None)]
        with self.assertRaisesRegex(ValueError, "ID válido"):
            control.recover()
        self.bootstrap.assert_not_called()
        self.devices.side_effect = [[], [production()]]
        with self.assertRaisesRegex(ValueError, "FENCED=old"):
            control.recover()
        self.ts_call.assert_not_called()

    def test_manual_activation_requires_matching_id(self):
        self.devices.return_value = [production(connectedToControl=False)]
        with self.assertRaisesRegex(ValueError, "FENCED=old"):
            control.activate(self.new)
        self.ts_call.assert_not_called()

    def test_confirmed_replacement(self):
        for connected in (False, True):
            with self.subTest(connected=connected):
                self.devices.return_value = [production(connectedToControl=connected)]
                os.environ["FENCED"] = "old"
                control.recover()
                self.ts_call.assert_called_once_with("device/old", method="DELETE")
                self.ts_call.reset_mock()

    def test_confirmed_absence_never_deletes(self):
        self.devices.return_value = []
        os.environ["FENCED"] = "ausente"
        control.recover()
        self.ts_call.assert_not_called()
        self.remote.assert_called_with(dict(self.new, host=control.NAME + ".example"), "status")


class StatusTests(unittest.TestCase):
    def status(self, *markers, dns="hermes", explicit=False, timer=0, hours=0):
        # Run the real status branch against temporary state and fake host services.
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            for marker in markers:
                (state / marker).touch()
            digest = "sha256:" + "a" * 64
            (state / "image").write_text(digest)
            created = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)
            (state / "last.json").write_text(json.dumps({
                "created-at": created.isoformat(), "object": "test.zip.age", "bytes": 123,
            }))
            runtime = (control.ROOT / "host/runtime.sh").read_text()
            script = """
docker() {
    case "$1" in
        compose) echo "nousresearch/hermes-agent@$DIGEST";;
        inspect) echo "$DIGEST";;
    esac
}
tailscale() { echo "$NODE"; }
systemctl() { if [[ $1 == is-active ]]; then return "$TIMER"; fi; }
df() { echo 'disk'; }
""" + runtime.replace("state=/var/lib/hermes-infra", 'state="$TEST_STATE"')
            env = dict(os.environ, TEST_STATE=tmp, DIGEST=digest, TIMER=str(timer),
                       NODE=json.dumps({"BackendState": "Running", "Self": {
                           "ID": "node", "DNSName": dns + ".example."}}))
            result = subprocess.run(["bash", "-s", "--", "locked", "status",
                                     "hermes" if explicit else ""],
                                    env=env, input=script, text=True, capture_output=True)
            self.assertIn("test.zip.age", result.stdout, result.stderr)
            return result.returncode

    def test_stop_and_restore_are_unhealthy_even_with_recent_backup(self):
        for explicit in (True, False):
            self.assertEqual(self.status("active", "inhibit", explicit=explicit), 1)
            self.assertEqual(self.status("inhibit", explicit=explicit), 1)

    def test_only_explicit_candidate_can_be_inactive(self):
        self.assertEqual(self.status("inhibit", dns="hermes-abc", explicit=True), 0)
        self.assertEqual(self.status("inhibit", dns="hermes-abc"), 1)

    def test_active_gateway_still_requires_timer_and_fresh_backup(self):
        self.assertEqual(self.status("active"), 0)
        self.assertEqual(self.status("active", timer=3), 1)
        self.assertEqual(self.status("active", hours=13), 1)

    def test_monitor_notifies_on_failed_status(self):
        with patch.object(control, "output", return_value='{"BackendState":"Running"}'), \
             patch.object(control, "target", return_value={"id": "node", "host": "hermes"}), \
             patch.object(subprocess, "run", return_value=Mock(returncode=1)) as run:
            control.check()
            self.assertEqual(run.call_args.args[0][0], "/usr/bin/osascript")
