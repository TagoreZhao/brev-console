# Brev Console

A small desktop app for [Brev](https://brev.nvidia.com) GPU instances. It switches between orgs, creates, starts, stops and deletes instances, copies files to and from them, and opens any instance in **Terminal (SSH)** or **VS Code Remote-SSH** with one click.

The original desktop client is native macOS. On **Windows with Ubuntu/WSL2**, run the [GTK desktop client](wsl/README.md) with `./run-wsl.sh`.

The UI is available in English and Chinese. Switch with the 🌐 button at the bottom of the sidebar or **View → Language**.

> Unofficial personal tool; not affiliated with NVIDIA or Brev.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshot-dark.png">
  <img alt="Brev Console window: org sidebar on the left, instance table with status, GPU, type, price and owner on the right" src="docs/screenshot-light.png">
</picture>

<sub>Screenshot taken in demo mode with made-up orgs and instances.</sub>

[中文说明](#中文说明)

## Why

`brev open <instance> code` has to find the instance first, which takes around 10 s. The CLI also only sees one active org at a time. Brev Console calls the Brev REST API directly with one API key per org, so listing takes under a second and every org is one click away.

## Features

- **Orgs in the sidebar**: each org shows how many of your instances are running. Add an org by pasting its API key (`bak-…`); the org name is detected automatically.
- **Instance table**: status, GPU, machine type, $/hr, owner (mine / shared / others) and ID. Columns are sortable and the table is searchable. A **Mine / All** toggle switches between your own and shared instances and everyone's.
- **New instance** (**+** or ⌘N): pick from every machine type your org can launch, filtered by GPU or CPU and GPU model, searchable and sorted by price. Set the disk size, and optionally have it open in VS Code or Terminal once it's up. The Create button shows the total $/hr, and types that can't be stopped are flagged ⚠️ because they bill until deleted.
- **Start / Stop**: works on single or multiple selections, with a confirmation that shows the GPU and hourly price.
- **Delete** (trash button, right-click, or ⌘⌫): you must type the instance name to confirm, and instances created by someone else are flagged. The app's SSH entry for it is removed once it's gone.
- **Open in VS Code** (double-click a row) or **Terminal**. On a stopped instance it offers *Start & Open*: it starts the instance, waits until SSH answers, then opens it.
- **Upload files**: drag files or folders from Finder onto an instance's row, or use **Upload Files…** (right-click or the ⇅ toolbar button). They go to the instance's home folder (`~/`). On a stopped instance it offers *Start & Upload*.
- **Download files**: **Download Files…** browses the instance's folders. Select one or more files or folders, or type a path, then choose where to save them.
- **Transfer progress**: each transfer shows its progress, speed and time left above the status bar, with a ✕ to cancel. If files with different contents already exist at the destination, it asks whether to **Replace** or **Skip** them before copying anything. Transferring the same files again after a cancel or a dropped connection resumes where it stopped.
- **Auto-refresh**: every 20 s for the current org, and every 5 s while something is deploying, starting, stopping or being deleted.
- **iPhone / iPad app** (in progress): orgs, instances, start/stop and a built-in SSH terminal. See [ios/README.md](ios/README.md).
- **Fallback**: *Open via brev CLI* runs `brev shell/open` with that org's key, without changing the CLI's active org.

<img alt="New Instance sheet: machine types with GPU, VRAM, vCPU, RAM, disk, provider and price; disk size and open-when-ready options; Create button showing $/hr" src="docs/new-instance.png" width="760">

## Install

**Windows (WSL2 + WSLg):** From an Ubuntu terminal in this checkout:

```bash
BREV_CONSOLE_DEMO=1 ./run-wsl.sh   # try the desktop window without credentials
./run-wsl.sh                       # Add Org → paste the org’s Brev API key
```

See [WSL setup, dependencies and editor integration](wsl/README.md). The two launchers are independent; do not run `build.sh` on Windows.

**macOS requirements:** macOS 14+, Apple Silicon, and the Xcode Command Line Tools (`xcode-select --install`). The [brev CLI](https://docs.nvidia.com/brev/) is optional and only used for the fallback.

```bash
git clone https://github.com/<you>/brev-console.git
cd brev-console
./build.sh        # builds and installs ~/Applications/Brev Console.app
```

On first launch, click **Add Org** and paste an org's Brev API key.

## How it works

| What | How |
|---|---|
| List / start / stop | `GET api/organizations/{org}/workspaces`, `PUT api/workspaces/{id}/start\|stop` on `brevapi.us-west-2-prod.control-plane.brev.dev`, with `Authorization: Bearer bak-…` |
| Create / delete | `POST api/organizations/{org}/workspaces` with the same body `brev create` sends (VM mode, 120 GiB disk by default), `DELETE api/workspaces/{id}` |
| Machine types | `POST https://api.brev.dev/devplaneapi.v1.InstanceService/ListOrganizationAvailableInstanceTypes`, the endpoint behind `brev search`. Cached for 10 min. |
| Keys | `~/.config/brev-console/config.json`, mode 600. Never part of this repo. |
| SSH | When you open an instance, it is written as a `Host` entry into `~/.config/brev-console/ssh_config`. That file is `Include`d at the top of `~/.ssh/config` (backed up first to `~/.ssh/config.before-brev-console`), so `ssh <instance-name>` works everywhere. Host and port are kept in sync when an instance restarts. |
| Robust SSH | Generated entries use `IdentityFile ~/.brev/brev.pem`, `IdentityAgent none` and `ControlMaster no`, so a hung ssh-agent or a stale control socket can't make ssh hang. |
| VS Code | `code --new-window --remote ssh-remote+<alias> /home/<user>` |
| File transfer | The `/usr/bin/rsync` that ships with macOS, over the same SSH entry. A dry run first finds the total size and the files that would be replaced. Unfinished files are kept in a hidden `.rsync-partial` folder at the destination until the transfer is resumed. The instance needs `rsync` too (`sudo apt install rsync` if it's missing). |
| Terminal | A one-shot `.command` script opened in Terminal.app, so no Automation permission is needed. |

## Troubleshooting

- **"Open in VS Code" only brings an old window to the front.** VS Code keeps one window per remote folder. If that window's connection is dead, run **Developer: Reload Window** in it, or close it and open again.
- **ssh hangs.** If `ssh-add -l` also hangs, the macOS ssh-agent is stuck: run `killall ssh-agent`. Entries generated by this app don't use the agent.
- **Debug hooks.** `BREV_CONSOLE_SNAPSHOT=/tmp/x.png` saves the app's own window as a PNG after a few seconds, with no screen-recording permission needed. `BREV_CONSOLE_TEST_OPEN="org/instance/vscode|terminal|sshconfig"` opens an instance at launch.
- **Demo mode.** `BREV_CONSOLE_DEMO=1` starts the app with made-up orgs and instances. It makes no network calls and writes no config files. Add `BREV_CONSOLE_LANG=en|zh` and `BREV_CONSOLE_APPEARANCE=light|dark` to pick the language and theme, which is how the screenshots above were made. `BREV_CONSOLE_DEMO_SHEET=new|delete|download|transfers` opens the New Instance, Delete or Download sheet, or shows sample transfers, at launch.
- **Live test hooks** (these create and delete a real instance and cost money): `BREV_CONSOLE_TEST_CREATE="org|name|type|diskGiB"`, `BREV_CONSOLE_TEST_DELETE="org|name"` (waits until it's RUNNING, checks SSH, then deletes; only your own instances), `BREV_CONSOLE_WATCH=name` and `BREV_CONSOLE_DEBUG_LOG=/path` to log each status change.
- **File transfer test hooks**: `BREV_CONSOLE_TEST_UPLOAD="org|name|/local/path"` and `BREV_CONSOLE_TEST_DOWNLOAD="org|name|/remote/path|/local/folder"` run one transfer after the org loads, if the instance is running. Set `BREV_CONSOLE_DEBUG_LOG=/path` to log the progress.
- **UI stress test** (read-only): `BREV_CONSOLE_TEST_TOGGLE_ALL=n` flips Mine/All n times after loading. Add `BREV_CONSOLE_TEST_SCROLL=1`, `BREV_CONSOLE_TEST_ANIMATE=1`, `BREV_CONSOLE_TEST_SELECT='*'`, `BREV_CONSOLE_TEST_SORT=name|owner|price|gpu` or `BREV_CONSOLE_TEST_STAY=seconds` to vary it.

---

## 中文说明

一个原生 macOS 小应用，用来管理 Brev 实例：切换 org、启动/停止实例、上传/下载文件、一键用终端（SSH）或 VS Code 打开。界面支持中文和英文（侧边栏底部 🌐 或菜单「显示 → 语言」切换）。

- **Windows / WSL2**：在带 WSLg 的 Ubuntu 终端中运行 `./run-wsl.sh`，点击「添加 Org」粘贴 Brev API key。使用 `BREV_CONSOLE_DEMO=1 ./run-wsl.sh` 可离线试用。[WSL 说明](wsl/README.md)。
- **macOS 安装**：需要 macOS 14+ 和 Xcode Command Line Tools。`./build.sh` 会构建并安装到 `~/Applications/Brev Console.app`，首次打开点「添加 Org」粘贴该 org 的 API key（`bak-…`）。
- **切换 org**：左侧边栏点选；右键可「设为 brev CLI 当前 org」/「移除」。
- **我的 / 全部**：「我的」= 自己创建的 + 共享给我的。
- **新建实例**：工具栏 **+** 或 ⌘N。列出这个 org 能开的所有机型，可按 GPU/CPU、GPU 型号筛选和搜索，按价格排序；可设磁盘大小，以及就绪后自动用 VS Code / 终端打开。创建按钮上显示总价（$/小时）；不能停止的机型会标 ⚠️（删除前一直计费）。
- **启动 / 停止**：选中（可多选）后点工具栏 ▶ / ■，或右键；都会先确认，并显示 GPU 和每小时价格。
- **删除**：工具栏垃圾桶、右键或 ⌘⌫。必须输入实例名才能确认；别人创建的实例会特别提示。删除完成后会清掉对应的 SSH 条目。
- **打开**：双击行或点 `</>` 用 VS Code 打开，点终端图标用 Terminal SSH。实例没在运行时会问是否「启动并打开」。
- **上传文件**：把文件或文件夹从 Finder 拖到某个实例的那一行，或用「上传文件…」（右键，或工具栏 ⇅）。文件放进实例的主目录（`~/`）。实例已停止时会问是否「启动并上传」。
- **下载文件**：「下载文件…」可以浏览实例上的文件夹，选一个或多个文件/文件夹（也可以直接输入路径），再选保存位置。
- **传输进度**：状态栏上方显示每个传输的进度、速度和剩余时间，点 ✕ 取消。目标位置已有同名但内容不同的文件时，会先问「替换」还是「跳过」。取消或断线后，再传一次同样的文件会从断点继续。没传完的文件放在目标位置的隐藏文件夹 `.rsync-partial` 里。用的是 macOS 自带的 rsync，实例上也要有 rsync（没有就运行 `sudo apt install rsync`）。
- **原理**：直接调用 Brev REST API（每个 org 用自己的 key），不需要 `brev set`。打开实例时写入 `~/.config/brev-console/ssh_config`，并在 `~/.ssh/config` 顶部 `Include` 它（修改前会备份）。
- **iPhone / iPad 版**（开发中）：看实例、启动/停止、内置 SSH 终端。见 [ios/README.md](ios/README.md)。
- **API key** 保存在 `~/.config/brev-console/config.json`（权限 600），不在仓库里。
- **排错**：点 VS Code 只是切到一个旧窗口时，在那个窗口里执行 `Developer: Reload Window`。ssh 卡住且 `ssh-add -l` 也卡住时，运行 `killall ssh-agent`。
