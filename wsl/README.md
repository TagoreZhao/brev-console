# Brev Console for Windows / WSL2

Open an Ubuntu terminal in the checkout. To see the desktop UI without connecting an account, run:

```sh
BREV_CONSOLE_DEMO=1 ./run-wsl.sh
```

To preview a particular demo state, also set `BREV_CONSOLE_DEMO_SHEET=new|delete|download|transfers` (pick one value). `BREV_CONSOLE_LANG=en` or `zh` switches the demo language.

Close the demo window and run `./run-wsl.sh` to use Brev. Click **+ Add Org** and paste the organization's Brev API key (`bak-…`). Add Org detects the organization; no CLI login is required to manage instances. The app uses the existing desktop API and confirmations, without a separate management mode. As on Mac, **Mine / Shared** is relative to the identity represented by the key, not your Windows login.

## Requirements

- Windows x64, Ubuntu 24.04 on WSL2 with **WSLg** and Windows interoperability enabled. Run from your normal Ubuntu terminal; a headless SSH shell without a WSLg display cannot show the window.
- The launcher uses `/usr/bin/python3`, GTK 3 and PyGObject, not Conda or pip. If missing: `sudo apt install python3-gi gir1.2-gtk-3.0 openssh-client rsync`.
- For **Terminal**, install Windows Terminal (`wt.exe` on the WSL PATH). For **VS Code**, install Windows VS Code with its `bin` directory on PATH and Microsoft's **Remote - SSH** extension in Windows. The SSH launcher uses the Windows .NET Framework 4.x compiler under `Microsoft.NET/Framework64` on the first editor launch. No separate build step is needed.
- SSH and transfers use `~/.brev/brev.pem` in WSL. An org API key by itself does not authorize an arbitrary local SSH identity. Use your authorized Brev SSH setup in this distro. Proxied instances also need `~/.brev/cloudflared`. The **Open via brev CLI** fallback needs the WSL `brev` executable; only the explicit **Set as brev CLI Active Org** action runs `brev set`.

## Desktop behavior

- Search/sort the table, toggle **All**, or right-click an instance for copy, launch, transfer and lifecycle actions. Right-click an org to refresh, reorder, remove, or switch the CLI. Language is selectable below the sidebar. `Ctrl+N` creates, `Ctrl+R` refreshes, `Ctrl+F` searches, and `Ctrl+Backspace` opens the delete confirmation.
- Start and stop support multiple selections. Delete requires the instance name for one instance or `delete N` for a batch. Create shows machine and disk cost and flags machines that bill until deleted. Open/upload on a stopped instance offers to start it and waits for SSH.
- Upload to the instance's home directory by dropping local file URIs on its row or using the file chooser (**Choose folders…** for directories). Access Windows files via `/mnt/c` in the chooser; cross-application drag-and-drop depends on the WSLg drag source. Downloads support remote browsing, typed paths and multiple selection. Both ends need rsync. Changed destination files prompt for **Replace / Skip**, and retrying an interrupted copy reuses `.rsync-partial`.

## Local files and SSH integration

- The org list and keys live in `~/.config/brev-console/config.json` (mode `0600`). No API key goes into Windows settings, generated shell scripts or command-line arguments.
- On first direct SSH use, the app prepends an Include for its generated `ssh_config` to `~/.ssh/config`, backing up an existing config to `~/.ssh/config.before-brev-console`. Direct and Cloudflare entries follow the instance across address/port changes. WSL OpenSSH remembers new host keys and refuses unexpected changes; verify a replacement host's identity before updating its known-host entry.
- VS Code opens `vscode-remote://ssh-remote+<alias>/home/<user>` in a separate **Brev Console user-data directory** under `%LOCALAPPDATA%\BrevConsole\<distro>\Code`. Its adjacent `ssh.exe` and `scp.exe` adapters run WSL OpenSSH in the originating distro. Normal Windows VS Code settings and SSH config are untouched; **the private key stays in WSL**. A successful editor session shows `SSH: <alias>` in the status bar, not `WSL: Ubuntu`.

## Tests

From the `wsl/` directory:

```sh
/usr/bin/python3 -B -m unittest discover -s tests -v
```

Tests use mock API responses, temp homes and real rsync processes. GTK tests open and close demo windows if a display is available. Optional loopback verification (requires `python3-asyncssh`, test-only):

```sh
BREV_TEST_LOOPBACK=1 BREV_TEST_WINDOWS=1 /usr/bin/python3 -B -m unittest discover -s tests -p test_loopback.py -v
```

Also set `BREV_TEST_TERMINAL=1` to briefly launch Windows Terminal and verify its SSH command reaches the same fixture.

The optional test uses an ephemeral loopback SSH server, temporary keys, and an auto-cleaned Windows temp directory. It checks that the compiled Windows adapter reaches the SSH peer, not a local WSL shell. To smoke-test a real account yourself, select an **already-running** instance, open Terminal and run `hostname`, then double-click its row and check the VS Code remote indicator. Testing does not require creating or starting a billable instance.
