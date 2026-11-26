---
name: cloudflare-cf-skill
description: 使用 Cloudflare 官方 `cf` CLI 管理 Cloudflare 资源：域名与 DNS 记录、Workers 开发部署、KV/R2/D1 存储、IP 封禁与 WAF 规则、缓存清除、Tunnel、Zero Trust Access、API Token、域名注册、zone 设置。用户提到 cf 命令、Cloudflare/CF、CDN、域名解析/DNS、Workers、封 IP、WAF、清缓存、Tunnel、D1、R2、KV、Zero Trust、Access、CF API Token、买域名，或需要在终端/脚本里操作 Cloudflare 时使用本技能，即使用户没说"用 cf 命令"。
---

# Cloudflare cf CLI 技能

本文命令基于 `cf 1.0.0-rc.6` 实测（2026-11）。`cf` 仍是预发布版，命令名可能变化；本文没写到的操作按「找命令」流程现查。

## 前置检查

```bash
python scripts/check_cf.py   # 输出 JSON：installed / version / authenticated / email / accounts
```

- **未安装**：`pnpm add -g cf --allow-build=workerd`（用 npm 则 `npm i -g cf`）。`--allow-build=workerd` 让 `cf dev` 依赖的 workerd 跑完安装脚本，漏掉会导致 `cf dev` 起不来。
- **未登录**：让用户在终端执行 `! cf auth login`（浏览器 OAuth，需要本人操作）。`cf` 与 wrangler 共用登录凭据，登过 wrangler 就不用再登。
- **权限不足（403）**：`cf auth scopes [product]` 查看当前登录拿到了哪些权限。

## 找命令

1. 先查 [reference.md](reference.md)，那里的命令都实测过。
2. 没有就搜：`cf cli search "<动作 + 资源类型>"`，返回 5 条候选，挑最合适的一条，不要换说法反复搜。
   - 搜索词**只写动作和资源类型**，不带域名、邮箱、账号 ID、Token 等身份信息（CLI 明确要求）。
3. 看参数：`<命令> --help`；看 API 路径和请求体结构：把开头的 `cf` 换成 `cf schema`。
4. 查官方文档：`cf docs search "<问题>"`。
5. 不要逐层 `--help` 遍历命令树，CLI 会直接拦下并提示改用 search。

## 输出与参数约定

- **stdout 是纯 JSON**，分页信息 `result_info: {...}` 单独打到 **stderr**。解析时只读 stdout；要判断是否翻页再看 stderr。
- 分页：多数 list 命令支持 `--page` / `--per-page`，部分用 `--cursor`（如 `kv keys list`）。`cf workers list` 默认每页 10 条，统计总数要看 `total_count`。
- `-z/--zone` 可以直接写域名，不必先查 zone ID。
- 写操作的参数大多只能通过 `--body '<JSON>'` 传入，或用 `--body @<文件路径>` 读文件（Windows 用 `@D:/tmp/x.json` 这种正斜杠绝对路径）。请求体字段看 `--help` 里的 Shape 说明或 Cloudflare API 文档。
- 汇报结果：用 Python 从 JSON 里提取关键字段做成表格，不贴原始长 JSON。
- 输出含中文时用 `uv run python -X utf8` 处理。

## 写操作流程（必须遵守）

适用于创建、修改、删除、清缓存、部署、注册域名等任何会改变线上状态的命令：

1. **先读现状**：用 list/get 确认目标存在、找到准确的 ID，避免改错记录。
2. **`--dry-run` 预览**：几乎所有命令都支持，输出将要发出的 HTTP 方法、URL 和请求体，不会真正执行。
3. **告诉用户**将改哪个资源、改成什么，得到确认后再执行。删除、清全站缓存、注册域名（会扣费）、删 Tunnel 这类操作必须单独确认。
4. **执行后回读**：再用 get/list 确认结果，向用户汇报。

非交互环境下，删除类命令会卡在确认提示，需要加 `-f/--force`；只在用户确认后加。

## 常用命令速查

| 任务 | 命令 |
|---|---|
| 当前登录身份 | `cf auth whoami` |
| 列出域名 | `cf zones list` |
| 列出 DNS 记录 | `cf dns records list -z example.com [--type A] [--name-contains api]` |
| 新建 DNS 记录 | `cf dns records create -z example.com --body '{"type":"A","name":"api","content":"192.0.2.1","proxied":true,"ttl":1}'` |
| 修改 / 删除记录 | `cf dns records edit <记录ID> -z example.com --body '{...}'` / `cf dns records delete <记录ID> -z example.com` |
| 列出 Workers | `cf workers list` |
| 部署当前项目 | `cf deploy`（先 `cf deploy --dry-run` 构建并检查） |
| KV / R2 / D1 列表 | `cf kv namespaces list` / `cf r2 buckets list` / `cf d1 list` |
| D1 执行 SQL | `cf d1 query <数据库UUID> --sql "SELECT ..."` |
| 封禁 IP | `cf firewall access-rules create -z example.com --configuration-target ip --configuration-value 192.0.2.1 --access-rule-mode block --notes "原因"` |
| 清指定 URL 缓存 | `cf cache purge -z example.com --body '{"files":["https://example.com/a.js"]}'` |
| Tunnel 列表 | `cf tunnels list` |
| 读 / 改 zone 设置 | `cf zones settings get always_use_https -z example.com` / `cf zones settings edit always_use_https -z example.com --body '{"value":"on"}'` |

各模块的完整用法、Token 模板、权限组 ID 见 [reference.md](reference.md)。

## 已知坑

- **旧命令名已失效**：`cf dns-records ...` 会报 `Unknown command`，正确写法是 `cf dns records ...`。DNS 新建记录不支持 `--type/--name` 这类参数，只能用 `--body`。
- **Workers 路由 / 自定义域名**：rc.6 没有单独的 `cf workers routes` 命令。路由写在项目的 `cloudflare.config.ts` 里，随 `cf deploy` 生效，或用 `cf workers triggers deploy` 单独应用。现有绑定可以在 `cf workers list` 结果的 `references.domains` 里看到。
- **WAF 自定义规则**：`cf rulesets entrypoint get http_request_firewall_custom -z <域名>` 返回 `[10003] ... 404` 表示该域名还没有任何自定义规则，不是命令错误。
- **API Token**：wrangler/cf 的 OAuth 登录只能新建 Token，不能修改或删除；策略里的权限组只能挂在账号资源上。详见 reference.md 的 J 节。
- **国内网络慢或超时**：执行前设置代理，如 `export http_proxy=http://127.0.0.1:7891 https_proxy=http://127.0.0.1:7891`（端口按本机代理调整）。
- **Windows 上 `cf dev` 报权限错误**：换管理员终端重试。

## 与 Cloudflare MCP 的分工

如果会话里同时有 Cloudflare MCP：日常运维（改 DNS、封 IP、清缓存、查流量）优先走 MCP，它的 Token 权限范围更明确；本地开发、部署、域名注册、认证管理走 `cf`。
