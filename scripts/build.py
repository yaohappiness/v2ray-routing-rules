#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 lists/ 与 extra/ 里的规则编译成 v2rayN / v2rayNG / Xray 可直接使用的文件。

用法：
    python scripts/build.py            生成 dist/ 下的全部产物
    python scripts/build.py --check    只检查产物是否最新，不一致时返回码 1
    python scripts/build.py --strict   把警告当作错误，有警告就返回码 1
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIST_DIR = ROOT / "lists"
EXTRA_DIR = ROOT / "extra"
DIST_DIR = ROOT / "dist"
CONFIG_FILE = ROOT / "config.json"

# 规则组顺序固定：阻止 → 代理 → 直连。
# 越靠前的规则优先级越高，所以直连排最后：proxy.txt 里显式写出的域名
# 才能覆盖 preset.txt 里的 geosite:cn / geoip:cn。
GROUP_ORDER = ("block", "proxy", "direct")
GROUP_LABEL = {"block": "阻止", "proxy": "代理", "direct": "直连"}

# lists/preset.txt 属于哪个规则组（放在该组最后）
PRESET_GROUPS = ("direct",)

DEFAULT_CONFIG = {
    "domainStrategy": "AsIs",
    "domainMatcher": "hybrid",
    "defaultOutbound": "proxy",
    "includeRemarks": True,
    "v2rayngTrailingComma": True,
    "repo": "",
}

DOMAIN_STRATEGIES = ("AsIs", "IPIfNonMatch", "IPOnDemand")
DOMAIN_MATCHERS = ("hybrid", "linear")

DOMAIN_KINDS = ("domain", "full", "keyword", "regexp", "geosite")
IP_KINDS = ("geoip",)
KNOWN_KINDS = DOMAIN_KINDS + IP_KINDS + ("ext",)

MATCH_KEYS = ("domain", "ip", "port", "network", "source", "user", "inboundTag", "protocol")
LIST_KEYS = ("domain", "ip", "source", "user", "inboundTag", "protocol")
OUTBOUND_TAGS = ("proxy", "direct", "block")
NETWORKS = {"tcp", "udp"}

GEO_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
DOMAIN_RE = re.compile(
    r"^[A-Za-z0-9_](?:[A-Za-z0-9_-]*[A-Za-z0-9_])?"
    r"(?:\.[A-Za-z0-9_](?:[A-Za-z0-9_-]*[A-Za-z0-9_])?)*$"
)
NUMERIC_RE = re.compile(r"^[0-9][0-9.]*$")
PORT_RE = re.compile(r"^[0-9]+(?:-[0-9]+)?(?:,[0-9]+(?:-[0-9]+)?)*$")
BAD_DOMAIN_CHARS = " \t/*?#:@[],;\\"


class BuildError(Exception):
    """配置写错时抛出，main 里统一转成中文提示。"""


# --------------------------------------------------------------------------
# 解析：一行文本 → {"domain": [...]} 或 {"ip": [...]}
# --------------------------------------------------------------------------

def strip_comment(line: str) -> str:
    """去掉注释。# 出现在行首或空白之后才算注释，前面加反斜杠 \\# 保留字面井号。"""
    out = []
    i = 0
    size = len(line)
    while i < size:
        ch = line[i]
        if ch == "\\" and i + 1 < size and line[i + 1] == "#":
            out.append("#")
            i += 2
            continue
        if ch == "#":
            if not out or out[-1].isspace():
                break
            out.append(ch)
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out).strip()


def check_domain(value: str, origin: str) -> str:
    if not value:
        raise BuildError(f"{origin}：域名为空")
    if value.startswith("*."):
        raise BuildError(f"{origin}：不支持通配符 {value}，请改为 domain:{value[2:]}")
    for ch in BAD_DOMAIN_CHARS:
        if ch in value:
            raise BuildError(f"{origin}：域名里不能出现空格、斜杠、星号、冒号等字符：{value}")
    if not DOMAIN_RE.match(value):
        raise BuildError(f"{origin}：不是合法的域名：{value}")
    if len(value) > 253:
        raise BuildError(f"{origin}：域名太长：{value}")
    return value.lower()


def check_geo(value: str, origin: str, allow_attribute: bool) -> str:
    if not value:
        raise BuildError(f"{origin}：geosite / geoip 后面必须写分类名，例如 geosite:cn")
    parts = value.split("@")
    if len(parts) > 2:
        raise BuildError(f"{origin}：最多只能有一个 @ 属性：{value}")
    if len(parts) == 2 and not allow_attribute:
        raise BuildError(f"{origin}：geoip 不支持 @ 属性：{value}")
    for part in parts:
        if not part:
            raise BuildError(f"{origin}：分类名不能为空：{value}")
        if not GEO_RE.match(part):
            raise BuildError(f"{origin}：分类名只能用半角小写字母、数字和 - ：{part}")
    return value


