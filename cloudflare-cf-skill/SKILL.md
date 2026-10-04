---
name: cloudflare-cf-skill
description: 使用 Cloudflare 官方 `cf` CLI（agentic CLI，覆盖 3000+ API 操作）管理 Cloudflare：认证、DNS 解析、Workers 开发与部署、KV/R2/D1 存储、WAF 防火墙规则、缓存清理、Tunnel、Zero Trust Access、API Token 创建、Analytics 查询。只要用户提到 cf 命令、Cloudflare、CF、CDN、域名解析/DNS、Workers、WAF、清缓存、Tunnel、D1、R2、KV、Zero Trust、Access、CF API Token，或需要在终端/脚本里操作 Cloudflare 资源时，都应使用本技能，即使用户没有说"用 cf 命令"。
---

# Cloudflare cf CLI 技能

## 何时启用

用户提到：`cf`、Cloudflare/CF、域名解析、Workers、WAF、清缓存、Tunnel、Zero Trust、R2/KV/D1、API Token、买域名、查流量，或需要程序化操作 Cloudflare 时，按本技能执行。

## 前置检查（一次性）

1. **检查 `cf` 是否已安装**：`cf --version`
   - 未安装则：`npm i -g cf`（2026-09-28 发布的官方 agentic CLI，替代 wrangler 的新工具）
   - 若 `cf dev` 本地开发报错，可能是 npm 拦截了 workerd 安装脚本，重装：`npm install -g --allow-scripts=workerd,workerd cf`
2. **检查登录态**：`cf auth whoami`（输出 JSON：authenticated / email / accounts）
   - 未登录执行 `cf auth login`（浏览器 OAuth，本机交互完成）
   - cf 与 wrangler **共享 OAuth 凭据**（wrangler 登录过则 cf 直接可用）
3. 需要脚本化检测时：`python scripts/check_cf.py`（Python 3.8+ 标准库）

## Agent 使用准则（cf CLI 自带的约定，务必遵守）

- **命令发现用搜索，不要嵌套 --help 链**：
  ```bash
  cf cli search "<用动词+资源描述任务>"
  ```
  返回 5 个最匹配命令的紧凑 JSON，从里面挑。
- **搜索词保持匿名**：不要在 search 里带域名、邮箱、账号 ID、Token 等任何身份信息（CLI 明确要求）。
- **查 API 请求结构**：把命令的 `cf` 前缀换成 `cf schema`，如 `cf schema zones list`。
- **JSON 是默认输出**：给 Agent 的输出自动压缩省 token，无需再加格式参数。
- **全局 flag**：`--profile <名字>` 切换认证档；`-z/--zone <域名|ID>` 指定 zone；`-q` 静默。

## 模块索引（按场景跳转）

| 模块 | 内容 |
|------|------|
| A. 认证 | `cf auth login/logout/whoami/list` |
| B. 域名与 DNS | zones 列表、DNS 记录增删改查 |
| C. Workers 开发 | `cf init/dev/build/deploy`、cloudflare.config.ts |
| D. 路由与域名绑定 | workers routes |
| E. 存储 | KV / R2 / D1 |
| F. 安全 | WAF 规则、防火墙、IP 封禁 |
| G. 缓存 | cache purge |
| H. Tunnel | 内网穿透隧道 |
| I. Zero Trust | Access 应用与策略 |
| J. API Token | 创建/管理 Token（含权限组速查） |
| K. Analytics | 流量/安全/性能数据 |

**详细命令与实战模板**见 [reference.md](reference.md)。

## A. 认证

```bash
cf auth whoami    # 当前身份+账号列表（JSON）
cf auth login     # 浏览器 OAuth 登录
cf auth list      # 认证档列表
```

## B. 域名与 DNS

```bash
cf zones list                                   # 所有 zone（含 id/name/status）
cf dns-records list -z shumengya.top            # 某域名全部记录
```
增删改：先 `cf cli search "create dns record"` 拿准确命令名，再按 `--help` 填参（各版本命令名可能微调，搜索最可靠）。

## C. Workers 开发（MCP 替代不了的部分）

```bash
cf init       # 新建项目（自动装 Vite 插件、生成 cloudflare.config.ts）
cf dev        # 本地开发服务器（Vite HMR 热更新）
cf build      # 构建
cf deploy     # 部署 Worker / 静态站
cf migrate    # wrangler 老项目迁移
```

## J. API Token（实战验证过的模板）

**关键坑**（2026-10 实测）：
1. wrangler OAuth 凭据**只能建 Token、不能改/删**（update/delete 返回 403）→ 升级权限需重建 Token + 更新引用 + 面板手删旧 Token
2. `cf user tokens create` 的 policies 里 **zone 资源类型不被支持**（报 `[1001] com.cloudflare.api.zone is not a supported resource type`）→ 正确做法：**所有 permission_groups 全挂到 account 资源**：
   ```json
   [{"name":"...","effect":"allow",
     "resources":{"com.cloudflare.api.account.<账号ID>":"*"},
     "permission_groups":[{"id":"<组ID>"},...]}]
   ```
3. 权限组 ID 查询：`cf user tokens permission-groups list`（重名组注意看 scopes 字段区分 account 级/zone 级）
4. `--policies @file.json` 传策略文件，避免 shell 转义问题

完整流程与常用权限组 ID 见 reference.md 的 J 节。

## 实战注意事项

- **大陆网络慢**：执行前 `export http_proxy=http://<代理> https_proxy=http://<代理>`（如 127.0.0.1:7891 或内网 mihomo）
- **Windows**：`cf dev` 需要管理员权限（workerd）
- **与 Cloudflare MCP 的分工**：日常运维（改 DNS/封 IP/清缓存/查流量）优先走 MCP（Token 权限边界清晰）；本地开发、部署项目、买域名、认证管理走 cf。两者互补。

## 输出规范

- 汇报结果时用表格或分组列表，长 JSON 用 python 提取关键字段再展示
- 涉及创建/删除/修改资源的操作，执行前先说明将做什么、影响哪个资源，执行后回报结果
