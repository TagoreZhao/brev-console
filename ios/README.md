# Brev Console for iPhone and iPad

A SwiftUI companion to the Mac app:

- **Orgs and instances**: one API key per org, same as the Mac app. Each org shows how many of your instances are running; the instance list has a **Mine / All** toggle, pull to refresh, and refreshes itself every 20 s (every 5 s while something is starting or stopping).
- **Start / Stop**: swipe a row, long-press it, or use the instance screen. Both ask first and show the hourly price.
- **SSH terminal**: built in, no other app needed. Full xterm-256color terminal ([SwiftTerm](https://github.com/migueldeicaza/SwiftTerm)) with a key bar for Esc, Ctrl, Tab and arrows; it resizes with rotation and the keyboard. Press Return on a closed session to reconnect.
- **English / 中文**, following the system language or chosen in Settings.

## Build and install

1. **Xcode 26** from the App Store. Open it once so it finishes installing components.
2. Build the SSH library (about 2 minutes). This downloads the official OpenSSL 3.5.10 and libssh2 1.11.1 source tarballs, checks their pinned SHA-256 sums, and builds `ios/CSSH/CSSH.xcframework`:
   ```bash
   ios/scripts/build-cssh.sh
   ```
3. Open `ios/BrevConsole.xcodeproj`. Xcode fetches SwiftTerm, then asks whether to trust its build plugin (it generates a version file): choose **Trust & Enable**.
4. Run it in a simulator, or on your iPhone:
   - Target **BrevConsole** → **Signing & Capabilities** → **Team**: your Apple ID ("Personal Team" is free). If Xcode says the bundle ID is taken, change `local.brev-console.ios` to something unique.
   - On the iPhone: **Settings → Privacy & Security → Developer Mode** on, and the first time, **Settings → General → VPN & Device Management** → trust your developer certificate.
   - With a free Personal Team the app stops opening after 7 days; run it from Xcode again to renew.
5. In the app, tap **+** and paste an org's API key (`bak-…`). Copy it on your Mac and paste on the phone with Universal Clipboard.

## How it works

| | |
|---|---|
| API | The same Brev REST endpoints as the Mac app, called with each org's API key. |
| SSH key | Fetched once from `GET api/me/keys` (the key `brev login` saves as `~/.brev/brev.pem`) and kept in the iOS Keychain, readable only on this device. Settings → *Forget Saved SSH Key* removes it. |
| SSH | [libssh2](https://libssh2.org) with OpenSSL, connecting straight to the instance's `sshUser@dns:sshPort`. Like Brev's own SSH config, host keys aren't checked (`StrictHostKeyChecking no`). |
| Storage | API keys are in the Keychain (`kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`), not in files or iCloud. |

**Limits**

- iOS suspends apps in the background, so a session survives about 30 s after you switch away. Run long jobs in `tmux` or `screen`.
- Instances that are only reachable through a Cloudflare tunnel (`sshProxyHostname`) need `cloudflared`, which can't run on iOS. The app says so instead of trying.
- No create/delete or file transfer yet.

## Testing the SSH code on a Mac

`ios/sshtest` compiles the app's `SSHSession.swift` and `BrevCore.swift` for macOS and checks them against a running instance. It reads the API key from the Mac app's config and runs only read-only commands: `stty size`, `hostname`, `nproc`, `echo` and `seq`. It checks login, PTY size and resize, UTF-8, round-trip time, bulk output and a clean exit.

```bash
ios/scripts/sshtest.sh <org> <instance>
```

`ios/scripts/build-cssh.sh macos` builds only the macOS slice, which is all this test needs and doesn't require Xcode.

---

## 中文说明

- **功能**：多 org（每个 org 一个 API key）、实例列表（我的/全部、下拉刷新、自动刷新）、启动/停止（先确认并显示价格）、内置 SSH 终端（SwiftTerm，带 Esc/Ctrl/Tab/方向键栏，跟随旋转和键盘调整大小）。
- **构建**：装 Xcode 26 → 运行 `ios/scripts/build-cssh.sh`（从官方源码编译 OpenSSL + libssh2，校验 SHA-256）→ 打开 `ios/BrevConsole.xcodeproj`，SwiftTerm 的构建插件选「Trust & Enable」→ 在 Signing & Capabilities 里选你的 Apple ID（免费 Personal Team）→ 运行到 iPhone。iPhone 上要打开「开发者模式」，第一次还要在「VPN 与设备管理」里信任证书；免费账号签的 app 7 天后需要从 Xcode 重新安装。
- **使用**：点 **+** 粘贴 org 的 API key（在 Mac 上复制，用通用剪贴板粘贴）。
- **SSH 密钥**：第一次连接时用 API key 从 Brev 的 `api/me/keys` 取（和 `brev login` 存成 `~/.brev/brev.pem` 的是同一把），存在本机钥匙串里。
- **限制**：iOS 会挂起后台 app，切走约 30 秒后连接会断，长任务请用 `tmux`；只能走 Cloudflare 隧道的实例不支持；暂时没有新建/删除和文件传输。