def check_port(value: str, origin: str) -> str:
    if not PORT_RE.match(value):
        raise BuildError(f"{origin}：port 写法示例 53、80,443、1000-2000：{value}")
    for chunk in value.split(","):
        for piece in chunk.split("-"):
            if not 0 < int(piece) < 65536:
                raise BuildError(f"{origin}：端口超出 1-65535：{value}")
    return value


def canonical_ip(text: str, origin: str) -> str:
    try:
        if "/" in text:
            return str(ipaddress.ip_network(text, strict=False))
        return str(ipaddress.ip_address(text))
    except ValueError:
        raise BuildError(f"{origin}：不是合法的 IP 或网段：{text}")


def classify_kind(kind: str, value: str, origin: str) -> dict:
    if kind in ("domain", "full"):
        return {"domain": [f"{kind}:{check_domain(value, origin)}"]}
    if kind == "keyword":
        if not value:
            raise BuildError(f"{origin}：keyword 后面不能为空")
        if any(ch.isspace() for ch in value):
            raise BuildError(f"{origin}：keyword 里不能有空格：{value}")
        return {"domain": [f"keyword:{value}"]}
    if kind == "regexp":
        if not value:
            raise BuildError(f"{origin}：regexp 后面不能为空")
        try:
            re.compile(value)
        except re.error as exc:
            raise BuildError(f"{origin}：正则表达式非法：{value}（{exc}）")
        return {"domain": [f"regexp:{value}"]}
    if kind == "geosite":
        return {"domain": [f"geosite:{check_geo(value, origin, True)}"]}
    if kind == "geoip":
        return {"ip": [f"geoip:{check_geo(value, origin, False)}"]}
    raise BuildError(f"{origin}：未知的规则类型 {kind}:")


def classify_ext(text: str, origin: str) -> dict:
    parts = text.split(":")
    if len(parts) != 3:
        raise BuildError(
            f"{origin}：ext 写法应为 ext:geosite.dat:分类 或 ext:geoip.dat:分类：{text}"
        )
    _, name, value = parts
    if name == "geosite.dat":
        return {"domain": [f"ext:geosite.dat:{check_geo(value, origin, True)}"]}
    if name == "geoip.dat":
        return {"ip": [f"ext:geoip.dat:{check_geo(value, origin, False)}"]}
    raise BuildError(f"{origin}：ext 只支持 geosite.dat 与 geoip.dat：{text}")


def classify(text: str, origin: str) -> dict:
    """把一行规则翻译成路由规则里的 domain / ip 字段。"""
    if not text:
        raise BuildError(f"{origin}：规则为空")
    if " " in text or "\t" in text:
        raise BuildError(f"{origin}：规则中不能有空格：{text}")
    if text.startswith("."):
        return {"domain": [f"domain:{check_domain(text[1:], origin)}"]}
    head, sep, value = text.partition(":")
    if head == "ext":
        return classify_ext(text, origin)
    if head in KNOWN_KINDS:
        return classify_kind(head, value, origin)
    try:
        return {"ip": [canonical_ip(text, origin)]}
    except BuildError:
        pass
    if sep:
        if head.lower() in KNOWN_KINDS:
            raise BuildError(f"{origin}：类型名必须小写，请把 {head}: 改成 {head.lower()}:")
        raise BuildError(
            f"{origin}：看不懂这一行 {text}，可用写法见 docs/列表语法.md"
        )
    if NUMERIC_RE.match(text):
        raise BuildError(f"{origin}：看着像 IP 但格式不对：{text}")
    return {"domain": [f"domain:{check_domain(text, origin)}"]}


# --------------------------------------------------------------------------
# 读取输入
# --------------------------------------------------------------------------

def read_entries(group: str, warnings: list) -> list:
    path = LIST_DIR / f"{group}.txt"
    origin_name = f"lists/{group}.txt"
    if not path.exists():
        warnings.append(f"缺少 {origin_name}，按空列表处理")
        return []
    entries = []
    seen = {}
    text_all = path.read_text(encoding="utf-8-sig")
    for lineno, raw in enumerate(text_all.splitlines(), 1):
        text = strip_comment(raw)
        # 容忍行尾多余的英文逗号：v2rayNG 的粘贴框接受 "geosite:cn," 这种写法，
        # 从客户端复制回来时常常带着逗号，这里直接吃掉，免得报“看不懂这一行”。
        if text.endswith(",") and not text.startswith(("regexp:", "keyword:")):
            text = text.rstrip(",").rstrip()
        if not text:
            continue
        origin = f"{origin_name} 第 {lineno} 行"
        fields = classify(text, origin)
        signature = json.dumps(fields, ensure_ascii=False, sort_keys=True)
        if signature in seen:
            warnings.append(
                f"{origin}：{text} 与第 {seen[signature]} 行重复，已忽略"
            )
            continue
        seen[signature] = lineno
        entries.append((text, fields))
    return entries


