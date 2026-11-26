# 各平台 SSH 差异

主流程见 [../SKILL.md](../SKILL.md)。标注「实测」的内容在 Debian 13 服务器、root 过的 Android Termux、Windows 11（默认 shell 为 pwsh 7）上验证过；其余来自官方文档或常见做法，使用前先用 `sshops probe` 确认实际环境。

## Windows 远端（OpenSSH Server）

### 开启服务端（在 Windows 上用管理员 PowerShell 执行）

```powershell
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
Start-Service sshd
Set-Service -Name sshd -StartupType Automatic
Get-NetFirewallRule -Name *OpenSSH* | Select-Object Name, Enabled   # 安装时一般会自动建 22 端口规则
```

### 默认 shell

默认是 `cmd.exe`。改成 PowerShell（影响所有 SSH 用户，执行前先确认）：

```powershell
New-ItemProperty -Path "HKLM:\SOFTWARE\OpenSSH" -Name DefaultShell `
  -Value "C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe" -PropertyType String -Force
```

`probe` 的 `remote.shell` 和 `remote.default_shell` 能看到当前设置。cmd 下 `run` 发的命令按 cmd 语法解析；`run --script x.ps1` 总是交给 PowerShell，和默认 shell 无关。

### 公钥放哪

- **普通用户**：`C:\Users\<用户>\.ssh\authorized_keys`。
- **管理员组用户**：OpenSSH 默认改读 `C:\ProgramData\ssh\administrators_authorized_keys`，而且这个文件只能允许 Administrators 和 SYSTEM 访问，权限不对会静默拒绝公钥。

微软文档给的写法（在**本机 PowerShell** 里执行，会提示输入一次远端密码；未在本技能中实测）：

```powershell
$authorizedKey = Get-Content -Path $env:USERPROFILE\.ssh\id_ed25519.pub
# 管理员用户
$remotePowershell = "powershell Add-Content -Force -Path $env:ProgramData\ssh\administrators_authorized_keys -Value '''$authorizedKey''';icacls.exe ""$env:ProgramData\ssh\administrators_authorized_keys"" /inheritance:r /grant ""Administrators:F"" /grant ""SYSTEM:F"""
ssh 用户名@主机 $remotePowershell
```

普通用户把路径换成 `C:\Users\<用户>\.ssh\authorized_keys`（先建 `.ssh` 目录），不需要 icacls 那段。

### 路径与传输

- scp：`scp a.txt HOST:C:/Users/me/Desktop/`（实测）；sftp 里路径要写 `/C:/Users/me`，不加前导 `/` 会被拼到家目录后面（实测，脚本已自动处理）。
- 没有 rsync。Windows 10 1803 起自带 `C:\Windows\System32\tar.exe`（bsdtar），可以解 tar.gz：`tar -xzf 包.tar.gz -C 目标目录`。
- 远端常用命令：`Get-Service`、`Restart-Service 名字`、`Get-Process`、`Get-NetTCPConnection -State Listen`、`Get-WinEvent -LogName System -MaxEvents 50`、`Get-PSDrive C`。

### 中文乱码

远端控制台默认按 GBK（代码页 936）输出。`probe` 和 `run --script` 已自动切到 UTF-8；`run` 直接发的命令是原样透传，中文会乱码（实测）。处理办法：

- 默认 shell 是 PowerShell / pwsh：命令前加 `[Console]::OutputEncoding=[Text.Encoding]::UTF8;`（实测有效）。
- 默认 shell 是 cmd：命令前加 `chcp 65001 >nul &`。
- 输出较多或较复杂时直接写成 `.ps1` 用 `run --script`。

### 连接时的 post-quantum 警告

本机 OpenSSH 10+ 连接 Windows 自带的旧版 sshd 时会打印 `** WARNING: connection is not using a post-quantum key exchange algorithm`（实测）。这只是提醒服务端版本旧，不影响执行结果，汇报时忽略即可。

## Windows 本机（作为客户端）

- `ssh` 可能是 Git for Windows 自带的（`C:\Program Files\Git\usr\bin`），也可能是系统的（`C:\Windows\System32\OpenSSH`），都读 `~/.ssh/config`。`probe` 的 `local.tools` 显示实际用的是哪个。
- **Git Bash 路径改写**（实测）：Git Bash 调用 Windows 程序时会把 `/tmp/x` 这类参数改成 `C:/Users/.../Temp/x`。传远端绝对路径前 `export MSYS_NO_PATHCONV=1`。
- **System32 的 tar.exe 会把中文文件名解成乱码**（实测：bsdtar 按 GBK 解读 UTF-8 文件名）。脚本按 PATH 查找 tar；从 Git Bash 运行时用的是 GNU tar，中文正常。
- PowerShell 5.1 的管道会把二进制数据当文本重新编码，`tar ... | ssh ...` 这类管道不要在 PowerShell 5.1 里手写，交给脚本或在 Git Bash 里执行。
- `ControlMaster` 连接复用在 Windows 客户端上不可用，`~/.ssh/config` 里不要对所有主机打开。
- 没有 rsync：MSYS2 `pacman -S rsync`，或在 WSL 里运行。

## Android Termux

### 开启服务端（在手机 Termux 里执行）

```bash
pkg install openssh
passwd          # 设置登录密码
sshd            # 默认监听 8022
whoami          # 显示 u0_aXXX，Termux 的 sshd 实际不校验用户名
```

客户端：`ssh -p 8022 u0_aXXX@手机IP`，建议用 `sshops alias phone 手机IP -p 8022 --install-key` 配好免密。开机自启用 Termux:Boot 插件。

### 注意事项

- 家目录是 `/data/data/com.termux/files/home`，软件装在 `$PREFIX`（`/data/data/com.termux/files/usr`）。
- `/tmp` 一般不可写，用 `$TMPDIR` 或家目录（实测：root 运行的设备上 `TMPDIR=/data/local/tmp`）。
- 访问手机共享存储（相册、下载目录）要先在手机上执行 `termux-setup-storage` 并授权，之后路径是 `~/storage/shared`（即 `/sdcard`）。
- 没有 sudo。root 过的设备可以 `su -c '命令'`，或者 sshd 本身就以 root 运行（`probe` 的 `is_root=1`）。**此时写进 Termux 家目录的文件属主是 root，Termux App 自己改不了**，传完需要时 `chown -R $(stat -c %u:%g ~) 目标` 还原属主。
- 息屏或省电策略可能杀掉 sshd：长任务前在手机上执行 `termux-wake-lock`，并把 Termux 加入电池优化白名单。
- Wi-Fi 下偶发丢包、连接超时比服务器多（实测），脚本已带 `ConnectionAttempts=3`；仍然失败就重试一次。
- 装工具：`pkg install rsync tar python`。

## OpenWrt 路由器（dropbear）

- 默认 SSH 服务是 dropbear，**没有 SFTP 子系统**。OpenSSH 9.0+ 客户端的 scp 默认走 SFTP，会报 `subsystem request failed` 之类的错误，要加 `scp -O`（脚本 auto 模式自动处理）。也可以 `opkg update && opkg install openssh-sftp-server`。
- root 的公钥放 `/etc/dropbear/authorized_keys`（`alias --install-key` 会自动识别）。
- shell 是 busybox ash，很多 GNU 参数（如 `find -printf`、`sed -z`、`grep -P`）不可用。
- `/tmp` 是内存盘，重启就没；闪存很小，写入前看 `df -h /overlay`。
- 服务：`/etc/init.d/<服务> restart`；日志：`logread -f`；配置：`uci show` / `uci set ...; uci commit`。
- 改防火墙或网络配置可能直接断线。先确认有回滚办法（比如 `sleep 120 && reboot &` 兜底，确认无误后再 `kill` 掉），再执行。

## macOS

- 开启：系统设置 → 通用 → 共享 → 远程登录。
- 默认 shell 是 zsh，`run` 发的命令可以用 POSIX 语法。
- 自带 rsync 是 2.6.9 或 openrsync，部分新参数不支持，需要时 `brew install rsync`。
- 服务：`launchctl list`、`sudo launchctl kickstart -k system/<label>`；日志：`log show --last 1h`。

## 其他嵌入式设备（NAS、BusyBox 系统）

和 OpenWrt 类似：工具少、空间小、可能没有 SFTP。先 `probe`，按 `transfer` 字段选择方式；什么都没有时，tar 流只需要远端有 `tar` 和 `sh`。
