# cf CLI 参考手册（渐进披露）

主说明见 [SKILL.md](SKILL.md)。此处为详细命令与实战模板，按需查阅。
（cf CLI 更新频繁，命令名可能微调：发现命令一律 `cf cli search "..."`，本手册给的是经实战验证的入口。）

## 全局

| 用途 | 示例 |
|------|------|
| 命令搜索（Agent 首选发现方式） | `cf cli search "list dns records for a zone"` |
| 命令帮助 | `cf <command> --help` |
| API 请求结构 | `cf schema <command>`（如 `cf schema zones list`） |
| 指定 zone | `-z <域名或zoneID>` |
| 认证档 | `--profile <name>` |
| 静默 | `-q` |

## A. 认证

```bash
cf auth whoami     # JSON: authenticated/authSource/tokenValid/email/accounts[]
cf auth login      # 浏览器 OAuth
cf auth logout
cf auth list       # 档位列表
cf auth create <name>       # 新建认证档
cf auth activate <name> [dir]  # 把档位绑定到目录
```

凭据位置（与 wrangler 共享）：Windows `C:\Users\<user>\AppData\Roaming\xdg.config\cloudflare\config\default.json`

## B. 域名与 DNS

```bash
cf zones list                          # 全部 zone
cf zones get -z shumengya.top          # 单 zone 详情（命令名以 search 结果为准）
cf dns-records list -z shumengya.top   # DNS 记录列表
```

创建记录流程（命令名以 search 为准）：
```bash
cf cli search "create dns record"
# 示例（参数结构以 --help 为准）：
# cf dns-records create -z shumengya.top --type A --name cdn --content 1.2.3.4 --proxied true
```

## C. Workers 开发

```bash
cf init          # 新项目：选模板、装 Cloudflare Vite Plugin、生成 cloudflare.config.ts
cf dev           # 本地开发（Vite dev server + HMR；Windows 需管理员）
cf build         # 构建
cf deploy        # 部署（Worker / 静态站；静态站无需配置文件）
cf migrate       # wrangler → cf 迁移（Vite 项目自动转 cloudflare.config.ts）
```

配置文件 `cloudflare.config.ts`：TypeScript 化的全 Cloudflare 配置，多环境用 Vite 原生 `mode` 切换，替代 wrangler.jsonc 的 env 块复制。

## D. 路由与域名绑定

```bash
cf cli search "manage workers routes"
# 典型命令（名字以 search 为准）：
# cf workers routes list -z smyhub.com
# cf workers routes create -z smyhub.com --pattern "proxy.smyhub.com/*" --script <worker名>
```

## E. 存储

**KV**：
```bash
cf cli search "kv namespace"
# 列表 / 创建 / 删除 namespace；读写键值用 search "kv key write" 等
```

**R2**：
```bash
cf cli search "r2 bucket"
# 列表 / 创建 / 删除桶；对象上传下载 search "r2 object"
```

**D1**：
```bash
cf cli search "d1 database"
# cf d1 databases list / create；执行 SQL search "d1 query"
```

## F. 安全（WAF / 防火墙）

```bash
cf cli search "firewall rule"      # zone 自定义规则
cf cli search "ip access rule"     # cf user firewall access-rules create（封 IP/国家/ASN）
# 封 IP 示例（以 --help 为准）：
# cf user firewall access-rules create --mode block --target 1.2.3.4 --notes "恶意IP"
```

## G. 缓存

```bash
cf cli search "purge cache"
# cf cache purge -z smyhub.com（全域）
# 按 URL/标签：search "purge cache by url"
```

## H. Tunnel（内网穿透）

```bash
cf cli search "cloudflare tunnel"
# 创建：拿到 tunnel ID + 接入令牌（cloudflared 用）
# 路由：search "tunnel route"，把域名指向 tunnel 后的内网服务（HTTP/TCP/SSH/RDP）
# 删除：search "tunnel delete"
```

## I. Zero Trust Access

```bash
cf cli search "access application"
# 列表/创建 Access 应用（把子域名纳入保护）
# 策略：search "access policy"（邮箱/IP段/国家/ServiceToken 等条件）
```

## J. API Token（实战模板，2026-10 验证）

### 权限组查询

