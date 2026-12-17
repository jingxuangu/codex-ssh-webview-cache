"""No SSH, user configuration, credentials or installed extensions required."""

import hashlib
import json
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import unittest
from unittest import mock

import cache
import patch


def dummy_bundle():
    # A synthetic JS harness with whitespace between the pinned insertion sites.
    # No extension code is needed or executed.
    data = bytearray(b" " * 3560000)

    def put(offset, text):
        value = text.encode()
        data[offset : offset + len(value)] = value

    put(0, "const unrelated = 3e4;")
    put(3524350, "function base(t) { return ")
    put(3524411, '"remote"')
    put(3524439, "; }")
    put(3526130, "const timer = [")
    put(3526159, "3e4,   3e4];")
    put(3545410, 'async function setup(r, gt) { let i = "remote";')
    put(3545550, "let roots = ")
    put(3545578, "[i];")
    put(3546660, "return roots; }")
    put(3559850, "const onPhase = u => ")
    put(3559889, "u")
    put(3559912, ";")
    return bytes(data)


class CacheTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = dummy_bundle()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.server = self.root / ".vscode-server"
        self.ext = self.server / "extensions" / (patch.EXTENSION + "-linux-x64")
        self.js = self.ext / "out/extension.js"
        self.js.parent.mkdir(parents=True)
        self.js.write_bytes(self.bundle)
        self.js.chmod(0o644)
        self.registry = self.ext.parent / "extensions.json"
        self.registry.write_text(
            json.dumps(
                [
                    {
                        "identifier": {"id": "openai.chatgpt"},
                        "relativeLocation": self.ext.name,
                    }
                ]
            )
        )
        self.registry.chmod(0o664)
        (self.ext / "package.json").write_text(
            json.dumps(
                {
                    "name": "chatgpt",
                    "publisher": "openai",
                    "version": patch.VERSION,
                }
            )
        )
        self.assets = self.ext / "webview"
        self.assets.mkdir()
        (self.assets / "index.html").write_bytes(b"test")
        tree = hashlib.sha256(
            b"index.html\0" + hashlib.sha256(b"test").digest()
        ).hexdigest()
        constants = mock.patch.multiple(
            patch, BUNDLE_SHA256=patch.sha(self.bundle), TREE_SHA256=tree
        )
        constants.start()
        self.addCleanup(constants.stop)
        self.cache = (
            self.root / "Mac's Library" / patch.LABEL / patch.VERSION / "webview"
        )
        self.cache.parent.parent.parent.mkdir()
        self.state = self.server / ("." + patch.LABEL + "-" + patch.VERSION)

    def run_action(self, action):
        return patch.manage(action, str(self.cache), self.server, socket.gethostname())

    def test_check_apply_repeat_restore(self):
        registry = self.registry.read_bytes()
        self.run_action("check")
        self.assertFalse(self.state.exists())
        self.assertEqual(self.js.read_bytes(), self.bundle)
        self.run_action("apply")
        changed = self.js.read_bytes()
        self.assertNotEqual(changed, self.bundle)
        self.assertEqual((self.state / "extension.js.orig").read_bytes(), self.bundle)
        self.assertEqual(self.js.stat().st_mode & 0o777, 0o644)
        self.assertIn("Already patched", self.run_action("apply"))
        self.assertEqual(self.js.read_bytes(), changed)
        self.run_action("restore")
        self.assertEqual(self.js.read_bytes(), self.bundle)
        self.assertIn("Already stock", self.run_action("restore"))
        self.assertEqual(self.registry.read_bytes(), registry)

    def test_synthetic_webview_runtime(self):
        # This test executes only the fake bundle defined above.
        code = patch.build_patch(self.bundle, str(self.cache), socket.gethostname())
        runtime = Path(__file__).with_name("runtime.cjs").read_bytes()
        subprocess.run(["node", "-"], input=code + b"\n" + runtime, check=True)

    def test_unknown_bundle_refused(self):
        self.js.write_bytes(self.bundle + b" ")
        for action in ("check", "apply", "restore"):
            with self.assertRaises(patch.Refusal):
                self.run_action(action)
        self.assertFalse(self.state.exists())

    def test_registry_change_prevents_restore(self):
        self.run_action("apply")
        patched = self.js.read_bytes()
        self.registry.write_text("[]")
        with self.assertRaises(patch.Refusal):
            self.run_action("restore")
        self.assertEqual(self.js.read_bytes(), patched)

    def test_refuse_edits_after_install(self):
        self.run_action("apply")
        self.js.write_bytes(b"new version")
        with self.assertRaises(patch.Refusal):
            self.run_action("restore")
        self.assertEqual(self.js.read_bytes(), b"new version")

    def test_refuse_damaged_backup(self):
        self.run_action("apply")
        (self.state / "extension.js.orig").write_bytes(b"bad")
        saved = self.js.read_bytes()
        with self.assertRaises(patch.Refusal):
            self.run_action("restore")
        self.assertEqual(self.js.read_bytes(), saved)

    def test_reject_symlinks(self):
        alias = self.assets / "link"
        alias.symlink_to(self.js)
        with self.assertRaises(patch.Refusal):
            self.run_action("apply")
        alias.unlink()
        real = self.js.rename(self.ext / "original")
        self.js.symlink_to(real)
        with self.assertRaises(patch.Refusal):
            self.run_action("apply")
        self.assertEqual(real.read_bytes(), self.bundle)

    def test_check_never_creates_cache_and_apply_rechecks_copy(self):
        cache.prepare_cache(self.ext, self.cache, False)
        self.assertFalse(self.cache.exists())
        cache.prepare_cache(self.ext, self.cache, True)
        self.assertEqual((self.cache / "index.html").read_bytes(), b"test")
        (self.cache / "index.html").write_bytes(b"changed")
        with self.assertRaises(patch.Refusal):
            cache.prepare_cache(self.ext, self.cache, True)
        self.assertEqual((self.cache / "index.html").read_bytes(), b"changed")

    def test_mismatched_remote_asset(self):
        (self.assets / "extra").write_text("unexpected")
        with self.assertRaises(patch.Refusal):
            self.run_action("apply")
        self.assertFalse(self.state.exists())

    def test_node_failure_leaves_installation_untouched(self):
        with mock.patch.object(shutil, "which", return_value=None):
            with self.assertRaises(patch.Refusal):
                self.run_action("apply")
        self.assertEqual(self.js.read_bytes(), self.bundle)
        self.assertFalse(self.state.exists())

    def test_quoted_arguments_and_ssh_restrictions(self):
        unusual = str(self.cache) + " ' \" \n 你好 $HOME"
        data = cache.remote_program("apply", unusual)
        compile(data, "remote", "exec")
        self.assertIn(ascii(unusual).encode(), data)
        self.assertNotIn(
            ascii(unusual).encode(), cache.remote_program("restore", unusual)
        )
        self.assertEqual(cache.ssh_command("lab-01")[-2], "lab-01")
        for invalid in ("-oProxyCommand=bad", "x;echo", "a b", "a@b", "a\n", ""):
            with self.assertRaises(patch.Refusal):
                cache.ssh_command(invalid)

    def test_private_state_required(self):
        self.state.mkdir(mode=0o700)
        self.state.chmod(0o755)
        with self.assertRaises(patch.Refusal):
            self.run_action("apply")

    def test_concurrent_change_is_not_replaced(self):
        with self.assertRaises(patch.Refusal):
            patch.atomic_write(self.js, b"patched", b"outdated")
        self.assertEqual(self.js.read_bytes(), self.bundle)
        self.assertFalse(list(self.js.parent.glob(".cw-*")))


if __name__ == "__main__":
    unittest.main()