def normalize_extra_rule(raw, group: str, origin: str) -> dict:
    if not isinstance(raw, dict):
        raise BuildError(f"{origin}：规则必须是 JSON 对象")
    if "type" in raw and raw["type"] != "field":
        raise BuildError(f"{origin}：type 只能是 field")
    unknown = sorted(set(raw) - set(MATCH_KEYS) - {"type", "outboundTag", "remarks"})
    if unknown:
        raise BuildError(f"{origin}：不支持字段 {'、'.join(unknown)}")
    rule = {}
    for key in MATCH_KEYS:
        if key not in raw:
            continue
        value = raw[key]
        if key in LIST_KEYS:
            if not isinstance(value, list) or not value:
                raise BuildError(f"{origin}：{key} 必须是非空数组")
            cleaned = []
            for item in value:
                if not isinstance(item, str) or not item.strip():
                    raise BuildError(f"{origin}：{key} 的每一项都必须是非空字符串")
                cleaned.append(item.strip())
            rule[key] = cleaned
        else:
            if not isinstance(value, str) or not value.strip():
                raise BuildError(f"{origin}：{key} 必须是非空字符串")
            rule[key] = value.strip()
    if not rule:
        raise BuildError(f"{origin}：规则至少需要一个匹配条件")
    if "domain" in rule and "ip" in rule:
        raise BuildError(
            f"{origin}：同一条规则里不能同时写 domain 和 ip，V2Ray 的多条件是“与”关系，请拆成两条"
        )
    for item in rule.get("domain", []):
        if "domain" not in classify(item, f"{origin} 的 domain"):
            raise BuildError(f"{origin}：{item} 不是域名类写法，不能放进 domain")
    for item in rule.get("ip", []):
        if "ip" not in classify(item, f"{origin} 的 ip"):
            raise BuildError(f"{origin}：{item} 不是 IP 类写法，不能放进 ip")
    if "port" in rule:
        rule["port"] = check_port(rule["port"], origin)
    if "network" in rule:
        parts = [p.strip() for p in rule["network"].split(",") if p.strip()]
        if not parts or any(p not in NETWORKS for p in parts):
            raise BuildError(f"{origin}：network 只能是 tcp、udp 或 tcp,udp")
        rule["network"] = "tcp,udp" if set(parts) == NETWORKS else parts[0]
    tag = raw.get("outboundTag", group)
    if tag not in OUTBOUND_TAGS:
        raise BuildError(f"{origin}：outboundTag 只能是 {'、'.join(OUTBOUND_TAGS)}")
    rule["outboundTag"] = tag
    remarks = raw.get("remarks")
    if remarks is not None:
        if not isinstance(remarks, str):
            raise BuildError(f"{origin}：remarks 必须是字符串")
        if remarks.strip():
            rule["remarks"] = remarks.strip()
    return rule


def read_extra(group: str, warnings: list) -> dict:
    path = EXTRA_DIR / f"{group}.json"
    origin_name = f"extra/{group}.json"
    empty = {"before": [], "after": []}
    if not path.exists():
        return empty
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise BuildError(
            f"{origin_name}：JSON 格式错误，第 {exc.lineno} 行第 {exc.colno} 列：{exc.msg}"
        )
    if isinstance(data, list):
        data = {"before": [], "after": data}
    if not isinstance(data, dict):
        raise BuildError(f"{origin_name}：顶层必须是含 before / after 的对象，或直接是规则数组")
    unknown = sorted(set(data) - {"before", "after"})
    if unknown:
        raise BuildError(f"{origin_name}：不支持的字段 {'、'.join(unknown)}，只能用 before 与 after")
    result = {}
    for slot in ("before", "after"):
        items = data.get(slot, [])
        if not isinstance(items, list):
            raise BuildError(f"{origin_name}：{slot} 必须是规则数组")
        rules = []
        for index, item in enumerate(items, 1):
            rules.append(normalize_extra_rule(item, group, f"{origin_name} 的 {slot} 第 {index} 条"))
        result[slot] = rules
    return result