```bash
cf user tokens permission-groups list   # 全量权限组（id/name/scopes/category）
cf accounts tokens permission-groups list
```
重名组区分：看 `scopes` 字段 —— `com.cloudflare.api.account`（账号级）vs `com.cloudflare.api.account.zone`（zone 级）。Zero Trust Access 应用等用账号级组。

### 常用权限组 ID 速查

| 权限 | ID |
|---|---|
| Account Settings Read | `c1fde68c7bcc44588cbb6ddbc16d6480` |
| Zone Read | `c8fed203ed3043cba015a93ad1616f1f` |
| DNS Read / Write | `82e64a83756745bbbb1c9c2701bf816b` / `4755a26eedb94da69e1066d98aa820be` |
| Zone Settings Read / Write | `517b21aee92c4d89936c976ba6e4be55` / `3030687196b94b638145a3953da2b699` |
| Zone WAF Read / Write | `dbc512b354774852af2b5a5f4ba3d470` / `fb6778dc191143babbfaa57993f1d275` |
| Firewall Services Read / Write | `4ec32dfcb35641c5bb32d5ef1ab963b4` / `43137f8d07884d3198dc0ee77ca6e79b` |
| Cache Purge | `e17beae8b8cb423a99b1730f21238bed` |
| Workers Scripts Read / Write | `1a71c399035b4950a1bd1466bbe4f420` / `e086da7e2179491d91ee5f35b3ca210a` |
| Workers Routes Read / Write | `2072033d694d415a936eaeb94e6405b8` / `28f4b596e7d643029c524985477ae49a` |
| KV Read / Write | `8b47d2786a534c08a1f94ee8f9f599ef` / `f7f0eda5697f475c90846e879bab8666` |
| R2 Storage Read / Write | `b4992e1108244f5d8bfbd5744320c2e1` / `bf7481a1826f439697cb59a20b22293e` |
| R2 Item Read / Write | `6a018a9f2fc74eb6b293b0c548f38b39` / `2efd5506f9c8494dacb1fa10a3e7d5b6` |
| D1 Read / Write | `192192df92ee43ac90f2aeeffce67e35` / `09b2857d1c31407795e75e3fed8617a1` |
| Access Apps and Policies Read/Write（账号级） | `7ea222f6d5064cfa89ea366d7c1fee89` / `1e13c5124ca64b72b1969a67e8829049` |
| Cloudflare Tunnel Read / Write | `efea2ab8357b47888938f101ae5e053f` / `c07321b023e944ff818fec44d8203567` |
| Account Analytics Read / Analytics Read | `b89a480218d04ceb98b4fe57ca29dc1f` / `9c88f9c5bce24ce7af9a958ba9c504db` |

> 注：权限组 ID 为 Cloudflare 全局固定值，但建议定期 `cf user tokens permission-groups list` 复核。

### 创建 Token（唯一可靠模板）

```bash
cat > /tmp/policies.json << 'EOF'
[{
  "name": "<策略名>",
  "effect": "allow",
  "resources": { "com.cloudflare.api.account.<账号ID>": "*" },
  "permission_groups": [ {"id": "<组ID>"}, {"id": "<组ID>"} ]
}]
EOF
cf user tokens create --name "<Token名>" --policies @/tmp/policies.json
# 成功响应含 "value" 字段（Token 明文，只显示这一次，立即妥善保存）
```

### 关键坑（实测 403/400 教训）

1. ❌ `resources` 里写 `com.cloudflare.api.zone.*` 或具体 zone ID → `[1001] not a supported resource type`
   ✅ 全部权限组挂 account 资源（见上模板）
2. ❌ `cf user tokens update/delete` → `[9109] 403`（wrangler OAuth 权限边界，无解）
   ✅ 改权限 = 建新 Token + 换引用 + 面板手删旧 Token
3. ❌ `cf accounts tokens create` → `[9109] 403`（账号级 Token 需要 OAuth 里没有的授权）
   ✅ 用 `cf user tokens create`
4. 交互确认：非交互场景删除类命令加 `--force`

## K. Analytics

```bash
cf cli search "analytics"
# zone 流量/请求/带宽/缓存命中率；GraphQL 分析端点 search "graphql analytics"
```

## 网络代理（大陆环境）

```bash
export http_proxy=http://127.0.0.1:7891 https_proxy=http://127.0.0.1:7891
```
