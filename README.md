# v2rayN / v2rayNG 通用路由规则

用「列表文件 + 一个构建脚本 + GitHub Actions」维护 v2ray 的路由规则：你只管改 txt 列表，
剩下的 JSON / 纯文本产物由脚本自动生成、自动提交，客户端直接订阅或复制粘贴。

生成的产物同时适配三种客户端/核心：

| 产物 | 给谁用 |
| --- | --- |
| `dist/v2rayN-routing.json` | v2rayN「路由设置 → 添加规则集 → 导入规则」（支持 URL，自动更新） |
| `dist/v2rayNG-block.txt`、`v2rayNG-proxy.txt`、`v2rayNG-direct.txt` | v2rayNG 自定义规则，复制内容手动粘贴（v2rayNG 不支持 URL 导入） |
| `dist/v2rayNG-custom-rules.json` | 完整的 `routing.rules` 规则数组，给 v2rayNG 新版的规则列表或改完整配置用 |
| `dist/xray-routing.json` | Xray / V2Ray 核心的 `routing` 片段，给自建服务端、Xray 客户端用 |
| `dist/URLS.txt` | 上面所有地址 + 本次统计，客户端里要填的链接都从这里复制 |

## 目录结构

```
.
├── config.json                 # 构建参数（域名解析策略、兜底出站等）
├── lists/                      # ★ 你平时只改这里
│   ├── preset.txt              #   “绕过大陆 + 私有地址 + 公共 DNS”，只写进 v2rayN / Xray 产物
│   ├── block.txt               #   阻止
│   ├── proxy.txt               #   代理
│   └── direct.txt              #   直连
├── extra/                      # ★ 写成列表单行表达不了的规则放这里
│   ├── block.json
│   ├── proxy.json
│   └── direct.json
├── scripts/build.py            # 构建脚本，只用标准库，Python 3.9+
├── .github/workflows/build.yml # 推送后自动生成并提交 dist/
├── dist/                       # 生成结果，不要手改
└── docs/                       # 使用说明与语法表
```

## 快速开始

1. **Fork 或新建仓库**，把本目录整个推上去，默认分支用 `main`。
2. 打开仓库 **Settings → Actions → General**，把 *Workflow permissions* 设为 **Read and write permissions**
   （否则 Actions 无法把生成结果提交回来）。
3. 改 `lists/*.txt` 或 `extra/*.json`，提交。Actions 会自动跑
   `python scripts/build.py --strict`，然后把 `dist/` 提交回来。
4. 打开 `dist/URLS.txt`，里面已经填好全部地址（CI 里会从 `GITHUB_REPOSITORY` 自动读取仓库名；
   本地想生成带自己地址的 URLS，就把 `config.json` 的 `repo` 填成 `你的用户名/仓库名`）。
5. 按下面的说明去客户端里配置：
   - [docs/v2rayN-使用说明.md](docs/v2rayN-使用说明.md)
   - [docs/v2rayNG-使用说明.md](docs/v2rayNG-使用说明.md)
   - 写法详见 [docs/列表语法.md](docs/列表语法.md)，坑都在 [docs/常见问题.md](docs/常见问题.md)

本地也可以用：`python scripts/build.py`（生成）、`--check`（只检查是否最新）、`--strict`（警告也算错误）。

## 列表文件与你的命名对应关系

你之前举例用的 `my-direct-list.txt` / `my-proxy-list.txt` / `my-block-list.txt`，
在本仓库里就是按「规则组」命名的那三个文件，内容格式完全一样，只是名字更短：

| 你的叫法 | 本仓库实际文件 |
| --- | --- |
| `my-block-list.txt` | `lists/block.txt` |
| `my-proxy-list.txt` | `lists/proxy.txt` |
| `my-direct-list.txt` | `lists/direct.txt` |

想换成自己的名字也可以：改 `lists/` 下的文件名，同时改 `scripts/build.py` 里的
`GROUP_ORDER`（顺序就是优先级顺序）。

## 规则组顺序与优先级

固定为 **阻止 → 代理 → 直连**，越靠前越先匹配，命中即停。

