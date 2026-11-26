#!/usr/bin/env python3
"""cloudflare-cf-skill 前置检测脚本

检查 cf CLI 是否安装、是否已认证，输出 JSON 结果供 Agent 判断。
仅依赖 Python 3.8+ 标准库，跨平台。

用法：python check_cf.py
输出：{"installed": bool, "version": str|null, "authenticated": bool,
       "email": str|null, "accounts": [...], "tips": [...]}
"""

import json
import re
import shutil
import subprocess
import sys


def run(cmd: list, timeout: int = 30):
    """静默执行命令，返回 (成功?, stdout)"""
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=(sys.platform == "win32"),
        )
        return r.returncode == 0, r.stdout
    except (subprocess.TimeoutExpired, OSError):
        return False, ""


def main():
    result = {
        "installed": False,
        "version": None,
        "authenticated": False,
        "email": None,
        "accounts": [],
        "tips": [],
    }

    # Windows 上 cf 是 cf.cmd/cf.exe，shutil.which 检查
    exe = shutil.which("cf")
    if exe is None:
        result["tips"].append("未安装：执行 pnpm add -g cf --allow-build=workerd（或 npm i -g cf）")
        print(json.dumps(result, ensure_ascii=False))
        return

    result["installed"] = True

    # 版本（用正则提取 v 开头的版本号，避免抓到框线字符）
    ok, out = run(["cf", "--version"])
    if ok and out:
        m = re.search(r"v?\d+\.\d+\.\d+[\w.-]*", out)
        result["version"] = m.group(0) if m else None

    # 认证状态（输出 JSON）
    ok, out = run(["cf", "auth", "whoami"], timeout=60)
    if ok and out:
        try:
            start = out.index("{")
            data = json.loads(out[start:])
            result["authenticated"] = bool(data.get("authenticated"))
            result["email"] = data.get("email")
            accounts = data.get("accounts") or []
            result["accounts"] = [
                {"id": a.get("id"), "name": a.get("name")} for a in accounts
            ]
        except (ValueError, json.JSONDecodeError):
            pass

    if not result["authenticated"]:
        result["tips"].append("未认证：执行 cf auth login（浏览器 OAuth，本机交互）")

    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
