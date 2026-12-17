# Fix Codex `renderer_ready_timeout` in VS Code Remote-SSH with Local Webview Caching

If the OpenAI Codex sidebar works locally but gets stuck loading over VS Code Remote-SSH, the remote app server may already be running. This workaround loads matching JavaScript and CSS from your Mac while Codex continues to run commands on the Linux host.

**Codex sidebar error**

```text
Codex could not start
The extension could not start its user interface.
```

**View → Output → Codex** · Relevant log fields

```text
Webview renderer did not become ready
reason=renderer_ready_timeout
receivedWebviewMessage=false
```

> **Experimental, unofficial, and limited to `openai.chatgpt 26.1212.42035`.** This tool modifies one installed extension file on the remote host. Try the current official extension first. If your build differs, leave it intact. No VSIX, extension bundle or webview assets are distributed here.

## Why does Codex work locally but fail over Remote-SSH?

On our high-latency VPN, the Codex log showed `Initialize received`, but the webview sent no message before the startup deadline. Increasing the timeout alone didn't help. With a verified local cache and the longer deadline, the sidebar opened and a read-only command ran on Linux. [See the measurements and limitations](CASE-STUDY.md).

This workaround targets slow delivery of webview assets. SSH connection failures, authentication problems and errors after the renderer starts require separate diagnosis.

## Check compatibility

| Component | Scope |
| --- | --- |
| Client | macOS on Apple Silicon, standard VS Code layout. The case study used VS Code 1.150.0. |
| Remote | Linux x86-64, one stable SSH host, default `~/.vscode-server` layout |
| Extension | Matching official `26.1212.42035` installations on both machines, with the remote build registered and unmodified |
| Tools | Python 3.9+ on both machines, OpenSSH on the Mac, Node.js on the host or bundled with VS Code Server |
| Storage | Allow about 1 GB on the Mac for a private copy of 18,129 files |

Read [cache.py](cache.py) and [patch.py](patch.py) before running them. Use a trusted host and an installation you are allowed to change. Run as the same user who runs VS Code, without sudo.

In a **local Mac terminal**, replace `my-host` with the SSH alias you use in VS Code.

```sh
git clone https://github.com/jingxuangu/codex-ssh-webview-cache.git
cd codex-ssh-webview-cache
python3 cache.py check my-host
```

`check` verifies the installed files, hashes both asset trees and syntax-checks the proposed patch in memory. It leaves the extension and cache untouched. Hashing can take time on network filesystems. If a check fails, stop and investigate the reported mismatch. Do not bypass the hashes.

## Apply and verify

Save your work and let any active Codex tasks finish. Avoid extension updates or another install while the tool is running.

```sh
python3 cache.py apply my-host
```

1. In the Remote‑SSH window, run **Developer: Reload Window** and open Codex.
2. In the Codex output, look for `[codex-ssh-webview-cache] source=local-cache`, then `renderer_ready` and `view_ready`. Full startup can still take minutes.
3. Ask Codex to run `hostname` and `pwd` without changing files. Compare the result privately with your VS Code remote terminal.

If the log says `source=remote`, the client cache probe or resource mapping did not match. The extension will try its usual remote files with the longer deadline. Run `check` again on the same Mac. If the cache is missing, `apply` can recreate it. A damaged cache or an unfamiliar installation is left untouched.

## Restore

```sh
python3 cache.py restore my-host
```

Reload the Remote‑SSH window. Restore verifies the backup and the installed patch fingerprint before replacing anything. It works even if the Mac extension was removed. If another update or manual edit intervened, the tool refuses to overwrite it. Use VS Code’s official extension reinstall flow if you need a fresh copy after an incompatible change.

Restore keeps the backup and local cache. Once every host using the cache has been restored, you can remove this tool’s version-specific cache folder in Finder. Keep the backup until you have verified the restored installation.

## What changes

| Location | Effect |
| --- | --- |
| Mac `~/Library/Application Support/codex-ssh-webview-cache/26.1212.42035/webview` | A private, verified copy of the installed Mac extension’s static files. It can remain if the remote step fails. |
| Linux `~/.vscode-server/.codex-ssh-webview-cache-26.1212.42035/` | Original bundle and SHA-256 of the installed patch |
| Linux `~/.vscode-server/extensions/openai.chatgpt-26.1212.42035-linux-x64/out/extension.js` | Selects a local resource base when available, logs startup milestones and raises the renderer watchdog from 30 to 180 seconds |

The Mac sends the Python helper and quoted arguments through your existing SSH connection. The remote host learns the absolute Mac cache path, which can include your Mac username. The patch uses VS Code’s resource service and allows the dedicated webview directory alongside the original root. It leaves the content security policy, authentication, chat history, SSH settings and update settings alone. It starts no HTTP server.

The extension update process can replace this patch. The implementation depends on internal VS Code URI handling and one exact bundle hash. A different VS Code build, a login alias that rotates across nodes or a different Mac can change the result. The longer timer applies to that patched installation even when the cache is unavailable.

## Development

```sh
python3 -m unittest discover -s tests -v
```

The tests use a synthetic JavaScript fixture, temporary directories and Node.js. They require no Codex account or SSH access. See [the case study](CASE-STUDY.md) for how the live experiment differed from these tests.

If you open an issue, include the OS pair, versions, cache-selection result and elapsed times. Omit raw logs, screenshots with private projects, account details, hostnames, paths and credentials.

[MIT](LICENSE) covers the original code and documentation in this repository. Third-party software remains subject to its own terms. This project is independent of OpenAI and Microsoft.