def load_config(warnings: list) -> dict:
    config = dict(DEFAULT_CONFIG)
    if not CONFIG_FILE.exists():
        warnings.append("缺少 config.json，按默认配置生成")
        return config
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise BuildError(f"config.json：JSON 格式错误，第 {exc.lineno} 行第 {exc.colno} 列：{exc.msg}")
    if not isinstance(data, dict):
        raise BuildError("config.json：顶层必须是对象")
    unknown = sorted(set(data) - set(DEFAULT_CONFIG))
    if unknown:
        raise BuildError(f"config.json：不支持的配置项 {'、'.join(unknown)}")
    config.update(data)
    if config["domainStrategy"] not in DOMAIN_STRATEGIES:
        raise BuildError(f"config.json：domainStrategy 只能是 {'、'.join(DOMAIN_STRATEGIES)}")
    if config["domainMatcher"] not in DOMAIN_MATCHERS:
        raise BuildError(f"config.json：domainMatcher 只能是 {'、'.join(DOMAIN_MATCHERS)}")
    if config["defaultOutbound"] not in OUTBOUND_TAGS + ("",):
        raise BuildError(
            "config.json：defaultOutbound 只能是 proxy、direct、block 或空字符串（空字符串 = 不生成兜底规则）"
        )
    for key in ("includeRemarks", "v2rayngTrailingComma"):
        if not isinstance(config[key], bool):
            raise BuildError(f"config.json：{key} 必须是 true 或 false")
    if not isinstance(config["repo"], str):
        raise BuildError("config.json：repo 必须是字符串，例如 your-name/your-repo")
    return config


# --------------------------------------------------------------------------
# 组装产物
# --------------------------------------------------------------------------

def make_rule(group: str, fields: dict, remark: str = "") -> dict:
    rule = {"type": "field"}
    for key in MATCH_KEYS:
        if key in fields:
            rule[key] = fields[key]
    rule["outboundTag"] = group
    if remark:
        rule["remarks"] = remark
    return rule


def dump(data) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def without_remarks(rules: list) -> list:
    return [{k: v for k, v in rule.items() if k != "remarks"} for rule in rules]


def ng_text(entries: list, config: dict) -> str:
    suffix = "," if config["v2rayngTrailingComma"] else ""
    lines = []
    for _, fields in entries:
        values = fields.get("domain") or fields.get("ip") or []
        if len(values) != 1:
            continue
        lines.append(values[0] + suffix)
    return "\n".join(lines) + "\n" if lines else ""


def count_kinds(entries: list):
    domains = sum(1 for _, f in entries if "domain" in f)
    ips = sum(1 for _, f in entries if "ip" in f)
    return domains, ips


def repo_slug(config: dict) -> str:
    env = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if "/" in env:
        return env
    repo = config.get("repo", "").strip()
    if "/" in repo:
        return repo
    return "<你的用户名>/<仓库名>"


def urls_text(config: dict, groups: dict, preset_entries: list, v2n_count: int, ng_count: int) -> str:
    slug = repo_slug(config)
    cdn = f"https://cdn.jsdelivr.net/gh/{slug}@main/dist"
    raw = f"https://raw.githubusercontent.com/{slug}/main/dist"
    lines = [
        "# 路由规则地址与统计",
        "",
        "本文件由 scripts/build.py 自动生成，请勿手工修改。",
        "",
        "## 仓库",
        "",
        slug,
    ]
    if not slug.startswith("<"):
        lines.append(f"https://github.com/{slug}")
    lines += [
        "",
        "## v2rayN 规则集地址（支持 URL 订阅，自动更新）",
        "",
        f"{cdn}/v2rayN-routing.json",
        "",
        f"{raw}/v2rayN-routing.json",
        "（上面第一条走 jsDelivr 加速，打不开时用第二条 GitHub 原始地址）",
        "",
        "## v2rayNG 粘贴地址（复制内容后粘贴到 App 里，v2rayNG 不支持拉取 URL）",
        "",
        f"阻止：{cdn}/v2rayNG-block.txt",
        f"代理：{cdn}/v2rayNG-proxy.txt",
        f"直连：{cdn}/v2rayNG-direct.txt",
        "",
        "## 其它产物",
        "",
        f"v2rayNG 完整规则数组：{cdn}/v2rayNG-custom-rules.json",
        f"Xray / V2Ray 核心 routing 片段：{cdn}/xray-routing.json",
        "",
        "## 本次统计",
        "",
    ]
    for group in GROUP_ORDER:
        domains, ips = count_kinds(groups[group]["entries"])
        lines.append(f"- {GROUP_LABEL[group]}（lists/{group}.txt）：域名 {domains} 条，IP {ips} 条")
    domains, ips = count_kinds(preset_entries)
    lines.append(
        f"- 预置（lists/preset.txt）：域名 {domains} 条，IP {ips} 条（只写进 v2rayN 与 Xray 产物）"
    )
    for group in GROUP_ORDER:
        extra = groups[group]["extra"]
        total = len(extra["before"]) + len(extra["after"])
        lines.append(f"- 额外规则（extra/{group}.json）：{total} 条")
    lines.append(f"- 合计：v2rayN 产物 {v2n_count} 条规则，v2rayNG 产物 {ng_count} 条规则")
    lines.append("")
    return "\n".join(lines)