- 直连排在最后，所以 `preset.txt` 里的 `geosite:cn` / `geoip:cn` 不会盖掉 `proxy.txt` 里
  显式写出的域名 —— 想让某个国内域名走代理，把它写进 `proxy.txt` 就行。
- 阻止排最前，`extra/block.json` 里那条「拦 UDP 443」才能挡住 QUIC，否则 QUIC 可能
  绕过你写的 TCP 代理规则。
- `preset.txt` 的条目只写进 v2rayN 与 Xray 产物。v2rayNG 里这部分由 App 自己的
  「预定义规则 → 绕过局域网及大陆地址」负责，所以粘贴文件里不含它们；重复加反而会打乱优先级。

## 域名解析策略：AsIs 还是 IPIfNonMatch

`config.json` 的 `domainStrategy` 决定**待访问的域名在路由阶段会不会被本地解析成 IP**。
本项目默认 `AsIs`，理由是它 **DNS 泄露最少、首次连接也最快**；代价写在下面，是否换成
`IPIfNonMatch` 由你按自己的网络环境决定。

| | `AsIs`（默认） | `IPIfNonMatch` |
| --- | --- | --- |
| 域名规则（`domain:` / `geosite:`） | 生效 | 生效 |
| 域名没被任何域名规则命中时 | **不解析**，直接按域名交给已选出的出站 | 本地解析成 IP 后再匹配一遍 |
| IP 规则（`geoip:` / 裸 IP）能否匹配域名目标 | 不能 | 能 |
| 走代理的域名由谁解析 | 代理服务器那一侧 | 可能先在本地解析过 |
| 首次连接延迟 | 更低 | 略高（多一次解析） |
| DNS 泄露面 | 基本没有 | 有 |

**`AsIs` 为什么更安全也更快**：本机一个 DNS 查询都不发，走代理的域名原样交给出站，
由对端解析。没有本地查询，就没有能被旁路观察、被投毒或被拿来做指纹的解析流量，
同时省掉「先解析、再匹配」这一跳。

**`AsIs` 的代价**：IP 规则匹配不到域名目标，于是只进 `geoip:cn`、没被 `geosite:cn` 收录的
国内站点会落到兜底规则走代理 —— 能打开，但更慢也更费流量；想用「某个国内 IP 段直连」
做例外，在 `AsIs` 下对域名访问无效，得改写成域名规则。

**两种策略都不用改列表**：`lists/preset.txt` 对每一类直连需求都备了「域名 + IP」两份 ——
中国大陆 `geosite:cn` + `geoip:cn`、局域网 `geosite:private` + `geoip:private`、
中国公共 DNS 的 5 个域名 + 35 个 DNS 服务器 IP。所以选 `AsIs` 时靠域名那份生效，
选 `IPIfNonMatch` 时两份互补。

**怎么切**：改 `config.json` 的 `domainStrategy`，重跑 `python scripts/build.py`。
`dist/xray-routing.json` 会带上新值。注意客户端的「域名解析策略」下拉框是客户端自己的设置，
要**单独再设一遍并保持一致**，否则界面上的值会盖过文件里的。

完整取舍见 [docs/常见问题.md](docs/常见问题.md#域名解析策略该选-asis-还是-ipifnonmatch)。

## 两条规则不能塞进一行怎么办

列表里一行只对应一条 V2Ray 规则，而 V2Ray 里同一条规则内的多个条件是 **「与」** 关系
（比如「域名是 a.com 且 端口是 443」）。所以像「阻止 UDP 443（QUIC）」「按进程/协议直连」
这种写法，放进 `extra/*.json`：

```json
{
  "before": [
    { "network": "udp", "port": "443", "remarks": "阻止 QUIC" }
  ],
  "after": []
}
```

`before` 插在该规则组列表条目的前面，`after` 插在后面；文件名决定默认 `outboundTag`
（`extra/block.json` 里不写出站就是 `block`）。字段白名单和校验规则见
[docs/列表语法.md](docs/列表语法.md#extra-规则的写法)。

## 为什么产物是确定的

脚本不写时间戳、不随机排序、不按字典重排你的条目。内容没变时 CI 不会产生提交，
`--check` 也才能用来判断产物是否最新。
