#!/usr/bin/env python3
"""ssh-remote-ops-skill 辅助脚本：只依赖 Python 3.8+ 标准库和本机 OpenSSH 客户端（ssh/scp/sftp，可选 rsync/tar）。

子命令：
  probe HOST                 探测本机与远端的系统、shell、传输工具，输出 JSON 和传输建议
  run   HOST -- CMD          执行远程命令；--script FILE 把本地脚本经 stdin 交给远端执行
  push  HOST LOCAL REMOTE    上传；--mode auto|rsync|tar|scp|sftp
  pull  HOST REMOTE LOCAL    下载；参数同 push
  alias NAME HOSTNAME        写入 ~/.ssh/config 别名，可选 --install-key 安装公钥

HOST 可以是 ~/.ssh/config 里的别名，也可以是 user@host。
"""
import argparse
import json
import os
import platform
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    # Windows 控制台默认 GBK，打印中文提示时不让编码错误中断脚本
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")

# 远端是 Windows 时统一交给 PowerShell：脚本走 stdin，避开 cmd/PowerShell 两层引号转义；
# 整体编译成 scriptblock 再执行，因为 -Command - 逐行读取时多行语句块后面的内容会被吞掉
PS_STDIN = ('powershell -NoProfile -NonInteractive -Command '
            '"[Console]::InputEncoding=[Text.Encoding]::UTF8; [Console]::OutputEncoding=[Text.Encoding]::UTF8; '
            '& ([scriptblock]::Create([Console]::In.ReadToEnd()))"')

POSIX_PROBE = r'''
echo "os=$(uname -s 2>/dev/null)"
echo "os_kernel=$(uname -o 2>/dev/null)"
echo "arch=$(uname -m 2>/dev/null)"
echo "user=$(id -un 2>/dev/null || whoami 2>/dev/null)"
echo "home=$HOME"
echo "login_shell=$SHELL"
echo "tmp=${TMPDIR:-/tmp}"
if [ -r /etc/os-release ]; then echo "distro=$(sed -n 's/^PRETTY_NAME=//p' /etc/os-release | tr -d '"')"; fi
if [ "$(uname -s)" = Darwin ]; then echo "distro=macOS $(sw_vers -productVersion 2>/dev/null)"; fi
[ -f /etc/openwrt_release ] && echo "openwrt=1"
case "$PREFIX" in *com.termux*) echo "termux=1" ;; esac
for t in rsync tar gzip zstd scp python3 python sudo systemctl docker apt dnf yum apk opkg pacman brew pkg; do
  p=$(command -v "$t" 2>/dev/null) && echo "tool.$t=$p"
done
command -v rsync >/dev/null 2>&1 && echo "rsync_version=$(rsync --version 2>&1 | head -n 1)"
command -v tar >/dev/null 2>&1 && echo "tar_version=$(tar --version 2>&1 | head -n 1)"
[ "$(id -u 2>/dev/null)" = 0 ] && echo "is_root=1"
command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null && echo "sudo_nopass=1"
echo "free_kb=$(df -Pk "$HOME" 2>/dev/null | awk 'NR==2{print $4}')"
'''

WIN_PROBE = r'''
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
"os=Windows"
"distro=" + (Get-CimInstance Win32_OperatingSystem).Caption + " " + [Environment]::OSVersion.Version
"arch=" + $env:PROCESSOR_ARCHITECTURE
"user=" + $env:USERNAME
"home=" + $HOME
"tmp=" + $env:TEMP
"ps_version=" + $PSVersionTable.PSVersion
foreach ($t in 'rsync','tar','scp','sftp','python','python3','git','wsl','winget','scoop','choco') {
  $c = Get-Command $t -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($c) { "tool.$t=" + $c.Source }
}
$p = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if ($p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { "is_admin=1" }
$d = Get-PSDrive -Name $HOME.Substring(0,1) -ErrorAction SilentlyContinue
if ($d) { "free_kb=" + [math]::Floor($d.Free / 1KB) }
"default_shell=" + (Get-ItemProperty 'HKLM:\SOFTWARE\OpenSSH' -ErrorAction SilentlyContinue).DefaultShell
'''

