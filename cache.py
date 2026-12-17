#!/usr/bin/env python3
"""Prepare a verified Mac cache and manage its companion Remote-SSH patch."""

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import patch


def verify_source(source):
    entry = patch.inspect_extension(source)
    patch.require(
        patch.sha(entry.read_bytes()) == patch.BUNDLE_SHA256,
        "Unexpected local extension.js. Check the installed version.",
    )
    patch.verify_tree(source / "webview")


def prepare_cache(source, cache, install):
    verify_source(source)
    # Create a dedicated, private copy so an update to the Mac extension
    # cannot silently change the files the previous remote version will load.
    private = cache.parent.parent
    if os.path.lexists(private):
        patch.owned(private, directory=True, private=True)
    if os.path.lexists(cache.parent):
        patch.owned(cache.parent, directory=True, private=True)
    if os.path.lexists(cache):
        patch.verify_tree(cache)
        return "Verified existing Mac cache."
    if not install:
        return "Mac source verified. Apply will create a private cache."

    patch.owned(private.parent, directory=True)
    private.mkdir(mode=0o700, exist_ok=True)
    patch.owned(private, directory=True, private=True)
    cache.parent.mkdir(mode=0o700, exist_ok=True)
    patch.owned(cache.parent, directory=True, private=True)
    with tempfile.TemporaryDirectory(dir=cache.parent, prefix=".staging-") as scratch:
        staged = Path(scratch) / "webview"
        shutil.copytree(
            source / "webview", staged, symlinks=True, copy_function=shutil.copyfile
        )
        patch.verify_tree(staged)
        patch.require(
            not os.path.lexists(cache), "Cache appeared during installation. Run check."
        )
        staged.rename(cache)
    return "Created and verified the Mac cache."


def ssh_command(host):
    # Require an SSH config alias. No user input is interpolated into a shell.
    patch.require(
        re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", host),
        "Use an SSH config alias, without user@, ports or flags.",
    )
    return ["/usr/bin/ssh", "-T", "--", host, "python3 -I -B -"]


def remote_program(action, cache):
    # Only this tool's Python source and two quoted arguments go over stdin.
    # Restore does not need the Mac path or the local extension.
    helper = Path(__file__).resolve().with_name("patch.py").read_bytes()
    name = str(cache) if action != "restore" else ""
    return helper + f"\nremote_main({action!a}, {name!a})\n".encode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "apply", "restore"])
    parser.add_argument("host", help="Trusted alias from your SSH config")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        command = ssh_command(args.host)
        patch.require(sys.platform == "darwin", "Run this command on your Mac")
        patch.require(os.getuid() != 0, "Run as the VS Code user, without sudo")
        home = Path.home()
        source = home / ".vscode" / "extensions" / (patch.EXTENSION + "-darwin-arm64")
        cache = (
            home
            / "Library"
            / "Application Support"
            / patch.LABEL
            / patch.VERSION
            / "webview"
        )
        if args.action != "restore":
            print("Verifying local files...", flush=True)
            print(prepare_cache(source, cache, args.action == "apply"), flush=True)
        print(
            f"Running {args.action} via SSH. Large file trees can take a while.",
            flush=True,
        )
        result = subprocess.run(command, input=remote_program(args.action, cache))
        if result.returncode:
            sys.exit(
                "Remote command failed or was interrupted. Verify the state before retrying."
            )
    except (OSError, ValueError, patch.Refusal) as exc:
        sys.exit("Stopped: " + str(exc))


if __name__ == "__main__":
    main()
