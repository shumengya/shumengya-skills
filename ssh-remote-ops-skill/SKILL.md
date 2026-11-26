---
name: ssh-remote-ops-skill
description: 通过 SSH 操作任何开了 SSH 服务的远程设备：Linux 服务器、macOS、Windows（OpenSSH Server）、Android Termux、OpenWrt 路由器（dropbear）、NAS 等。覆盖探测远端系统与可用工具、执行远程命令和脚本、上传下载文件（rsync 增量 / tar.gz 流 / scp / sftp 自动选择）、配置 SSH 别名与免密登录、隧道/端口转发/跳板机、连接排障。用户提到 ssh、scp、sftp、rsync、远程服务器、IP:端口、连上某台机器、在服务器/手机/路由器上执行命令、传文件到服务器、从服务器下载、部署、ssh 别名、免密登录、ssh-copy-id、Termux、端口转发、跳板机、堡垒机时使用。
---

# SSH 远程操作

## 辅助脚本

`scripts/sshops.py`：只依赖 Python 3.8+ 标准库，调用本机的 `ssh` / `scp` / `sftp`（有 `rsync`、`tar` 时会用上）。下文 `sshops` 指 `python -X utf8 <本技能目录>/scripts/sshops.py`。

| 子命令 | 用途 |
|---|---|
| `probe HOST` | 探测两端系统、默认 shell、传输工具、SFTP 是否可用，输出 JSON 和中文建议 |
| `run HOST -- '命令'` | 执行远程命令，退出码透传；`--script x.sh` / `x.ps1` 把本地脚本经 stdin 交给远端执行 |
| `push HOST 本地路径 远端目录` | 上传，`--mode auto`（默认）自动选 rsync / tar / scp / sftp |
| `pull HOST 远端路径 本地目录` | 下载，参数同 push |
| `alias 名字 IP或域名` | 写 `~/.ssh/config` 别名（自动备份为 `config.bak`），`--install-key` 安装公钥 |

`HOST` 可以是 `~/.ssh/config` 里的别名或 `user@host`。`-p/-u/-i` 只在显式传入时覆盖 config 的设置。

**Windows 本机用 Git Bash 时**：远端路径写 `/tmp/x` 这种绝对路径前先 `export MSYS_NO_PATHCONV=1`，否则 Git Bash 会把它改写成 `C:/Users/.../Temp/x` 再传给 Python，文件会落到远端一个叫 `C:` 的目录里。

## 第一步：探测

每台主机在本次会话里第一次操作前先跑：

```bash
sshops probe HOST
```

看这几个字段再决定后续做法：

- `remote.kind` / `remote.shell`：`posix`，或 Windows 的 `cmd` / `powershell`，决定命令该用什么语法。
- `remote.platform`：`linux` / `macos` / `termux` / `openwrt` / ...，平台差异见 [references/platforms.md](references/platforms.md)。
- `transfer`：`rsync`、`tar_stream`、`sftp`、`scp` 哪些可用，`scp_legacy_flag` 表示 scp 需要加 `-O`。
- `hints`：按两端实际情况生成的提示（缺什么工具、怎么装、平台注意事项、剩余空间），照着执行。
- `remote.is_root` / `sudo_nopass` / `free_kb` / `tmp`：权限、空间和临时目录。

## 连接约定

- 脚本默认 `BatchMode=yes`：需要密码、二次验证或确认主机指纹时会立即失败，不会卡住。遇到这种情况，让用户在终端执行 `! ssh HOST` 完成交互，或用 `alias --install-key` 配好免密。
- `--accept-new` 自动接受首次连接的主机指纹，只对用户确认过的主机使用。主机指纹**变更**的警告当作安全问题处理，不要自动删 known_hosts。
- 不在命令行、脚本或聊天里写明文密码。
- 脚本自带 `ConnectionAttempts=3`，偶发丢包的 Wi-Fi 设备（手机、平板）也能连上。

## 执行命令

```bash
sshops run HOST -- 'df -h; free -h'                  # 整条远程命令用一个单引号参数
sshops run HOST --sudo -- 'systemctl restart nginx'  # sudo -n：需要密码时立即失败
sshops run HOST --script ./check.sh -- arg1 arg2     # 多行脚本走 stdin，避免引号嵌套
sshops run HOST --script ./check.ps1                 # Windows 远端：交给 PowerShell 执行
```

- 命令按**远端默认 shell** 解析：POSIX 用 sh 语法；Windows 默认是 cmd，PowerShell 语句要用 `--script x.ps1`。
- 超过一行、带循环或多层引号的命令一律写成脚本用 `--script`，不要硬拼转义。
- `--sudo` 需要远端 root 或免密 sudo（probe 的 `sudo_nopass`）。需要输入 sudo 密码时，让用户执行 `! sshops run HOST --tty --interactive --sudo -- '命令'`。
- 耗时长的任务不要挂在 SSH 会话上：用 `nohup 命令 > log 2>&1 &`、`systemd-run` 或 tmux，之后再查日志。Termux 设备先在手机上执行 `termux-wake-lock`。

## 文件传输