LOCAL_TOOLS = ("ssh", "scp", "sftp", "rsync", "tar", "ssh-keygen", "ssh-copy-id")


def die(msg, code=2):
    print(f"错误：{msg}", file=sys.stderr)
    sys.exit(code)


def show(cmd):
    return " ".join(shlex.quote(str(c)) for c in cmd)


def resolve(cmd):
    # Windows 的 CreateProcess 会先找 System32 再找 PATH：裸写 "tar" 会拿到 System32\tar.exe（bsdtar），
    # 它把 UTF-8 文件名按 GBK 解码导致中文乱码。统一按 PATH 解析，和 probe 报告的路径保持一致
    exe = shutil.which(cmd[0])
    if not exe:
        die(f"本机没有 {cmd[0]}，先运行 probe 查看可用的传输方式", 1)
    return [exe, *cmd[1:]]


def decode(data):
    # Windows 远端没切 UTF-8 时输出是 GBK
    for enc in ("utf-8", "gbk"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", "replace")


def conn_opts(a, scp_style=False, compress=None):
    """ssh/scp/sftp 共用的连接参数。端口、用户只在显式指定时传，避免覆盖 ~/.ssh/config 里的设置"""
    o = []
    if a.port:
        o += ["-P" if scp_style else "-p", str(a.port)]
    if a.user:
        o += ["-o", f"User={a.user}"]
    if a.key:
        o += ["-i", os.path.expanduser(a.key), "-o", "IdentitiesOnly=yes"]
    o += ["-o", f"ConnectTimeout={a.connect_timeout}", "-o", "ConnectionAttempts=3",
          "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=3"]
    if not a.interactive:
        # Agent 没有终端，遇到密码或主机指纹确认会一直卡住；BatchMode 让它直接失败
        o += ["-o", "BatchMode=yes"]
    if a.accept_new:
        o += ["-o", "StrictHostKeyChecking=accept-new"]
    if a.compress if compress is None else compress:
        o.append("-C")
    return o


def capture(a, remote_cmd, stdin=None, timeout=120):
    cmd = ["ssh", *conn_opts(a), a.host, remote_cmd]
    try:
        r = subprocess.run(resolve(cmd), input=stdin, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        die(f"ssh 超过 {timeout}s 未返回：{show(cmd)}", 1)
    return r.returncode, decode(r.stdout), decode(r.stderr)


def connect_error(err):
    die("SSH 连接失败（退出码 255）：\n" + err.strip()
        + "\n排查：主机/端口/用户是否正确；是否需要密码（Agent 无法输入，让用户在终端执行）；"
          "首次连接需确认主机指纹时可加 --accept-new", 255)


def detect_shell(a):
    # cmd 展开 %OS%，PowerShell 展开 $PSVersionTable，POSIX shell 两个都原样或置空
    rc, out, err = capture(a, "echo %OS%$PSVersionTable", timeout=60)
    if rc == 255:
        connect_error(err)
    if "Windows_NT" in out:
        return "cmd"
    if "Hashtable" in out or "PSVersion" in out:
        return "powershell"
    return "posix"


def parse_kv(text):
    info, tools = {}, {}
    for line in text.splitlines():
        k, sep, v = line.strip().partition("=")
        if not sep or not v:
            continue
        if k.startswith("tool."):
            tools[k[5:]] = v
        else:
            info[k] = v
    info["tools"] = tools
    return info


def remote_info(a, shell=None):
    shell = shell or detect_shell(a)
    if shell == "posix":
        rc, out, err = capture(a, "sh -s", POSIX_PROBE.encode())
    else:
        rc, out, err = capture(a, PS_STDIN, WIN_PROBE.encode("utf-8"))
    if rc == 255:
        connect_error(err)
    info = parse_kv(out)
    info["shell"] = shell
    info["kind"] = "windows" if shell != "posix" or re.match(r"(MINGW|MSYS|CYGWIN)", info.get("os", "")) else "posix"
    if info.get("termux"):
        info["platform"] = "termux"
    elif info.get("openwrt"):
        info["platform"] = "openwrt"
    else:
        info["platform"] = {"Linux": "linux", "Darwin": "macos"}.get(info.get("os"), info.get("os", "unknown").lower())
    if not out.strip():
        info["probe_error"] = err.strip()[-500:]
    return info


def sftp_ok(a):
    """实际跑一次 sftp，比猜 sftp-server 路径可靠；dropbear 默认没有 SFTP 子系统"""
    cmd = ["sftp", *conn_opts(a, scp_style=True, compress=False), "-b", "-", a.host]
    try:
        r = subprocess.run(resolve(cmd), input=b"pwd\n", capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        return False
    return r.returncode == 0


def local_info():
    tools = {t: shutil.which(t) for t in LOCAL_TOOLS}
    info = {"os": platform.system(), "release": platform.release(),
            "tools": {k: v for k, v in tools.items() if v}}
    if "com.termux" in os.environ.get("PREFIX", ""):
        info["platform"] = "termux"
    if tools["ssh"]:
        r = subprocess.run([tools["ssh"], "-V"], capture_output=True)
        info["ssh_version"] = decode(r.stderr or r.stdout).strip()
    if tools["rsync"]:
        r = subprocess.run([tools["rsync"], "--version"], capture_output=True)
        info["rsync_version"] = decode(r.stdout).splitlines()[0] if r.stdout else ""
    if tools["tar"]:
        r = subprocess.run([tools["tar"], "--version"], capture_output=True)
        info["tar_version"] = decode(r.stdout).splitlines()[0] if r.stdout else ""
    return info


def openssh_major(local):
    m = re.search(r"OpenSSH_(\d+)", local.get("ssh_version", ""))
    return int(m.group(1)) if m else None


def methods(local, remote, sftp):
    lt, rt = local["tools"], remote["tools"]
    posix = remote["kind"] == "posix"
    return {
        "rsync": bool(lt.get("rsync") and rt.get("rsync") and posix),
        "tar_stream": bool(lt.get("tar") and rt.get("tar") and posix),
        "sftp": sftp,
        # OpenSSH 9.0+ 的 scp 默认走 SFTP 协议；没有 SFTP 时用 -O 回退旧协议，需要远端有 scp 程序
        "scp": sftp or bool(rt.get("scp")),
        "scp_legacy_flag": (not sftp) and bool(rt.get("scp")) and (openssh_major(local) or 0) >= 9,
    }


def install_hint(info, pkg):
    t = info.get("tools", {})
    for mgr, cmd in (("pkg", f"pkg install {pkg}"), ("apt", f"sudo apt install {pkg}"),
                     ("dnf", f"sudo dnf install {pkg}"), ("yum", f"sudo yum install {pkg}"),
                     ("apk", f"apk add {pkg}"), ("pacman", f"sudo pacman -S {pkg}"),
                     ("opkg", f"opkg update && opkg install {pkg}"), ("brew", f"brew install {pkg}")):
        if mgr in t and not (mgr == "pkg" and info.get("platform") != "termux"):
            return cmd
    return f"用系统包管理器安装 {pkg}"


def advise(local, remote, m):
    h = []
    win_local = local["os"] == "Windows"
    if m["rsync"]:
        h.append("两端都有 rsync：目录同步、增量更新、大文件断点续传优先用 rsync（--mode rsync）。")
    elif remote["kind"] == "posix":
        miss = []
        if not local["tools"].get("rsync"):
            miss.append("本机（Windows 可用 MSYS2 `pacman -S rsync` 或在 WSL 里执行；Git for Windows 不带 rsync）"
                        if win_local else f"本机（{install_hint(local, 'rsync')}）")
        if not remote["tools"].get("rsync"):
            miss.append(f"远端（{install_hint(remote, 'rsync')}）")
        h.append("缺 rsync：" + "、".join(miss) + "。没有 rsync 时目录用 tar 流，单文件用 scp/sftp。")
    if m["tar_stream"]:
        h.append("两端都有 tar：大量小文件的目录（源码、node_modules、日志）用 tar.gz 流（--mode tar），"
                 "比 scp -r 逐个文件传快得多；已压缩的大文件（视频、zip）直接 scp，不必再打包。")
    if not m["sftp"]:
        if m["scp"]:
            h.append("远端没有 SFTP 子系统（OpenWrt 的 dropbear 常见）。本机 OpenSSH ≥ 9.0 的 scp 默认走 SFTP，"
                     "必须加 -O 用旧协议（脚本会自动加）。" + (f"也可在远端安装：{install_hint(remote, 'openssh-sftp-server')}"
                                                          if remote.get("platform") == "openwrt" else ""))
        else:
            h.append("远端既没有 SFTP 也没有 scp：只能用 ssh + tar 管道传输（--mode tar）。")
    if remote["kind"] == "windows":
        h.append("远端是 Windows：没有 rsync，不支持 tar 流模式。单文件用 scp；目录用 scp -r，文件很多时先在本机打成 "
                 "tar.gz，scp 过去后在远端执行 `tar -xzf 包名 -C 目标目录`（Windows 10 1803+ 自带 tar.exe）。"
                 "scp 远端路径写成 `主机:C:/Users/名字/目录`。")
        if remote["shell"] == "cmd":
            h.append("远端默认 shell 是 cmd：run 直接发的命令按 cmd 语法解析；PowerShell 语句请用 run --script x.ps1。"
                     "中文输出乱码时在命令前加 `chcp 65001 >nul &`。")
        else:
            h.append("远端默认 shell 是 PowerShell：run 直接发的命令按 PowerShell 语法解析。中文输出乱码时在命令前加 "
                     "`[Console]::OutputEncoding=[Text.Encoding]::UTF8;`，或改用 run --script。")
    if remote.get("platform") == "termux":
        h.append("远端是 Termux：" + ("当前以 root 运行；" if remote.get("is_root") else
                                  "普通用户、没有 sudo（Termux 自带 sshd 默认端口 8022）；")
                 + f"/tmp 通常不可写，临时文件放 {remote.get('tmp') or '$TMPDIR'} 或 ~。"
                 "访问手机共享存储要先在手机上执行 termux-setup-storage，路径为 ~/storage/shared。"
                 "息屏后 sshd 可能被系统杀掉，长任务前在手机上执行 termux-wake-lock。")
    if remote.get("platform") == "openwrt":
        h.append("远端是 OpenWrt：shell 是 busybox ash，很多 GNU 参数不可用；存储空间小，传之前看 free_kb。")
    rv = remote.get("rsync_version", "")
    if remote.get("platform") == "macos" and ("2.6.9" in rv or "openrsync" in rv):
        h.append("远端 macOS 自带的 rsync 很旧（2.6.9/openrsync），部分新参数不支持，需要时 `brew install rsync`。")
    fk = remote.get("free_kb", "")
    if fk.isdigit() and int(fk) < 1024 * 1024:
        h.append(f"远端家目录所在分区剩余不足 1 GB（{fk} KB），大文件先确认空间。")
    if win_local and local["tools"].get("tar"):
        h.append("本机 Windows：不要在 PowerShell 5.1 里用管道传二进制（会被改写编码导致包损坏）；tar 流交给本脚本处理。")
    return h


def cmd_probe(a):
    local = local_info()
    if not local["tools"].get("ssh"):
        die("本机没有 ssh 客户端。Windows 10+：设置 → 可选功能 → OpenSSH 客户端；Termux：pkg install openssh", 1)
    remote = remote_info(a)
    m = methods(local, remote, sftp_ok(a))
    print(json.dumps({"host": a.host, "local": local, "remote": remote, "transfer": m,
                      "hints": advise(local, remote, m)}, ensure_ascii=False, indent=2))


def rq(p):
    """远端 POSIX 路径加引号；保留 ~ 展开（shlex.quote 会让 ~ 失效）"""
    if p == "~":
        return '"$HOME"'
    if p.startswith("~/"):
        return '"$HOME"/' + shlex.quote(p[2:])
    return shlex.quote(p)


def execute(cmd, dry_run, stdin=None):
    print("$ " + show(cmd), file=sys.stderr)
    if dry_run:
        return 0
    return subprocess.run(resolve(cmd), input=stdin).returncode


def cmd_run(a):
    if a.script:
        body = Path(a.script).read_bytes()
        shell = detect_shell(a) if a.shell == "auto" else a.shell
        if shell == "posix":
            first = body.split(b"\n", 1)[0]
            remote = ("bash -s" if b"bash" in first else "sh -s") + \
                     (" -- " + show(a.rest) if a.rest else "")
            if a.sudo:
                remote = ("sudo " if a.tty else "sudo -n ") + remote
        else:
            if a.rest or a.sudo:
                die("Windows 远端的 --script 不支持附加参数和 --sudo")
            remote = PS_STDIN
        cmd = ["ssh", *conn_opts(a), a.host, remote]
        return execute(cmd, a.dry_run, body)

    tty = ["-tt"] if a.tty else []
    if not a.rest:
        if not sys.stdin.isatty():
            die("没有给远程命令，交互式 shell 需要真实终端：让用户在终端里执行 `! ssh 主机`")
        return execute(["ssh", *conn_opts(a), a.host], a.dry_run)
    remote = a.rest[0] if len(a.rest) == 1 else " ".join(a.rest)
    if a.sudo:
        if detect_shell(a) != "posix":
            die("Windows 远端没有 sudo：需要管理员权限时用管理员组账户登录（probe 的 is_admin）")
        # 无终端时用 sudo -n：需要密码就立刻失败，而不是卡在提示符上
        remote = ("sudo " if a.tty else "sudo -n ") + remote
    return execute(["ssh", *conn_opts(a), *tty, a.host, remote], a.dry_run)


def pipe(producer, consumer, dry_run):
    print("$ " + show(producer) + " | " + show(consumer), file=sys.stderr)
    if dry_run:
        return 0
    p1 = subprocess.Popen(resolve(producer), stdout=subprocess.PIPE)
    p2 = subprocess.Popen(resolve(consumer), stdin=p1.stdout)
    p1.stdout.close()  # 让 consumer 提前退出时 producer 能收到 SIGPIPE
    rc2 = p2.wait()
    rc1 = p1.wait()
    return rc1 or rc2


def choose_mode(a, is_dir, shell):
    local = local_info()
    remote = remote_info(a, shell)
    m = methods(local, remote, sftp_ok(a))
    a.legacy_scp = a.legacy_scp or m["scp_legacy_flag"]
    if m["rsync"]:
        mode, why = "rsync", "两端都有 rsync"
    elif is_dir and m["tar_stream"]:
        mode, why = "tar", "目录且两端都有 tar，没有 rsync"
    elif m["scp"]:
        mode, why = "scp", "没有 rsync" + ("；远端无 SFTP，使用 scp -O" if a.legacy_scp else "")
    elif m["tar_stream"]:
        mode, why = "tar", "远端没有 SFTP/scp，只能走 ssh 管道"
    else:
        die("找不到可用的传输方式，先运行 probe 查看两端工具", 1)
    print(f"[auto] 选择 {mode}：{why}", file=sys.stderr)
    return mode, remote


def rsync_cmd(a):
    cmd = ["rsync", "-az", "--partial", "--stats", "-e", "ssh " + show(conn_opts(a, compress=False))]
    cmd += [f"--exclude={p}" for p in a.exclude]
    if a.delete:
        cmd.append("--delete")
    if a.dry_run:
        # rsync 自带的预演会真实连接并列出将要变化的文件，比只打印命令更有用
        cmd += ["-n", "-i"]
    return cmd


def ensure_remote_dir(a, shell, path):
    if a.dry_run:
        print(f"（预演）将确保远端目录存在：{path}", file=sys.stderr)
        return
    if shell == "posix":
        rc, _, err = capture(a, f"mkdir -p {rq(path)}", timeout=60)
    else:
        ps = f"New-Item -ItemType Directory -Force -Path '{path.replace(chr(39), chr(39) * 2)}' | Out-Null"
        rc, _, err = capture(a, PS_STDIN, ps.encode("utf-8"), timeout=60)
    if rc == 255:
        connect_error(err)
    if rc != 0:
        die(f"无法创建远端目录 {path}：{err.strip()}", 1)


def transfer(a, direction):
    """目标参数一律视为目录：源文件或源目录放进目标目录下并保留原名，各模式结果一致"""
    if direction == "push":
        src = Path(a.local)
        if not src.exists():
            die(f"本地路径不存在：{a.local}")
        is_dir = src.is_dir()
    if a.delete and a.mode not in ("rsync", "auto"):
        die("--delete 只支持 rsync 模式")
    if a.exclude and a.mode in ("scp", "sftp"):
        die("--exclude 只支持 rsync / tar 模式")

    shell = detect_shell(a)
    mode = a.mode
    if direction == "pull":
        is_dir = shell == "posix" and capture(a, f"test -d {rq(a.remote)}", timeout=60)[0] == 0
    if mode == "auto":
        mode, _ = choose_mode(a, is_dir, shell)
        if a.delete and mode != "rsync":
            die("--delete 需要两端都有 rsync，当前不满足")
    if mode in ("tar", "rsync") and shell != "posix":
        die(f"远端是 Windows，不支持 {mode} 模式，改用 --mode scp 或 sftp")

    host = a.host
    remote_dst = a.remote.rstrip("/") or "/"
    local_dst = Path(a.local)
    if direction == "push":
        ensure_remote_dir(a, shell, remote_dst)
    elif not a.dry_run:
        local_dst.mkdir(parents=True, exist_ok=True)

    if mode == "rsync":
        cmd = rsync_cmd(a)
        if direction == "push":
            cmd += [str(src).rstrip("/\\"), f"{host}:{remote_dst}/"]
        else:
            cmd += [f"{host}:{a.remote.rstrip('/')}", str(local_dst) + "/"]
        return execute(cmd, False)

    if mode == "scp":
        cmd = ["scp", *conn_opts(a, scp_style=True), "-p", "-r"]
        if a.legacy_scp:
            cmd.append("-O")
        if direction == "push":
            cmd += [str(src), f"{host}:{remote_dst}/"]
        else:
            cmd += [f"{host}:{a.remote.rstrip('/')}", str(local_dst)]
        return execute(cmd, a.dry_run)

    if mode == "sftp":
        verb = ("put" if direction == "push" else "get") + (" -apr" if a.resume else " -pr")
        # Windows 的 sftp-server 要求盘符路径写成 /C:/...，否则会拼到家目录后面
        rp = a.remote.rstrip("/") if direction == "pull" else remote_dst
        if shell != "posix" and re.match(r"^[A-Za-z]:", rp):
            rp = "/" + rp
        if direction == "push":
            pair = (src.as_posix(), rp)
        else:
            pair = (rp, local_dst.as_posix())
        batch = f'{verb} "{pair[0]}" "{pair[1]}"\n'
        print("sftp 批处理：" + batch.strip(), file=sys.stderr)
        cmd = ["sftp", *conn_opts(a, scp_style=True), "-b", "-", host]
        return execute(cmd, a.dry_run, batch.encode("utf-8"))

    # tar 流：远端必须是 POSIX shell
    excl = [f"--exclude={p}" for p in a.exclude]
    ssh = ["ssh", *conn_opts(a), host]
    if direction == "push":
        s = src.resolve()
        producer = ["tar", "-czf", "-", *excl, "-C", s.parent.as_posix(), s.name]
        consumer = ssh + [f"tar -xzf - -C {rq(remote_dst)}"]
    else:
        p = a.remote.rstrip("/") or "/"
        parent, name = posixpath.dirname(p) or ".", posixpath.basename(p)
        remote_cmd = " ".join(["tar -czf -", *(shlex.quote(e) for e in excl), "-C", rq(parent), rq(name)])
        producer = ssh + [remote_cmd]
        consumer = ["tar", "-xzf", "-", "-C", local_dst.resolve().as_posix()]
    return pipe(producer, consumer, a.dry_run)


INSTALL_KEY = (
    "sh -c 'umask 077; f=\"$HOME/.ssh/authorized_keys\"; "
    # OpenWrt 的 dropbear 以 root 登录时读 /etc/dropbear/authorized_keys
    "if [ -d /etc/dropbear ] && [ \"$(id -u)\" = 0 ]; then f=/etc/dropbear/authorized_keys; fi; "
    "mkdir -p \"$(dirname \"$f\")\"; touch \"$f\"; k=$(cat); "
    "grep -qxF \"$k\" \"$f\" || printf \"%s\\n\" \"$k\" >> \"$f\"; echo \"KEY_INSTALLED $f\"'"
)


def update_config(path, name, block):
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    out, skip = [], False
    for line in text.splitlines():
        s = line.strip()
        head = s.split(None, 1)[0].lower() if s else ""
        if head in ("host", "match"):
            names = s.split()[1:]
            skip = False
            if head == "host" and name in names:
                if len(names) > 1:
                    die(f"{path} 里的 `{s}` 同时包含别的主机名，请手动修改这一段")
                skip = True
                continue
        if not skip:
            out.append(line)
    body = "\n".join(out).rstrip()
    return (body + "\n\n" if body else "") + "\n".join(block) + "\n"


def cmd_alias(a):
    cfg = Path(os.path.expanduser(os.environ.get("SSH_CONFIG_FILE", "~/.ssh/config")))
    key = Path(os.path.expanduser(a.key))
    block = [f"Host {a.name}", f"  HostName {a.hostname}"]
    if a.user:
        block.append(f"  User {a.user}")
    if a.port:
        block.append(f"  Port {a.port}")
    if a.jump:
        block.append(f"  ProxyJump {a.jump}")
    block += [f"  IdentityFile {key.as_posix()}", "  IdentitiesOnly yes",
              "  ServerAliveInterval 30", "  ServerAliveCountMax 3", "  ConnectTimeout 10"]
    if not a.no_accept_new:
        block.append("  StrictHostKeyChecking accept-new")
    new_text = update_config(cfg, a.name, block)
    if a.dry_run:
        print(f"将写入 {cfg}：\n" + "\n".join(block))
        if not key.exists():
            print(f"将生成密钥：ssh-keygen -t ed25519 -N '' -f {key}")
        return 0

    if not key.exists():
        key.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(resolve(["ssh-keygen", "-t", "ed25519", "-N", "", "-C", "sshops", "-f", str(key)]), check=True)
    cfg.parent.mkdir(parents=True, exist_ok=True)
    if cfg.exists():
        backup = cfg.with_name(cfg.name + ".bak")
        shutil.copy2(cfg, backup)
        print(f"已备份原配置：{backup}")
    # 保持原文件的换行风格，Windows 上常见 CRLF
    eol = "\r\n" if cfg.exists() and b"\r\n" in cfg.read_bytes() else "\n"
    cfg.write_text(new_text, encoding="utf-8", newline=eol)
    if os.name != "nt":
        os.chmod(cfg, 0o600)
    print(f"别名已写入 {cfg}：ssh {a.name}")

    if not a.install_key:
        return 0
    if not sys.stdin.isatty():
        print("警告：没有终端，密码提示无法输入；请让用户在终端里执行本命令", file=sys.stderr)
    pub = Path(str(key) + ".pub").read_bytes()
    # 只支持 POSIX 远端；Windows 远端的 authorized_keys 位置和权限要求不同，见 references/platforms.md
    r = subprocess.run(resolve(["ssh", a.name, INSTALL_KEY]), input=pub)
    if r.returncode != 0:
        return r.returncode
    v = subprocess.run(resolve(["ssh", "-o", "BatchMode=yes", a.name, "echo SSH_OK"]), capture_output=True)
    ok = b"SSH_OK" in v.stdout
    print("免密登录验证：" + ("成功" if ok else "失败\n" + decode(v.stderr)))
    return 0 if ok else 1


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("host", help="~/.ssh/config 别名或 user@host")
    common.add_argument("-u", "--user", help="覆盖登录用户")
    common.add_argument("-p", "--port", type=int, help="覆盖端口（不传则用 ssh config 或默认 22）")
    common.add_argument("-i", "--key", help="私钥路径")
    common.add_argument("-C", "--compress", action="store_true", help="ssh 压缩（慢速链路传文本时有用）")
    common.add_argument("--connect-timeout", type=int, default=10)
    common.add_argument("--accept-new", action="store_true", help="首次连接自动接受主机指纹")
    common.add_argument("--interactive", action="store_true", help="允许密码/指纹等交互提示（只在用户自己的终端里用）")

    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("probe", parents=[common], help="探测两端环境和可用传输方式")

    r = sub.add_parser("run", parents=[common], help="执行远程命令：run HOST [选项] -- 命令")
    r.add_argument("--tty", action="store_true", help="分配终端（ssh -tt）")
    r.add_argument("--sudo", action="store_true", help="POSIX 远端加 sudo；无 --tty 时用 sudo -n")
    r.add_argument("--script", help="把本地脚本经 stdin 交给远端执行（.sh 或 .ps1）")
    r.add_argument("--shell", choices=["auto", "posix", "powershell"], default="auto", help="--script 用的远端解释器")
    r.add_argument("--dry-run", action="store_true")

    for name, a1, a2 in (("push", "local", "remote"), ("pull", "remote", "local")):
        t = sub.add_parser(name, parents=[common], help=f"{'上传' if name == 'push' else '下载'}文件或目录")
        t.add_argument(a1)
        t.add_argument(a2)
        t.add_argument("--mode", choices=["auto", "rsync", "tar", "scp", "sftp"], default="auto")
        t.add_argument("--exclude", action="append", default=[], help="排除模式，可重复（rsync/tar）")
        t.add_argument("--delete", action="store_true", help="rsync 删除目标端多余文件（危险，先 --dry-run）")
        t.add_argument("--resume", action="store_true", help="sftp 断点续传（put/get -a）")
        t.add_argument("--legacy-scp", action="store_true", help="scp -O，远端没有 SFTP 时用")
        t.add_argument("--dry-run", action="store_true", help="只打印命令；rsync 模式会真实预演并列出变化")

    al = sub.add_parser("alias", help="写入 ssh config 别名并可选安装公钥")
    al.add_argument("name")
    al.add_argument("hostname", help="IP 或域名")
    al.add_argument("-u", "--user")
    al.add_argument("-p", "--port", type=int)
    al.add_argument("-i", "--key", default="~/.ssh/id_ed25519")
    al.add_argument("--jump", help="跳板机（ProxyJump）")
    al.add_argument("--install-key", action="store_true", help="把公钥追加到远端 authorized_keys（需要输入一次密码）")
    al.add_argument("--no-accept-new", action="store_true")
    al.add_argument("--dry-run", action="store_true")
    return p


def main():
    argv = sys.argv[1:]
    rest = []
    if "--" in argv:
        i = argv.index("--")
        argv, rest = argv[:i], argv[i + 1:]
    a = build_parser().parse_args(argv)
    a.rest = rest
    if a.cmd == "probe":
        cmd_probe(a)
        return 0
    if a.cmd == "run":
        return cmd_run(a)
    if a.cmd in ("push", "pull"):
        return transfer(a, a.cmd)
    return cmd_alias(a)


if __name__ == "__main__":
    sys.exit(main())
