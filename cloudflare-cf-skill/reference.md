# cf CLI 参考手册

主说明见 [SKILL.md](SKILL.md)。本文命令基于 `cf 1.0.0-rc.6` 实测（2026-11）：标注「实测」的已真实执行或 `--dry-run` 验证过请求结构；其余来自 `cf cli search` / `--help`，参数以 `--help` 为准。

写操作一律先 `--dry-run`，流程见 SKILL.md「写操作流程」。

## 全局参数

| 参数 | 作用 |
|---|---|
| `-z, --zone <域名或ID>` | 指定 zone，可直接写域名 |
| `--profile <名字>` | 使用指定认证档 |
| `--dry-run` | 只打印将要发出的请求，不执行 |
| `--body '<JSON>'` / `--body @<文件>` | 原始请求体，覆盖单独的参数 |
| `-f, --force` | 跳过确认提示（脚本/非交互场景） |
| `-q, --quiet` | 减少非必要输出 |
| `--local` | 使用本地模拟资源（项目开发时） |

## A. 认证

```bash
cf auth whoami            # 实测：JSON 含 authenticated / email / accounts[]
cf auth login             # 浏览器 OAuth，需要用户本人操作
cf auth logout
cf auth scopes [product]  # 实测：按产品列出 OAuth 授权范围，403 时先查这个
cf auth list              # 认证档列表
cf auth create <name>     # 新建或重新认证一个档
cf auth activate <name> [dir]   # 把档绑定到目录
cf auth deactivate [dir]
cf auth delete <name>
```

凭据与 wrangler 共享，Windows 位置：`C:\Users\<user>\AppData\Roaming\xdg.config\cloudflare\config\default.json`。不要读取或输出其中的令牌内容。

## B. 域名与 DNS

```bash
cf zones list                               # 实测
cf zones get -z example.com                 # 单个 zone 详情
cf dns records list -z example.com          # 实测，默认分页，总数看 stderr 的 total_count
cf dns records list -z example.com --type CNAME --name-contains api --per-page 100
cf dns records get <记录ID> -z example.com
cf dns records export -z example.com        # 导出 BIND 格式，改动前可先备份
```

写操作只能用 `--body` 传记录内容（实测 dry-run）：

```bash
# 新建：name 写子域名前缀或完整域名均可；ttl=1 表示自动
cf dns records create -z example.com --dry-run \
  --body '{"type":"A","name":"api","content":"192.0.2.1","proxied":true,"ttl":1,"comment":"说明"}'

# 局部修改（PATCH，只改传入的字段）
cf dns records edit <记录ID> -z example.com --body '{"content":"192.0.2.2"}'

# 整条覆盖（PUT，未传字段会被清掉，一般用 edit）
cf dns records update <记录ID> -z example.com --body '{...完整记录...}'

# 删除（实测 dry-run：DELETE /zones/<zone>/dns_records/<ID>）
cf dns records delete <记录ID> -z example.com
```

- 批量改动：`cf dns records bulk-apply -z example.com --posts @new.json --patches @patch.json --deletes @del.json`。执行顺序固定为 deletes → patches → puts → posts；同一事务提交，但全球生效不是原子的。
- 导入：`cf dns records import`（BIND 文件）。
- 同名下 A/AAAA 与 CNAME 不能共存；NS 记录不能和其他类型同名。

## C. Workers 开发与部署

```bash
cf init [目录]            # 新建项目；非交互时必须给目录，已有文件的目录会自动接入配置
cf init ./my-worker --package-manager pnpm
cf dev                    # 本地开发服务器（优先调用框架自带 dev 命令）
cf build                  # 构建
cf deploy --dry-run       # 构建并检查，不上传
cf deploy [--message "说明"] [--tag v1]   # 部署 Worker / 静态站 / 全栈应用
cf deploy ./dist          # 纯静态资源目录直接部署
cf migrate --dry-run      # wrangler 项目迁移到 cf，先看会改哪些文件；工作区不干净会拒绝
```

项目配置文件是 `cloudflare.config.ts`（替代 `wrangler.jsonc`），多环境用 `-m/--mode` 切换。

已部署 Worker 的管理：

```bash
cf workers list                     # 实测，默认每页 10 条
cf workers get <名字或ID>
cf workers versions ...             # 版本列表、详情
cf workers deployments ...          # 部署记录、流量分配（回滚用）
cf workers secrets list ...         # 列出 secret（只有名字，不返回值）
cf workers secrets update ...       # 新增/修改 secret
cf workers delete <名字>            # 删除，必须单独确认
cf observability tail               # 实时日志流
```

上面带 `...` 的子命令参数以 `--help` 为准。

## D. Workers 路由与自定义域名

rc.6 没有单独的路由/自定义域名命令（`cf cli search` 搜不到 `workers routes`）。做法：

- 在 `cloudflare.config.ts` 里声明路由或自定义域名，`cf deploy` 时一起生效；只改触发器时用 `cf workers triggers deploy`。
- 查看现有绑定：`cf workers list` 每条结果的 `references.domains[]`（含 hostname 和 zone_name）。
- 注意：已有 CNAME 记录的主机名不能直接设为 Worker 自定义域名，需先删 CNAME。
- 配置写法用 `cf docs search "workers custom domains"` 查官方文档。