**目标参数一律是目录**：源文件或源目录放进目标目录下，保留原名（`push HOST ./dist /srv/app` 得到 `/srv/app/dist/...`）。目标目录不存在时自动创建。四种模式结果一致。

| 情况 | 用什么 | 说明 |
|---|---|---|
| 两端都有 rsync，远端不是 Windows | `rsync` | 增量、断点续传、`--delete` 镜像；auto 优先选它 |
| 目录、文件多，没有 rsync | `tar` | tar.gz 流一次传完，比 scp -r 逐个文件快得多；`--exclude` 排除 node_modules、.git |
| 单个文件，或已压缩的大文件（zip、视频） | `scp` | 已压缩文件不必再打包 |
| 大文件、链路不稳 | `rsync`（自带 `--partial`）或 `--mode sftp --resume` | 断了重跑同一命令会续传 |
| 远端没有 SFTP（OpenWrt dropbear 常见） | `scp -O` | auto 检测到会自动加；也可 `--legacy-scp` |
| 远端是 Windows | `scp` / `sftp` | 没有 rsync，不支持 tar 流。文件很多时在本机打 tar.gz，scp 过去，再 `run HOST -- 'tar -xzf 包 -C 目录'` |

传输前后：

1. **先 probe**：确认两端工具，`free_kb` 够不够放。
2. **会不会覆盖**：scp / sftp / tar 都会静默覆盖同名文件。目标目录已有内容时先 `run HOST -- 'ls -la 目录'`，要覆盖就先告诉用户。
3. **`--delete` 必须先预演**：`push ... --mode rsync --delete --dry-run` 会真实连接并列出将要删除的文件，用户确认后再去掉 `--dry-run`。
4. **传完核对**：比较文件数和总大小。POSIX 用 `find 目录 -type f | wc -l; du -sk 目录`，Windows 用 `Get-ChildItem 目录 -Recurse -File | Measure-Object Length -Sum`。
5. 其他模式的 `--dry-run` 只打印将要执行的命令，不连接远端。

缺工具时按 probe 的 `hints` 安装。Windows 本机没有 rsync（Git for Windows 不带），可以装 MSYS2 rsync 或在 WSL 里执行。

## 写操作安全

- 顺序：只读检查 → 修改 → 验证。
- 删除、覆盖、重启、关机、改防火墙、改 sshd 配置前，先把完整命令给用户看并取得确认。
- **别把自己锁在外面**：改 sshd 或防火墙时保持当前会话不断开，改完先 `sshd -t` 校验，另开一个连接确认能登录再关旧会话；防火墙先放行 SSH 端口再收紧。
- 递归删除远端目录前先 `ls` / `find` 确认目标就是自己要删的内容，路径写绝对路径。

## 别名与免密登录

```bash
sshops alias myserver 203.0.113.10 -u root -p 22 --dry-run       # 先看将写入什么
sshops alias phone 192.168.1.50 -p 8022                          # Termux
sshops alias inner 10.0.0.5 -u ubuntu --jump bastion             # 经跳板机
sshops alias myserver 203.0.113.10 -u root --install-key         # 写别名并安装公钥
```

- 私钥默认 `~/.ssh/id_ed25519`，不存在时自动生成。
- 同名 `Host` 段会被替换；如果那一行还写了别的主机名，脚本拒绝修改并提示手动处理。
- `--install-key` 要输入一次远端密码，**必须由用户在自己的终端执行**（`! sshops alias ... --install-key`）。它只支持 POSIX 远端，会自动识别 OpenWrt dropbear 的 `/etc/dropbear/authorized_keys`。Windows 远端按 [references/platforms.md](references/platforms.md) 手动安装。

## 平台差异速查

| 平台 | 默认 shell | 提权 | 临时目录 | 装软件 | 要点 |
|---|---|---|---|---|---|
| Linux | bash / sh | `sudo` | `/tmp` | apt / dnf / apk / pacman | systemd、journalctl |
| macOS | zsh | `sudo` | `/tmp` | brew | 自带 rsync 很旧 |
| Windows | cmd（可改 PowerShell） | 管理员账户登录 | `%TEMP%` | winget / scoop | 无 rsync；scp 路径写 `HOST:C:/Users/名字/x` |
| Termux | bash | 无（root 设备可 `su`） | `$TMPDIR`（`/tmp` 不可写） | `pkg` | 默认端口 8022；共享存储 `~/storage/shared` |
| OpenWrt | busybox ash | 已是 root | `/tmp`（内存盘） | `opkg` | dropbear 无 SFTP；闪存空间小 |

细节、安装 SSH 服务端、Windows 公钥配置见 [references/platforms.md](references/platforms.md)。

## 隧道与跳板

```bash
ssh -N -L 13306:127.0.0.1:3306 HOST     # 本地 13306 → 远端 MySQL
ssh -N -R 18080:127.0.0.1:8080 HOST     # 远端 18080 → 本机 8080
ssh -N -D 1080 HOST                     # 本地 SOCKS5 代理
ssh -J bastion user@10.0.0.5            # 经跳板机
```

隧道会一直占着终端，让用户自己在终端里开，或在后台运行并告知如何关闭。连接复用、主机指纹、排障表、Linux 常用运维命令见 [references/ssh-playbook.md](references/ssh-playbook.md)。
