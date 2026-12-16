# v2rayN 使用说明

v2rayN 支持用 URL 订阅规则集，改完列表只要在客户端里更新一下就行。

## 一、拿地址

打开仓库里的 `dist/URLS.txt`，复制 **v2rayN 规则集地址** 那一条，形如：

```
https://cdn.jsdelivr.net/gh/你的用户名/你的仓库名@main/dist/v2rayN-routing.json
```

jsDelivr 打不开时，改用同一文件里的 GitHub 原始地址
（`https://raw.githubusercontent.com/.../v2rayN-routing.json`）。

## 二、导入

1. 打开 v2rayN，菜单 **设置 → 路由设置**（老版本是一个「高级路由」窗口）。
2. 勾选 **启用高级路由** 一类的开关。注意：一旦启用，v2rayN 内置的
   「绕过大陆、局域网」预设就不再起作用了 —— 本项目已经把这些条目放进
   `lists/preset.txt` 一起生成，所以不需要你再手动补。
3. 点 **添加规则集** → **导入规则**，把 URL 粘进去，确定。
   列表里会出现一条规则集，名称可以自己改。
4. 想刷新就在规则集上右键选 **更新**（或重新导入一次），
   v2rayN 会拉取最新内容；不需要重建整个节点配置。
5. **域名解析策略** 按需选，默认与 `config.json` 里的 `AsIs` 保持一致：
   - `AsIs`：不在本地解析域名，DNS 泄露面最小、首次连接更快；代价是 `geoip:` 规则
     匹配不到域名目标，没被 `geosite:cn` 收录的国内站点会走兜底代理；
   - `IPIfNonMatch`：域名规则没命中时本地解析再匹配 IP 规则，能兜住上面那种站点，
     代价是多一次本地 DNS 查询（有泄露）。

   两种策略都能直接用本项目的产物，因为 `preset.txt` 对每类直连需求都写了「域名 + IP」两份。
   完整取舍见 [常见问题.md](常见问题.md#域名解析策略该选-asis-还是-ipifnonmatch)。
   注意这个下拉框是客户端自己的设置，改了 `config.json` 之后两边要对齐。

## 三、顺序不要打乱

规则集在界面上的位置就是它的优先级。本项目的产物已经按
**阻止 → 代理 → 直连** 排好，导入后整块按这个顺序生效，不要把它拆开或塞进别的规则中间。
如果你自己还有手写的单条规则：写在规则集 **下面** 的优先级更低，写在上面则更高。

## 四、产物里有哪些字段

- `remarks`：中文说明，例如「代理 domain:openai.com」，只在 v2rayN 里显示，方便排查。
  不想要的话把 `config.json` 的 `includeRemarks` 改成 `false`。
- `outboundTag`：`block` / `proxy` / `direct`，对应 v2rayN 里的阻止、代理、直连。
- 最后一条是兜底规则（`defaultOutbound`，默认 `proxy`）：以上都没命中就走代理。
  不想要兜底就把 `config.json` 的 `defaultOutbound` 改成空字符串 `""`。

## 五、验证是否生效

1. 找一条 `lists/proxy.txt` 里的域名（比如 `openai.com`）访问一下，能通说明代理规则生效；
2. 访问一个国内站点，能直连说明 `preset.txt` 生效；
3. 在 **设置 → 参数设置 → 日志** 里把日志等级调到 info，日志里能看到命中的规则。

## 六、常见问题

- **导入报 JSON 格式错误**：确认复制的是 `dist/v2rayN-routing.json`，
  而不是 `URLS.txt` 或 `v2rayNG-*.txt`。
- **更新后规则没变**：jsDelivr 有缓存，等几分钟；急的话用 raw.githubusercontent.com 地址。
  仓库维护者可以打开 `https://purge.jsdelivr.net/` 主动刷新。
- **私有仓库**：raw 与 jsDelivr 都需要令牌或无法访问，建议把规则仓库设为公开。
