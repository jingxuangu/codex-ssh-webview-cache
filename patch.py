"""Build-specific checks and the Linux side of the Remote-SSH workaround.

The Mac client sends this file to python3 on stdin. No vendor bundle is included.
"""

import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import sys
import tempfile

VERSION = "26.1212.42035"
EXTENSION = "openai.chatgpt-" + VERSION
BUNDLE_SHA256 = "45a0265b4f54e2be1026fed6f953d11e669108258000f61c0ccdca170a661db3"
TREE_SHA256 = "ec51c706649b9d3efc5326a33d23f025aef1be02580199d8cee6c50662f93880"
LABEL = "codex-ssh-webview-cache"


class Refusal(Exception):
    """A precondition failed. Do not modify the installed extension."""


def require(ok, message):
    if not ok:
        raise Refusal(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def private_ancestor(path):
    # VS Code can unpack 0775 directories inside an owner-only extensions
    # directory on Linux. Such paths are inaccessible to the group.
    for parent in path.parents:
        info = parent.stat()
        if info.st_uid == os.getuid() and (info.st_mode & 0o077) == 0:
            return True
    return False


def owned(path, directory=False, private=False):
    """Require a real, user-owned path. Backups must themselves be private."""
    info = path.lstat()
    valid_type = stat.S_ISDIR if directory else stat.S_ISREG
    require(path.resolve() == path and valid_type(info.st_mode), f"Unsafe path: {path}")
    require(info.st_uid == os.getuid(), f"Not owned by this user: {path}")
    if private:
        require(not (info.st_mode & 0o077), f"Private path required: {path}")
    elif info.st_mode & 0o022:
        require(private_ancestor(path), f"Shared write access: {path}")
    return info


def verify_tree(root):
    """Hash every relative POSIX path and file digest, including hidden files."""
    owned(root, directory=True)
    manifest = hashlib.sha256()
    paths = sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix())
    for entry in paths:
        mode = entry.lstat().st_mode
        require(not stat.S_ISLNK(mode), "Symlink in webview directory")
        if stat.S_ISDIR(mode):
            continue
        require(stat.S_ISREG(mode), "Non-regular file in webview directory")
        digest = hashlib.sha256()
        with entry.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        manifest.update(
            entry.relative_to(root).as_posix().encode() + b"\0" + digest.digest()
        )
    require(
        manifest.hexdigest() == TREE_SHA256,
        "Unexpected webview tree. Check the build and files.",
    )


def inspect_extension(folder):
    owned(folder, directory=True)
    package = folder / "package.json"
    owned(package)
    meta = json.loads(package.read_bytes())
    require(
        (meta.get("publisher"), meta.get("name"), meta.get("version"))
        == ("openai", "chatgpt", VERSION),
        "Unsupported extension identity or version",
    )
    owned(folder / "out", directory=True)
    path = folder / "out" / "extension.js"
    owned(path)
    return path


# These identifiers are scoped to the pinned minified build. gt is VS Code,
# r is the Webview, i is its remote resource root, and t is the Webview in
# the HTML builder. The remote host still reads the original index.html.
BOOTSTRAP = r"""
let __cwRoot;
__cwBases.delete(r);
if (gt.env.remoteName === "ssh-remote" &&
    this.extensionVersion === __VERSION__ &&
    require("node:os").hostname() === __HOST__) {
  try {
    const local = gt.Uri.from({scheme: "vscode-local", path: __PATH__});
    const probe = gt.Uri.joinPath(local, "assets", "348410.3a82dfd5fe.js");
    const info = await gt.workspace.fs.stat(probe);
    const mapped = r.asWebviewUri(local);
    if (info.size === 289690 && mapped.scheme === "https" &&
        mapped.authority === "vscode-local+.vscode-resource.vscode-cdn.net") {
      __cwRoot = local;
      __cwBases.set(r, mapped.toString().replace("https://vscode-local", "https://file"));
    }
  } catch { /* A client without the cache keeps the original remote base. */ }
}
this.logger.info("[codex-ssh-webview-cache] source=" + (__cwRoot ? "local-cache" : "remote"));
"""


def build_patch(original, cache, hostname):
    """Use byte offsets only on the exact, hash-verified upstream build."""
    require(
        sha(original) == BUNDLE_SHA256, "Unrecognized extension.js. No patch generated."
    )
    require(
        Path(cache).is_absolute() and ".." not in Path(cache).parts,
        "Invalid Mac cache path",
    )
    setup = (
        BOOTSTRAP.replace("__VERSION__", json.dumps(VERSION))
        .replace("__HOST__", json.dumps(hostname))
        .replace("__PATH__", json.dumps(cache))
    ).encode()

    # All offsets refer to the pristine file. Insertions leave vendor logic in
    # place. Only the renderer watchdog's duration and matching log value change.
    edits = [
        (3524195, b"", b"const __cwBases = new WeakMap();\n"),
        (3524411, b"", b"(__cwBases.get(t) ?? "),
        (3524439, b"", b")"),
        (3526159, b"3e4", b"18e4"),  # timeoutMs reported in diagnostics
        (3526166, b"3e4", b"18e4"),  # renderer readiness timer
        (3545510, b"", setup),
        (3545578, b"", b"__cwRoot ? [i, __cwRoot] : "),
        (3546617, b"", b'this.logger.info("[codex-ssh-webview-cache] view_ready");'),
        (
            3559889,
            b"",
            b'{if(u==="renderer_ready")this.logger.info("[codex-ssh-webview-cache] renderer_ready");return ',
        ),
        (3559912, b"", b"}"),
    ]
    result = original
    for offset, old, new in reversed(edits):
        require(
            offset <= len(result) and result[offset : offset + len(old)] == old,
            "Invalid patch offset",
        )
        result = result[:offset] + new + result[offset + len(old) :]
    return result