## E. 存储

**KV**

```bash
cf kv namespaces list                                    # 实测
cf kv keys list --namespace-id <ID> [--prefix user:] [--limit 100]   # 翻页用 --cursor
cf kv keys get <键名> --namespace-id <ID>
cf kv keys put <键名> --namespace-id <ID> --body '值' [--expiration-ttl 3600]
cf kv keys put <键名> --namespace-id <ID> --file ./value.json
cf kv keys delete <键名> --namespace-id <ID>
cf kv keys bulk-put / bulk-get / bulk-delete ...         # 批量
```

键名含 `:`、`!`、`%` 等特殊字符时需要 URL 编码；`--expiration-ttl` 最小 60 秒。

**R2**

```bash
cf r2 buckets list                                       # 实测
cf r2 objects put <对象键> --bucket-name <桶> --file ./a.png [--content-type image/png]
cf r2 objects get <对象键> --bucket-name <桶>
cf r2 buckets domains custom list ...                    # 桶绑定的自定义域名
```

`r2 objects put` 单个文件上限 300 MB，更大的文件用 S3 兼容 API（如 rclone）。对象键里的 `/` 原样写，不要编码。

**D1**

```bash
cf d1 list                                               # 实测；数据库 ID 字段名是 uuid
cf d1 query <UUID> --sql "SELECT name FROM sqlite_master WHERE type='table'"
cf d1 query <UUID> --sql "SELECT * FROM users WHERE id = ?" --params 42
cf d1 query <UUID> --batch @queries.json                 # [{"sql": "...", "params": [...]}]
cf d1 migrations list ...                                # 列出未应用的迁移，不执行
```

写入或删除数据的 SQL 同样按写操作流程先确认。

## F. 安全：IP 封禁与 WAF

**IP Access 规则**（实测 dry-run）

```bash
cf firewall access-rules list -z example.com
cf firewall access-rules create -z example.com \
  --configuration-target ip --configuration-value 192.0.2.1 \
  --access-rule-mode block --notes "恶意扫描"
cf firewall access-rules delete <规则ID> -z example.com
```

- 不加 `-z` 时规则作用于整个账号下所有 zone。
- `--configuration-target`：`ip` / `ip6` / `ip_range`（IPv4 只支持 /16、/24）/ `asn` / `country`（两位国家代码）。
- `--access-rule-mode`：`block` / `challenge` / `js_challenge` / `managed_challenge` / `whitelist`。

**WAF 自定义规则**（ruleset 引擎）

```bash
cf rulesets entrypoint get http_request_firewall_custom -z example.com
```

- 返回 `[10003] could not find entrypoint ruleset ... 404`（实测）表示还没有自定义规则。此时用 `cf rulesets entrypoint update http_request_firewall_custom -z example.com --body @rules.json` 建立入口规则集。
- 已有规则集时，往里加单条规则：`cf rulesets rules create <ruleset-id> -z example.com --body @rule.json`；`--validate-only` 只校验不保存。
- 规则体结构用 `cf schema rulesets rules create` 和 `cf docs search "waf custom rules api"` 确认后再写。

## G. 缓存

```bash
# 实测 dry-run；请求体五选一
cf cache purge -z example.com --body '{"files":["https://example.com/app.js"]}'
cf cache purge -z example.com --body '{"prefixes":["example.com/static/"]}'
cf cache purge -z example.com --body '{"hosts":["img.example.com"]}'
cf cache purge -z example.com --body '{"tags":["v2"]}'
cf cache purge -z example.com --body '{"purge_everything":true}'   # 全站，必须单独确认
```

- 返回 `success: true` 只代表请求被接受，不代表内容真的被删。验证方法：请求该 URL，看响应头 `CF-Cache-Status` 是否为 `MISS`。
- 想保留缓存、让 Cloudflare 回源校验而不是直接删除时，用 `cf cache invalidate`。
- 单次可提交的条目数和频率受套餐限制。

## H. Tunnel

```bash
cf tunnels list                                   # 实测，含 connections[]（在线连接）
cf tunnels get <tunnel-id>
cf tunnels create --name <名字> --config-source cloudflare   # 远程管理（推荐）；local 为本地 YAML 管理
cf tunnels token get <tunnel-id>                  # 取 cloudflared 接入令牌，属于敏感信息，不要回显到日志
cf tunnels config update <tunnel-id> --body @ingress.json    # 远程管理隧道的 ingress（主机名 → 内网服务）
cf tunnels run [tunnel]                           # 用 cf 自带的 cloudflared 运行隧道
cf tunnels quick-start http://localhost:8080      # 临时 trycloudflare.com 地址，cf 退出即失效
cf tunnels tail [tunnel-id]                       # 远程 cloudflared 日志
cf tunnels delete <tunnel-id>                     # 先确认没有在线连接，必须单独确认
```