def build(config: dict, warnings: list):
    for path in sorted(EXTRA_DIR.glob("*.json")):
        if path.stem not in GROUP_ORDER:
            warnings.append(f"extra/{path.name} 不是已知规则组，不会被读取")

    groups = {}
    for group in GROUP_ORDER:
        entries = read_entries(group, warnings)
        extra = read_extra(group, warnings)
        rules = list(extra["before"])
        for text, fields in entries:
            rules.append(make_rule(group, fields, f"{GROUP_LABEL[group]} {text}"))
        rules.extend(extra["after"])
        groups[group] = {"entries": entries, "extra": extra, "rules": rules}

    preset_entries = read_entries("preset", warnings)
    preset_rules = [
        make_rule("direct", fields, f"直连（预置） {text}") for text, fields in preset_entries
    ]

    def collect(use_preset: bool, use_default: bool) -> list:
        rules = []
        for group in GROUP_ORDER:
            rules.extend(groups[group]["rules"])
            if use_preset and group in PRESET_GROUPS:
                rules.extend(preset_rules)
        if use_default and config["defaultOutbound"]:
            rules.append(
                {
                    "type": "field",
                    "network": "tcp,udp",
                    "outboundTag": config["defaultOutbound"],
                    "remarks": "兜底：以上规则都没命中时",
                }
            )
        return rules

    products = {}

    v2n_rules = collect(True, True)
    if not config["includeRemarks"]:
        v2n_rules = without_remarks(v2n_rules)
    products["v2rayN-routing.json"] = dump(v2n_rules)

    products["xray-routing.json"] = dump(
        {
            "domainStrategy": config["domainStrategy"],
            "domainMatcher": config["domainMatcher"],
            "rules": without_remarks(collect(True, True)),
        }
    )

    ng_rules = without_remarks(collect(False, False))
    products["v2rayNG-custom-rules.json"] = dump(ng_rules)

    for group in GROUP_ORDER:
        products[f"v2rayNG-{group}.txt"] = ng_text(groups[group]["entries"], config)

    products["URLS.txt"] = urls_text(config, groups, preset_entries, len(v2n_rules), len(ng_rules))
    return groups, preset_entries, products


def write_all(products: dict) -> list:
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    changed = []
    for name in sorted(products):
        path = DIST_DIR / name
        old = path.read_text(encoding="utf-8") if path.exists() else None
        if old != products[name]:
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(products[name])
            changed.append(name)
    return changed


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="生成 v2rayN / v2rayNG / Xray 路由规则")
    parser.add_argument("--check", action="store_true", help="只校验，不写文件；产物不一致时返回码 1")
    parser.add_argument("--strict", action="store_true", help="把警告当作错误")
    args = parser.parse_args(argv)

    warnings = []
    try:
        config = load_config(warnings)
        groups, preset_entries, products = build(config, warnings)
    except BuildError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    for text in warnings:
        print(f"警告：{text}", file=sys.stderr)

    if args.strict and warnings:
        print("严格模式：存在警告，已中止。", file=sys.stderr)
        return 1

    if args.check:
        stale = []
        for name in sorted(products):
            path = DIST_DIR / name
            old = path.read_text(encoding="utf-8") if path.exists() else None
            if old != products[name]:
                stale.append(name)
        if stale:
            print("产物已过期：" + "、".join(stale), file=sys.stderr)
            print("请运行 python scripts/build.py 重新生成。", file=sys.stderr)
            return 1
        print("产物已是最新。")
        return 0

    changed = write_all(products)

    for group in GROUP_ORDER:
        domains, ips = count_kinds(groups[group]["entries"])
        extra = groups[group]["extra"]
        print(
            f"{GROUP_LABEL[group]}：域名 {domains} 条，IP {ips} 条，"
            f"额外 {len(extra['before']) + len(extra['after'])} 条"
        )
    domains, ips = count_kinds(preset_entries)
    print(f"预置：域名 {domains} 条，IP {ips} 条")
    if changed:
        print("已更新：" + "、".join(changed))
    else:
        print("产物无变化。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
