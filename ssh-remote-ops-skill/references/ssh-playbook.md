# SSH 通用手册

主流程见 [../SKILL.md](../SKILL.md)，平台差异见 [platforms.md](platforms.md)。

## 密钥与配置

```bash
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519          # 生成密钥（sshops alias 会自动做）
ssh-copy-id -i ~/.ssh/id_ed25519.pub -p 22 user@host  # Linux/macOS 本机可用；Windows 本机用 sshops alias --install-key
```

`~/.ssh/config` 示例：

```sshconfig
Host myserver
  HostName 203.0.113.10
  User root
  Port 22
  IdentityFile ~/.ssh/id_ed25519
  IdentitiesOnly yes

Host inner
  HostName 10.0.0.5
  User ubuntu
  ProxyJump myserver          # 经 myserver 跳转

Host phone
  HostName 192.168.1.50
  Port 8022                   # Termux
```

`ssh -G 别名` 只在本地解析配置，输出最终生效的 user / port / hostname，不会发起连接，适合核对别名。

## 隧道与端口转发

```bash
ssh -N -L 13306:127.0.0.1:3306 HOST       # 本地转发：访问 localhost:13306 = 远端的 3306
ssh -N -R 18080:127.0.0.1:8080 HOST       # 远程转发：远端 18080 → 本机 8080（远端要允许 GatewayPorts 才能对外）
ssh -N -D 1080 HOST                       # 动态转发：本地 SOCKS5 代理
ssh -f -N -L 13306:127.0.0.1:3306 HOST    # -f 放到后台；结束时找到进程再 kill
ssh -J jump1,jump2 user@target            # 多级跳板
```

隧道是长驻进程，Agent 的工具调用会一直等它结束。让用户在自己的终端开，或者用 `-f` 放后台，并告诉用户进程号和关闭方法。

## 连接复用（仅 Linux / macOS 客户端）

```sshconfig
Host *
  ControlMaster auto
  ControlPath ~/.ssh/ctrl-%C
  ControlPersist 60s
```

连续执行多条命令时省掉重复握手。关闭：`ssh -O exit HOST`。Windows 客户端不支持，别在 Windows 上配置。

## 主机指纹

- 首次连接时最好通过其他渠道核对指纹：在远端执行 `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`。
- 临时、新建的机器可以用 `StrictHostKeyChecking=accept-new`（脚本里是 `--accept-new`），它只接受新主机，已知主机的指纹变了仍会拒绝。
- 出现 `REMOTE HOST IDENTIFICATION HAS CHANGED`：先当成安全事件，向用户确认是不是重装了系统或换了机器；确认后才执行 `ssh-keygen -R 主机`。

## 排障

| 现象 | 常见原因 | 处理 |
|---|---|---|
| `Permission denied (publickey)` | 用户名不对、公钥没装、权限太宽 | 远端 `~/.ssh` 应为 700、`authorized_keys` 为 600；Windows 管理员用户看 platforms.md |
| `Permission denied (publickey,password)` 且脚本立即退出 | BatchMode 下不能输密码 | 让用户 `! ssh HOST` 登录一次，或配置免密 |
| `Connection timed out` | 端口不对、防火墙/安全组、设备休眠 | 核对端口（Termux 8022）；手机先唤醒；`ping` 看丢包 |
| `Connection refused` | sshd 没运行 | Termux 执行 `sshd`；Linux `systemctl status ssh`；Windows `Get-Service sshd` |
| `Connection reset by peer` 间歇出现 | Wi-Fi 丢包、sshd 的 MaxStartups 限流 | 重试；脚本已带 ConnectionAttempts=3 |
| `Host key verification failed` | 首次连接且 BatchMode | 用户确认后加 `--accept-new` |
| scp 报 `subsystem request failed` / `Connection closed` | 远端无 SFTP（dropbear） | `scp -O` 或 `--legacy-scp` |
| `Too many authentication failures` | ssh-agent 里密钥太多 | `-o IdentitiesOnly=yes -i 指定私钥` |
| `sudo: a terminal is required` / `sudo: a password is required` | 没有终端或要密码 | 用户在终端执行 `run --tty --interactive --sudo` |
| 远端文件落在 `~/C:/Users/...` | Git Bash 改写了路径 | `export MSYS_NO_PATHCONV=1` |
| 中文文件名变乱码 | Windows System32 的 tar.exe | 用 Git Bash 的 GNU tar（脚本会按 PATH 选） |

详细调试：`ssh -vvv HOST`，看卡在哪一步（连接、密钥交换、认证）。

远端 sshd 配置检查（Linux）：`sudo sshd -T | grep -Ei 'pubkeyauthentication|passwordauthentication|permitrootlogin|port'`。

## Linux 常用运维命令

```bash
# 系统与资源
cat /etc/os-release; uname -a; uptime
df -h; du -sh /var/log/* | sort -h | tail
free -h; ps aux --sort=-%mem | head; top -bn1 | head -20

# 端口与网络
ss -lntp; ip a; ip r; curl -sv http://127.0.0.1:端口/

# systemd 服务与日志
systemctl status 服务 --no-pager
sudo systemctl restart 服务
journalctl -u 服务 -n 200 --no-pager
journalctl -u 服务 --since '1 hour ago' --no-pager

# Docker
docker ps; docker logs --tail=200 容器; docker stats --no-stream

# 配置校验（改完配置、重启服务之前）
nginx -t; sshd -t
```

`journalctl -f`、`tail -f`、`docker logs -f` 这类持续输出的命令会一直不返回，Agent 里改用 `-n` 取最近若干行。
