# 项目更新器（Updater）

在 Home Assistant 里把 GitHub 上的 HACS 风格项目同步进 `custom_components`，不再手工上传文件。

[![hacs_badge](https://img.shields.io/badge/Home-Assistant-%23049cdb)](https://www.home-assistant.io/)
[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)

## 特性

- 只用普通 HTTPS：不调用 GitHub API，不需要 token，也不依赖系统里的 `git` 命令
- 支持切换分支：`main` / `master` / `dev` 等，随时在选项里改
- 支持镜像源：直连、`ghfast.top`、`ghproxy.net`、`gh-proxy.com`，也可自定义前缀
- 保存前做真实连通性检查：分支列表和压缩包都必须能访问，避免配好了才发现下不动
- 一个项目一条配置，对应一个 `update` 实体，互不干扰
- 点一次“安装”就是同步到该分支最新提交，装完提示重启

## 版本号

版本号按日期递增，格式为 `年.月.日.序号`：

- 当天第一个版本：`2026.12.3.1`
- 同一天再改一版：`2026.12.3.2`、`2026.12.3.3`，依次加一
- 第二天重新从 `年.月.日.1` 开始

这样一天内多次改动也能区分，不需要等到打包再统一升版本。

## 安装

### HACS（推荐）

1. HACS → 集成 → 右上角菜单 → 自定义存储库
2. 填入 `https://github.com/shaonianzhentan/updater`，类别选“集成”
3. 下载后重启 Home Assistant

### 手动

把 `custom_components/updater` 整个目录复制到 HA 配置目录下的 `custom_components/`，重启。

## 使用

### 1. 添加项目

设置 → 设备与服务 → 添加集成 → 搜“项目更新器”，填写：

- **GitHub 地址**：必须是完整地址，例如 `https://github.com/shaonianzhentan/ha_file_explorer`
- **镜像源**：默认直连，访问慢时选一个镜像

保存前会实际请求分支列表和压缩包，任一失败都不会创建条目，并给出具体原因。

### 2. 选择分支和组件

接着在向导里选分支（下拉列表从仓库实时读取，默认分支排在最前）。之后自动探测 `custom_components` 下的组件：

- 只有一个：直接选中并完成创建
- 多个：弹出选择框，选要同步的目录
- 没有：报错，不创建条目

添加完成后条目已经是可用状态。“当前版本”读已安装组件的 `manifest.json`，“最新版本”显示分支名；组件本来就已经装好的，添加完立刻就是“可更新”。以后想换分支、镜像或组件，再点条目上的“配置”。

### 3. 同步

回到 update 实体，点“安装”。流程是：

1. 读取分支 head 的 commit
2. 下载该 commit 的源码压缩包
3. 校验 `manifest.json` 的 `domain` 与目录一致
4. 删除旧的 `custom_components/<域名>`，写入新目录
5. 持久通知提示重启，标题为「组件名 已更新」

实体卡片上，“当前版本”显示已安装组件 `manifest.json` 里的 `version`，还没装过时显示“未安装”；“最新版本”显示所选分支名。摘要是版本变化箭头：`2026.12.5.6 → 2026.12.7.11`，左边是安装前磁盘上的版本，右边是装完的版本；版本没变时只显示当前版本，其它一个字都没加。

点开更新说明只有两行：第一行是 `已是最新（dev 353bb93）` 或 `有新提交 848e204 → 353bb93`（没查过是 `尚未检查`，失败是 `检查失败`），第二行是版本变化箭头 `2026.12.7.1 → 2026.12.11.2`。安装版本、安装时间看实体属性，commit、最近错误、远端 head 也在属性里。

这个判断读远端很轻：HA 启动时取一次分支 `info/refs`，之后每 6 小时再取一次，和本地已装 commit 比。实体本身不轮询，也没有自动更新，点不点安装仍然由你决定。

## 镜像

镜像前缀会拼在完整 GitHub 地址之前，例如：

```
https://ghfast.top/https://codeload.github.com/owner/repo/tar.gz/<commit>
```

内置镜像：

| 名称 | 前缀 |
| --- | --- |
| 直连（GitHub 官方） | 空 |
| ghfast.top | `https://ghfast.top/` |
| ghproxy.net | `https://ghproxy.net/` |
| gh-proxy.com | `https://gh-proxy.com/` |
| 自定义 | 自行填写，需 `http(s)://` 开头、`/` 结尾 |

镜像不可用、返回的不是压缩包，或只代理网页不代理 `codeload` 时，保存和同步都会直接报错。

## 注意

- 同步采用“先删后拷”：校验全部在删除前完成，但复制阶段若失败，组件目录可能不完整。日志里会保留临时目录路径，必要时可手动恢复。
- 已安装的代码要重启 Home Assistant 才会生效。
- 删除集成条目不会删除已经装好的组件目录，避免误删自己的项目。
- 私有仓库暂不支持。

## 开发与测试

```bash
python -m unittest discover -s tests -v
# 真实 GitHub 拉取测试
UPDATER_LIVE=1 python -m unittest discover -s tests -v
```

目录结构：

```
custom_components/updater/
├── manifest.json
├── __init__.py
├── const.py
├── config_flow.py
├── repo.py
├── update.py
├── strings.json
├── brand/
│   ├── icon.png
│   └── logo.png
└── translations/
    ├── en.json
    └── zh-Hans.json
```

## 如果这个项目对你有帮助，请我喝杯<del style="font-size: 14px;">咖啡</del>奶茶吧😘

|  | 支付宝 | 微信 |
|---|---|---|
| 奶茶= | <img src="https://cdn.jsdelivr.net/gh/shaonianzhentan/ha-docs@master/docs/img/alipay.png" align="left" height="160" width="160" alt="支付宝" title="支付宝"> | <img src="https://cdn.jsdelivr.net/gh/shaonianzhentan/ha-docs@master/docs/img/wechat.png" height="160" width="160" alt="微信支付" title="微信">

## 关注我的微信订阅号，了解更多 HomeAssistant 相关知识

<img src="https://cdn.jsdelivr.net/gh/shaonianzhentan/ha-docs@master/docs/img/wechat-channel.png" height="160" alt="HomeAssistant家庭助理" title="HomeAssistant家庭助理">

---
**在使用过程之中，如果遇到无法解决的问题，付费咨询请加 Q`635147515`**
