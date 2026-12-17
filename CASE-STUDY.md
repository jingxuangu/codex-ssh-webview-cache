# When 180 seconds still wasn’t enough

On a Mac connected to a Linux workspace through a high-latency VPN, the Codex sidebar worked in a local VS Code window. In a Remote‑SSH window, the app server acknowledged initialization, but the webview sent no message before the renderer deadline.

The practical question was whether we could keep the remote workspace and execution host while reducing the static files that had to travel over SSH at startup.

## What we observed

The main comparison used VS Code 1.150.0 and Codex extension 26.1212.42035 on Apple Silicon and Linux x86-64. The first three rows came from an isolated setup. The last row came from the everyday VS Code profile.

| Configuration | Observed outcome |
| --- | --- |
| Stock extension, 30 s deadline | Renderer timeout with no webview message |
| Only the renderer deadline and its diagnostic value changed to 180 s | Same timeout after 180 s. The first observed JavaScript file open was about 56 s after the HTML file open. |
| 180 s deadline and a verified Mac cache | Renderer ready about 38.8 s after cache selection. The view eventually opened. |
| Same approach in the everyday profile | Renderer ready about 2.7 s after cache selection. The application reported about 149 s to mount its routes. A read-only command returned the expected remote environment and project location. |

**The 2.7 s figure measures one renderer milestone.** The sidebar still took minutes to finish starting. The extension cancels the renderer watchdog at `renderer_ready`, so a later view-ready event can arrive after the original deadline. File-open observations show activity on the remote filesystem and do not measure bytes received by the Mac.

These are individual observations from one connection. Cache warmth, host load, profile state and latency varied. The everyday profile also had SSH compression and a separate Remote‑SSH connection adjustment. The published tool makes neither change. The results support trying a local asset cache in this failure mode. They do not establish a universal speedup or isolate one root cause for every timeout.

## How it works

1. Compare both installed extension bundles to the pinned SHA-256 and check the complete webview trees. For each file in sorted relative path order, hash its UTF-8 POSIX path, a zero byte and the raw SHA-256 of its contents into a single digest. Both builds contained 18,129 files totaling 775,925,585 bytes.
2. Copy the matching Mac webview into a private versioned directory and verify it again. This avoids fetching the asset bundle from the Linux host.
3. Keep the remote HTML template and extension host. During webview setup, probe one known local asset using VS Code’s file service. Only the full install and check steps hash the entire tree. The runtime probe checks one file’s size.
4. If the SSH host, version, probe and URI mapping match, add the cache to the webview’s permitted roots. Map the static base through VS Code’s client file resource origin. The original remote base remains available when the probe fails.
5. Extend the renderer timer and its logged duration using two byte offsets in the hash-verified build. Leave other deadlines alone. Validate the result with `node --check`, preserve the original and replace the file atomically.

The local resource scheme is an implementation detail. A successful probe cannot guarantee every subsequent file loads. The Mac cache must stay private, complete and trusted.

## What was tested

The working live session used a machine-specific precursor. It selected a Mac cache in the original Remote‑SSH window, reached the ready state and completed a read-only request through the remote extension’s app server. The sidebar was also confirmed visually. The test request was issued programmatically.

The published tool generalizes the host and client paths and adds stricter validation. Its check, install, repeated install and restore paths were exercised on disposable copies of the real build. The restored file matched the original byte for byte. The automated suite uses synthetic files and covers URI selection, fallback, unrelated timeouts and refusal to overwrite unknown files. This is separate from a fresh end-to-end VS Code run of the packaged tool.

## Prior reports

- [Remote‑SSH timeout experiment](https://github.com/openai/codex/issues/56771#issuecomment-6402107690) documented successful starts after extending the watchdog to 120 seconds on other systems.
- [Startup measurements](https://github.com/openai/codex/issues/57026) investigated eager resource loading and repeated scans in an earlier build.
- [OpenAI’s November update](https://github.com/openai/codex/issues/56655#issuecomment-6789168064) addressed an earlier startup problem. [A user compared the preloaded assets](https://github.com/openai/codex/issues/56655#issuecomment-6802206996) before and after that release.

The total number of files in a directory is different from the number requested at startup. The earlier preload counts should not be applied to this December build.