def check_syntax(bundle, server):
    node = shutil.which("node")
    if not node:
        for pattern in ("cli/servers/Stable-*/server/node", "bin/*/node"):
            candidates = [
                p for p in server.glob(pattern) if p.is_file() and os.access(p, os.X_OK)
            ]
            if candidates:
                node = str(max(candidates, key=lambda p: p.stat().st_mtime))
                break
    require(node, "No Node.js executable found on PATH or in VS Code Server")
    # Never run the extension and never echo parts of it in syntax errors.
    env = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}
    result = subprocess.run(
        [node, "--check", "-"], input=bundle, capture_output=True, env=env
    )
    require(
        result.returncode == 0,
        "Node syntax check failed. Check the remote Node.js version.",
    )


def atomic_write(path, data, previous, mode=0o600):
    """Prepare privately, then recheck the destination just before replacement."""
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=".cw-", delete=False
    ) as out:
        tmp = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
            os.fchmod(out.fileno(), mode)
            if previous is None:
                # A hard link creates the destination only if still absent.
                os.link(tmp, path)
            else:
                owned(path)
                require(
                    path.read_bytes() == previous, "Concurrent modification. Stopping."
                )
                os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def read_private(path):
    if not os.path.lexists(path):
        return None
    owned(path, private=True)
    return path.read_bytes()


def registered(extensions, folder):
    registry = extensions / "extensions.json"
    owned(registry)
    entries = json.loads(registry.read_bytes())
    matches = [
        row
        for row in entries
        if row.get("identifier", {}).get("id") == "openai.chatgpt"
    ]
    require(
        len(matches) == 1 and matches[0].get("relativeLocation") == folder.name,
        "Expected exactly one registered Codex extension matching " + VERSION,
    )


def manage(action, cache, server, hostname):
    """Check, apply or restore a single user's registered Linux installation."""
    require(action in ("check", "apply", "restore"), "Unknown action")
    owned(server, directory=True)
    extensions = server / "extensions"
    owned(extensions, directory=True)
    folder = extensions / (EXTENSION + "-linux-x64")
    registered(extensions, folder)
    path = inspect_extension(folder)
    mode = stat.S_IMODE(path.stat().st_mode) & 0o777
    current = path.read_bytes()
    state = server / ("." + LABEL + "-" + VERSION)
    if os.path.lexists(state):
        owned(state, directory=True, private=True)
    backup = state / "extension.js.orig"
    receipt = state / "patched.sha256"
    saved = read_private(backup)
    recorded = read_private(receipt)
    if saved is not None:
        require(sha(saved) == BUNDLE_SHA256, "Backup hash mismatch. Stopping.")
    stock = sha(current) == BUNDLE_SHA256
    if not stock:
        require(
            saved is not None and recorded == sha(current).encode(),
            "Unknown or modified extension.js. Refusing to overwrite it.",
        )

    if action == "restore":
        if stock:
            return "Already stock. Nothing changed."
        registered(extensions, folder)
        atomic_write(path, saved, current, mode)
        return "Restored the original bundle. Reload the Remote-SSH window."

    verify_tree(folder / "webview")
    patched = build_patch(current if stock else saved, cache, hostname)
    check_syntax(patched, server)
    if not stock:
        require(
            patched == current,
            "This patch belongs to a different client or host. Restore first.",
        )
        return "Already patched. Files verified."
    if action == "check":
        return "Compatible stock installation. No changes made."

    state.mkdir(mode=0o700, exist_ok=True)
    owned(state, directory=True, private=True)
    if saved is None:
        atomic_write(backup, current, None)
    require(read_private(backup) == current, "Backup verification failed")
    atomic_write(receipt, sha(patched).encode(), recorded)
    registered(extensions, folder)
    atomic_write(path, patched, current, mode)
    return "Patch installed. Reload the Remote-SSH window and check the Codex output."


def remote_main(action, cache):
    os.umask(0o077)
    try:
        require(
            sys.platform == "linux" and os.uname().machine == "x86_64",
            "Requires Linux x86-64",
        )
        require(os.getuid() != 0, "Run as the VS Code user, without sudo")
        print(
            manage(action, cache, Path.home() / ".vscode-server", socket.gethostname())
        )
    except (OSError, ValueError, Refusal) as exc:
        sys.exit("Stopped: " + str(exc))
