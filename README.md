# smy-skills

sproutai（萌小芽）agent 技能集合——给 AI 编程助手装的"可插拔能力包"。每个子目录是一个独立 skill，按 [Agent Skills](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview) 规范组织（`SKILL.md` + 可选 `reference.md` / `scripts/`），可被 sprout、Claude Code 及任何支持 skills 机制的 agent 加载。

## 技能清单

| Skill | 用途 | 语言 |
|---|---|---|
| `cloudflare-cf-skill` | Cloudflare 官方 `cf` CLI 全操作：认证、DNS、Workers 开发部署、KV/R2/D1、WAF、Tunnel、Zero Trust、API Token 模板（含权限组 ID 速查） | 中文 |
| `github-gh-skill` | GitHub CLI（`gh`）：认证、仓库、Issue、PR、Actions、Release、API/GraphQL 查询 | 中文 |
| `gitea-tea-skill` | Gitea `tea` CLI + API：私有 Gitea 实例的仓库、Issue、PR、Release 管理 | 中文 |
| `linux-ssh-operator-skill` | SSH 服务器运维：远程命令、systemd/journalctl、scp/rsync、别名免密、隧道/跳板/端口转发 | 中文 |
| `binance-price` | 币安现货与 U 本位合约实时行情获取与展示（纯公开接口，无需密钥） | 中/英 |
| `command-help-zh-skill` | 把任意 CLI 的 `--help` 生成中文翻译 + 高亮的可执行 `<command>-help` 脚本 | 中文 |
| `cli-docs-skills/cli-docs` | 把任意 CLI 全部子命令整理成结构化中文 Markdown 文档 | 中文 |
| `mengya-mail-skill` | 萌芽邮箱 API：发邮件、列邮件、读邮件、附件处理 | 中文 |
| `quark-sign-skill` | 夸克网盘每日自动签到（凭据放本地 config，不入库） | 中文 |

另通过 `.lnk` 引用了几个装在 agent 全局目录的技能：`binance-cli`、`hyperliquid-cli`、`polymarket-cli`、`predict-fun-cli`、`mengya-rag-skill`（交易类 CLI 的密钥均在用户 home 独立配置，技能内不含任何凭据）。

## 安装使用

把需要的 skill 目录复制进你 agent 的 skills 目录即可：

```bash
# sprout / sproutai CLI（全局）
cp -r cloudflare-cf-skill  <sprout-cli>/agents/.sproutai/agent/skills/

# Claude Code（全局）
cp -r cloudflare-cf-skill  ~/.claude/skills/

# 项目级（任意 agent）
cp -r cloudflare-cf-skill  <项目>/.claude/skills/
```

重载/重启会话后，对 agent 说相关需求（如"帮我清一下 smyhub.com 的缓存"）即自动触发。

## 目录约定

```
<skill-name>/
├── SKILL.md      # 必须：frontmatter(name+description) + 主流程，建议 <500 行
├── reference.md  # 可选：详细命令参考（渐进披露，按需加载）
└── scripts/      # 可选：跨平台检测/辅助脚本（优先零依赖 Python）
```

新增 skill 建议参考 anthropics/skills 的 `skill-creator`：description 写清楚"做什么 + 什么时候触发"，正文精简、细节下沉到 reference。

## ⚠️ 安全红线

- **任何密钥 / Token / Cookie / 私钥 / 会话凭据一律不入库**：代码里引用环境变量，真实配置放 `config.json`（本地）并仿照 `config.json.example` 提供脱敏模板
- `.gitignore` 已兜底：真实凭据配置、`.claude/` 本地设置、`*.lnk`、`__pycache__` 等不会被提交
- 提交前跑一轮敏感模式扫描（token / 64 位 hex / 钱包地址 / 助记词 / 私钥头），确认新增行干净再 push

## 同步远端

```
origin → https://github.com/shumengya/smy-skills   （主）
gitea  → git.shumengya.top:shumengya/smy-skills    （内网镜像）
```

推送：`git push origin main && git push gitea main`（内网/直连慢时走代理 `127.0.0.1:7891`）。