公网主机名指向隧道还需要一条 CNAME 记录：`<tunnel-id>.cfargotunnel.com`，用 B 节的 DNS 命令创建。

## I. Zero Trust Access

```bash
cf zero-trust access applications list            # 实测
cf zero-trust access applications create ...      # 把子域名纳入 Access 保护
cf zero-trust access policies create --name <名字> --decision allow --include '<规则JSON>' ...
cf zero-trust access rule-groups create ...       # 可复用的用户组
```

策略条件（邮箱、邮箱域、IP 段、国家、Service Token 等）写在 `--include` / `--require` / `--exclude` 里，结构用 `cf schema zero-trust access policies create` 查。

## J. API Token

### 权限组查询

```bash
cf user tokens permission-groups list      # 全量权限组（id / name / scopes）
```

同名权限组用 `scopes` 区分：`com.cloudflare.api.account` 是账号级，`com.cloudflare.api.account.zone` 是 zone 级。Zero Trust Access 应用等用账号级组。

### 常用权限组 ID

权限组 ID 是 Cloudflare 全局固定值，建议使用前用上面的命令复核。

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
| Access Apps and Policies Read / Write（账号级） | `7ea222f6d5064cfa89ea366d7c1fee89` / `1e13c5124ca64b72b1969a67e8829049` |
| Cloudflare Tunnel Read / Write | `efea2ab8357b47888938f101ae5e053f` / `c07321b023e944ff818fec44d8203567` |
| Account Analytics Read / Analytics Read | `b89a480218d04ceb98b4fe57ca29dc1f` / `9c88f9c5bce24ce7af9a958ba9c504db` |

### 创建 Token

策略写进文件再用 `@` 引用，避免 shell 转义问题。临时文件放 `D:/tmp/<任务>/`，用完删除。

```json
[{
  "name": "<策略名>",
  "effect": "allow",
  "resources": { "com.cloudflare.api.account.<账号ID>": "*" },
  "permission_groups": [ {"id": "<组ID>"}, {"id": "<组ID>"} ]
}]
```

```bash
cf user tokens create --name "<Token名>" --policies @D:/tmp/cf-token/policies.json --dry-run
cf user tokens create --name "<Token名>" --policies @D:/tmp/cf-token/policies.json \
  [--expires-on 2027-01-01T00:00:00Z] [--condition-request-ip-in 203.0.113.0/24]
```

成功响应里的 `value` 是 Token 明文，只返回这一次。直接交给用户保存或写入用户指定的位置，不要写进仓库或日志。

### 已知限制（2026-10 实测记录）

1. `resources` 写 `com.cloudflare.api.zone.*` 或具体 zone ID 会报 `[1001] ... not a supported resource type`。所有权限组都挂在账号资源上。
2. `cf user tokens update/delete` 返回 `[9109] 403`：OAuth 登录没有这项权限。要改权限只能新建 Token、替换引用，再让用户在控制台手动删除旧 Token。
3. `cf accounts tokens create` 同样 403，用 `cf user tokens create`。

## K. Analytics

rc.6 没有直接给出「某域名流量概览」的命令，按需求选：

- `cf sql query "<SQL>" --scope-zone <32位zone ID>`：对 Cloudflare 分析数据集执行 SQL，支持 `--time-since` / `--time-until`，末尾可加 `FORMAT JSON`。可用数据集和字段先用 `cf docs search "sql analytics datasets"` 查。zone ID 从 `cf zones get -z example.com` 的 `id` 字段拿。
- `cf analytics query summary|timeseries|top-n <dataset>`：Zero Trust 数据集（如 `access-logins`、`gateway-http`、`gateway-dns`）。
- `cf analytics latency get -z example.com`：Argo 延迟数据，需要开通 Argo。
- 都不满足时用 GraphQL Analytics API：`cf docs search "graphql analytics zone requests"`。

## L. 域名注册（会扣费）

```bash
cf registrar registrations search --query "关键词或域名"    # 候选域名和价格，结果来自缓存，不保证准确
cf registrar registrations check ...                       # 实时查询是否可注册和价格
cf registrar registrations create <域名> --contacts @contacts.json --dry-run
```

正式注册前必须把域名、年限、价格发给用户确认，用户明确同意后才去掉 `--dry-run`。只有 check 返回 `registrable: true` 的非溢价域名能通过 API 注册。

## M. Zone 设置

```bash
cf zones settings get <设置名> -z example.com             # 实测：如 always_use_https 返回 {"id","value","editable"}
cf zones settings edit <设置名> -z example.com --body '{"value":"on"}'   # 实测 dry-run：PATCH .../settings/<设置名>
```

常用设置名：`always_use_https`、`ssl`（off / flexible / full / strict）、`min_tls_version`、`automatic_https_rewrites`、`brotli`、`development_mode`、`security_level`、`browser_cache_ttl`。`editable: false` 表示当前套餐不能改。

## 网络代理（国内环境）

```bash
export http_proxy=http://127.0.0.1:7891 https_proxy=http://127.0.0.1:7891   # 端口按本机代理调整
```
