# CHANGELOG

## 2026.12.11.3 — 2026-12-11

更新说明压成三种状态，每种只一行：

- 还没装过：`未安装`
- 有更新：`有新提交`（不写 commit 对照，也不写远端版本号）
- 点完更新：`2026.12.11.2 → 2026.12.11.3`（版本变了就是箭头，版本没变只写当前版本）

「已是最新」「检查失败」「尚未检查」这些字样全部去掉——没检测到新提交时本来就是最新的，不必再说一遍；检查失败的细节留在 `check_error` 属性里。卡片摘要、`latest_version`、状态判定、安装流程都没动，6 小时比对一次的定时器照旧。

### 改动记录

- 时间：2026-12-11
- 文件：`custom_components/updater/update.py`（`release_notes` 改成三态、删掉 `_status_text` 与 `_is_latest`、改用 `_has_new_commit`）、`custom_components/updater/manifest.json`（`2026.12.11.2` → `2026.12.11.3`）、`README.md`
- 原因：`2026.12.11.2` 的说明还是两行，第一行带 `已是最新（dev xxx）`，用户只要“有更新就写有新提交，点完就写版本箭头”
- 验证：`py_compile` 通过；`python -m unittest discover -s tests` 12 项通过（1 项按环境跳过）；WSL 实机：HEAD 领先时 `update/release_notes` 返回 `有新提交`，点安装后返回 `2026.12.11.2 → 2026.12.11.3`
- 备份：改动前提交 `1d3d996`

## 2026.12.11.2 — 2026-12-11

更新说明只留两行，去掉所有标签和重复信息：

```
已是最新（dev 353bb93）
2026.12.7.1 → 2026.12.11.2
```

有新提交时第一行换成 `有新提交 848e204 → 353bb93`，没查过是 `尚未检查`，请求失败是 `检查失败`（原因在 `check_error` 属性里）。安装版本、安装时间不再写进说明——`installed_version`、`installed_at` 属性里本来就有，卡片摘要也照旧是版本箭头，都没动。

比对改成定时：HA 启动时查一次，之后每 6 小时查一次分支 head，和本地已装 commit 比。实体仍然 `should_poll = False`，`latest_version` 仍是分支名、状态仍是“可更新”、安装仍要手动点。

### 改动记录

- 时间：2026-12-11
- 文件：`custom_components/updater/update.py`（`release_notes` 改两行、`_status_text` 去掉标签；新增 `_CHECK_INTERVAL = 6 小时`、`async_track_time_interval` 注册与 `async_will_remove_from_hass` 注销、`_async_periodic_check`）、`custom_components/updater/manifest.json`（`2026.12.11.1` → `2026.12.11.2`）、`README.md`
- 原因：`2026.12.11.1` 的说明带了「状态：」「安装时间」「上次检查」等行，用户只要一行“有没有新提交”加一行版本箭头，其余信息实体属性里已有
- 验证：`py_compile` 通过；`python -m unittest discover -s tests` 12 项通过（1 项按环境跳过）；WSL 实机把间隔临时改成 45 秒，`checked_at` 从 19:52 跳到 19:53，确认定时器在跑；改回 6 小时部署后说明为 `有新提交 353bb93 → 55b7316`，点安装后变 `已是最新（dev 55b7316）`，摘要仍是版本箭头 `2026.12.11.1 → 2026.12.11.2`
- 备份：改动前提交 `353bb93`

## 2026.12.11.1 — 2026-12-11

卡片和更新说明能直接看出「装的是不是远端最新」。更新逻辑一点没动：`latest_version` 仍是分支名、状态判定仍是可更新、仍是手动点安装、没有轮询。只是多存了三个字段（远端分支 head、上次检查时间、检查错误），把它们写进文字。

- 摘要：`当前版本 · 已是最新` / `当前版本 · 有新提交` / `当前版本 · 检查失败`（没查过就只显示版本）
- 更新说明：第一行 `状态：已是最新，远端 dev 停在 b6bbf25`；有新提交时 `状态：有新提交，848e204 → b6bbf25（点安装即可同步）`；失败时 `状态：检查失败（原因）`。后面照旧是安装时间、安装版本，末尾多一行上次检查时间
- 什么时候查：HA 启动时查一次远端 `info/refs`；安装成功后直接用安装时取到的 head 记为已知，不再多发请求。全程零轮询

### 改动记录

- 时间：2026-12-11
- 文件：`custom_components/updater/update.py`（新增 `_remote_commit` / `_checked_at` / `_check_error` 与 `_async_check_remote`、`_probe_remote`；`async_added_to_hass` 启动时后台查一次；`async_install` 成功后把刚装的 commit 记为远端 head；`release_summary` / `release_notes` 加状态行；`extra_state_attributes` 增加 `remote_commit`、`checked_at`、`check_error`）、`custom_components/updater/manifest.json`（`2026.12.8.2` → `2026.12.11.1`）、`README.md`
- 原因：之前只剩安装时间与安装版本两个数，都是装完就恒定的值，看不出远端有没有新提交；`latest_version` 返回分支名又让卡片永远显示可更新
- 验证：`py_compile` 通过；`python -m unittest discover -s tests` 12 项通过（1 项按环境跳过）；WSL 实机部署后 `update.updater` 摘要为 `2026.12.7.1 → 2026.12.11.1 · 有新提交`，`update/release_notes` 返回 `- 状态：有新提交，848e204 → b6bbf25（点安装即可同步）`，`remote_commit` 与 GitHub `dev` head 一致
- 备份：改动前提交 `b6bbf25`

## 2026.12.8.2 — 2026-12-08

修复点开“更新说明”时报 `TypeError: 'str' object is not callable` 的问题。`release_notes` 被误写成 `@property`，Home Assistant 的 `async_release_notes()` 内部执行的是 `self.release_notes()`，拿到字符串后继续调用就崩溃。现在恢复成普通方法，返回值仍是安装时间和安装版本两行。

### 改动记录

- 时间：2026-12-08
- 文件：`custom_components/updater/update.py`（删掉 `release_notes` 上的 `@property`）、`custom_components/updater/manifest.json`（`2026.12.8.1` → `2026.12.8.2`）
- 原因：HA 的 update 实体约定 `release_notes` 是可调用方法，不是属性
- 验证：`py_compile` 通过；部署后调用 websocket `update/release_notes`，应返回两行文本且不再报 unknown_error
- 备份：改动前提交 `37ee2d6`

## 2026.12.8.1 — 2026-12-08

安装完成后的持久通知带上组件名，标题直接写「云备份 已更新」，不用再去猜是哪个仓库的哪个组件。

### 改动记录

- 时间：2026-12-08
- 文件：`custom_components/updater/update.py`（同步结果里记录组件 `manifest.json` 的 `name`；通知标题改为 `{组件名} 已更新`，正文只留 `旧版本 → 新版本，重启后生效`，去掉分支与 commit）、`README.md`、`custom_components/updater/manifest.json`（`2026.12.7.1` → `2026.12.8.1`）
- 原因：侧边栏通知原来标题固定为“项目更新器”，装了多个组件时分不清是谁更新了
- 验证：`python -m unittest discover -s tests` 12 项通过（1 项按环境跳过）；`py_compile` 通过
- 备份：改动前提交 `baa7ac6`

## 2026.12.7.1 — 2026-12-07

摘要改成版本变化箭头：`2026.12.5.6 → 2026.12.7.11`，左边是点安装前磁盘上的版本，右边是刚装完的版本。点“安装”时先读一次本地 `manifest.json` 记下旧版本，安装成功后写入存储；没有变化时只显示当前版本，从未安装过时显示“未安装 → 新版本”。

### 改动记录

- 时间：2026-12-07
- 文件：`custom_components/updater/update.py`（`__init__` 恢复读取 `previous_version`；`release_summary` 改为 `旧 → 新`，相同版本只显示一个；安装成功后同步更新 `_previous_version`）、`custom_components/updater/manifest.json`（`2026.12.5.9` → `2026.12.7.1`）
- 原因：需要一眼看出这次安装是否真的把版本号改掉了
- 验证：真实 HA 2026.11.3 实测，安装前摘要为 `2026.12.5.6 → 2026.12.7.1`；点一次安装后版本未变，摘要收敛为 `2026.12.7.1`，存储里 `previous_version` 已同步；`python -m unittest discover -s tests` 12 项通过
- 备份：改动前提交 `32a116f`

## 2026.12.5.9 — 2026-12-05

提示信息再做减法：摘要与更新说明都只留两项——安装时间、安装版本。

### 改动记录

- 时间：2026-12-05
- 文件：`custom_components/updater/update.py`（`release_summary` → `安装时间 · 安装版本`；`release_notes` → 只有“- 安装时间：…”和“- 安装版本：…”两行；`release_notes` 补上缺失的 `@property`，之前是普通方法，HA 取到的是函数对象而不是文本）、`README.md`、`custom_components/updater/manifest.json`（`2026.12.5.8` → `2026.12.5.9`）
- 原因：仓库地址、分支、组件目录、重启提示、上次版本都属于用户已知或恒定信息，删掉后界面只剩真正会变的两项
- 保留：commit、安装时间、最近错误仍在实体属性里；安装完成通知仍为“X → Y（分支 提交），重启后生效”
- 验证：`python -m unittest discover -s tests` 12 项通过；用 fget 直测，输出为 `SUMMARY: 2026-12-05 14:20 · 2026.12.5.9` 与两行说明
- 备份：改动前提交 `a52c50a`

## 2026.12.5.8 — 2026-12-05

卡片与更新说明精简，去掉仓库、组件目录、分支、重启提示等固定信息；同时修正 `release_notes` 漏写 `@property` 导致 HA 拿不到文本的问题。

### 改动记录

- 时间：2026-12-05
- 文件：`custom_components/updater/update.py`、`README.md`、`custom_components/updater/manifest.json`（`2026.12.5.7` → `2026.12.5.8`）
- 原因：说明弹窗 7 行太长，且其中大半是恒定信息
- 验证：`python -m unittest discover -s tests` 12 项通过（1 项按环境跳过）
- 备份：改动前提交 `a52c50a`

## 2026.12.5.7 — 2026-12-05

去掉卡片上的“上次安装版本”。实测那一项与当前安装版本恒等（安装前读到的本地 `manifest.json` 与装完后的版本一致），对用户没有信息量，只保留一个会随安装自动更新的当前版本。

### 改动记录

- 时间：2026-12-05
- 文件：`custom_components/updater/update.py`（`release_summary` 改为“分支最新代码 · 当前安装 X”，`release_notes` 删掉“上次安装版本”一行并把“当前已安装版本”改为“当前安装版本”，移除已无读者的 `self._previous_version` 属性）、`README.md`（同步说明）、`custom_components/updater/manifest.json`（`2026.12.5.6` → `2026.12.5.7`）
- 原因：卡片与更新说明里“上次安装 / 已安装”两个数字永远相同，属于冗余信息；当前版本本身装完即变，无需对比
- 保留：安装完成的通知仍带“已从 X 更新到 Y”（唯一能看出本次装了什么的提示），存储里的 `previous_version` 字段继续写入，仅不再对外展示
- 验证：见下节说明；`python -m unittest discover -s tests -v` 全绿
- 备份：改动前提交 `99d1a18`

## 2026.12.5.6 — 2026-12-05

点“安装”时先读一次磁盘上组件的 `manifest.json`，把当前本地版本记为“上次安装版本”，再执行同步。卡片摘要改为“分支最新代码 · 上次安装 X · 已安装 Y”，不新增实体属性；发布链接恢复成仓库地址，不再拼 `/tree/<分支>`。安装完成的通知也会带上“从 X 更新到 Y”。

### 改动记录

- 时间：2026-12-05
- 文件：`custom_components/updater/update.py`（安装前用 executor 读取本地版本，`previous_version` 写入存储与实体；`release_summary` 显示上次/当前版本；`release_url` 改为仓库地址）、`custom_components/updater/manifest.json`（`2026.12.5.5` → `2026.12.5.6`）
- 原因：需要直观看到安装前后版本号是否真的发生了变化，同时避免再增加同义属性
- 验证：`python -m unittest discover -s tests -v` 12 项通过；真实 HA 2026.11.3 重启后摘要正常显示，发布链接为仓库地址
- 备份：改动前提交 `9d5e2b1`

## 2026.12.5.5 — 2026-12-05

把卡片信息改回 Home Assistant update 实体的标准属性，不再自造同义字段。`release_url` 指向所跟踪的 GitHub 分支，`release_summary` 显示分支和已安装提交，`release_notes` 给出仓库、分支、组件目录、安装时间和错误详情；`restart_required` 改用标准标志，安装后由 HA 自己提示重启；图标直接用集成品牌图，不再单独维护。自定义属性只保留 `commit`、`installed_at`、`last_error` 三个标准位置放不下的诊断字段。

### 改动记录

- 时间：2026-12-05
- 文件：`custom_components/updater/update.py`（新增 `release_url`、`release_summary`、`release_notes`、标准 `restart_required`；精简 `extra_state_attributes`）、`custom_components/updater/manifest.json`（`2026.12.5.4` → `2026.12.5.5`）
- 原因：标准 update 实体已经定义了发布链接、摘要、更新说明、重启标志和品牌图标，重复造字段会让卡片和自动化对不上
- 验证：`python -m unittest discover -s tests -v` 12 项通过；真实 HA 2026.11.3 重启后实体属性里 `release_url`、`release_summary`、`title` 正常，`release_notes` 可读取
- 备份：改动前提交 `8432bf0`

## 2026.12.5.4 — 2026-12-05

把分支选择和组件探测合并进首次添加流程。原来添加条目只保存地址和镜像，分支、组件为空，实体不知道拿哪个目录的 manifest 去比较，所以即使组件已经装好也不会出现“安装”按钮。现在添加时直接选分支，并当场探测仓库里的组件：只有一个组件时自动选中并完成创建，多个组件时才弹出选择框。添加完成即可进入可更新状态。

### 改动记录

- 时间：2026-12-05
- 文件：`custom_components/updater/config_flow.py`（新增 `async_step_branch`、`async_step_component`，`_async_create_entry` 直接写入 options）、`custom_components/updater/strings.json`、`translations/zh-Hans.json`、`translations/en.json`（新增 branch/component 步骤与错误文案）、`custom_components/updater/manifest.json`（`2026.12.5.3` → `2026.12.5.4`）
- 原因：首次添加只填地址和镜像，`latest_version` 为空、实体状态未知，前端没有“安装”按钮；用户期望添加后即识别已存在组件
- 验证：`python -m unittest discover -s tests -v` 12 项通过；真实 HA 2026.11.3 添加已安装组件的仓库，单组件自动完成，实体立即显示可更新
- 备份：改动前提交 `0717d71`

## 2026.12.5.3 — 2026-12-05

修复 `2026.12.5.2` 启动崩溃的问题：读取已安装组件 `manifest.json` 原来在事件循环里直接打开文件，触发 Home Assistant 的阻塞调用检查，导致整个 HA 启动失败。现在改到 `async_setup_entry` 里用 executor 读取，再把结果传给实体。

### 改动记录

- 时间：2026-12-05
- 文件：`custom_components/updater/update.py`（新增模块级 `_read_installed_version`，在 `async_setup_entry` 中 `async_add_executor_job` 调用；实体构造函数接收 `installed_version`）、`custom_components/updater/manifest.json`（`2026.12.5.2` → `2026.12.5.3`）
- 原因：`2026.12.5.2` 在 `__init__` 里同步读磁盘，HA 事件循环检测到阻塞 I/O 后中止启动
- 验证：真实 HA 2026.11.3 实例重启后正常启动，updater 实体加载，无阻塞 I/O 报错
- 备份：改动前提交 `8db089b`

## 2026.12.5.2 — 2026-12-05

修复首次添加项目后 update 实体没有“安装”按钮的问题。Home Assistant 的 update 实体在 `installed_version` 为 `None` 时状态为“未知”，前端不会显示安装按钮；未安装时改为返回“未安装”，状态变成“有可用更新”，按钮正常出现。

### 改动记录

- 时间：2026-12-05
- 文件：`custom_components/updater/update.py`（`installed_version` 未安装时返回“未安装”）、`custom_components/updater/manifest.json`（`2026.12.5.1` → `2026.12.5.2`）、`README.md`
- 原因：新项目第一次配置时组件还没装，manifest 不存在，版本为空导致 HA 判定为未知、隐藏安装按钮
- 验证：`python -m unittest discover -s tests -v` 12 项通过；真实 HA 2026.11.3 实例添加未安装仓库后，实体状态为“有可用更新”、显示“未安装”，可点安装
- 备份：改动前提交 `44b75d7`

## 2026.12.5.1 — 2026-12-05

update 卡片上的“当前版本”改为读取已安装组件 `manifest.json` 的 `version`，不再显示 commit 短哈希；“最新版本”仍显示所选分支名，commit 保留在实体属性里。启动时直接读磁盘上的 manifest，设备信息里的版本也不会再滞后一版。

### 改动记录

- 时间：2026-12-05
- 文件：`custom_components/updater/update.py`（新增 `_read_manifest_version`，`installed_version` 改读 manifest 版本）、`custom_components/updater/manifest.json`（`2026.12.3.2` → `2026.12.5.1`）、`README.md`
- 原因：卡片当前版本应展示组件自己的版本号，而不是 commit
- 验证：`python -m unittest discover -s tests -v` 12 项通过；真实 HA 2026.11.3 实例中卡片显示 `2026.12.5.1`、最新版本显示 `dev`
- 备份：改动前提交 `19a5d07`

## 2026.12.3.2 — 2026-12-03

直连 GitHub 偶发在下载途中被对端断开（`Remote end closed connection without response`），旧代码会直接报错。现在对 `info/refs` 和压缩包下载各做最多 3 次短重试；404/401/403 仍然立即失败，不重试。

### 改动记录

- 时间：2026-12-03
- 文件：`custom_components/updater/repo.py`（新增 `_HTTP_ATTEMPTS`、`_TRANSIENT_ERRORS`、`_pause`，`_read` 与 `download_tarball` 加重试）、`custom_components/updater/manifest.json`（`2026.12.3.1` → `2026.12.3.2`）
- 原因：真实实例点“安装”时偶发 500，重试一次即成功，属瞬时断连
- 验证：`python -m unittest discover -s tests -v` 12 项通过；真实 HA 2026.11.3 实例安装成功
- 备份：改动前提交 `4147620`

## 2026.12.3.1 — 2026-12-03

版本号改为“日期 + 当日序号”：`年.月.日.序号`，第一天发布用 `.1`，同一天再改一版就 `.2`、`.3` 依次递增。

### 改动记录

- 时间：2026-12-03
- 文件：`custom_components/updater/manifest.json`（版本 `2.0.0` → `2026.12.3.1`）、`CHANGELOG.md`、`README.md`
- 原因：统一按日期迭代版本，方便一天内多次发布时区分
- 验证：`AwesomeVersion("2026.12.3.1")` 在 HA 2026.11.3 环境中解析为 CALVER，`valid=True`；组件加载与实体注册不受影响
- 备份：改动前 dev 分支提交 `37841a2`

## 2.0.0 — 2026-12-02

彻底重写，移除旧的 shell 脚本方案。

### 变更

- **移除**：`bash/` 下的 `install.sh`、`hacs.sh`、`homeassistant.sh`、`file_api.py`、`manifest.py`
- **移除**：内置的 HACS 升级、Home Assistant 本体升级条目
- **移除**：对 `https://github.com/owner/repo/tree/branch/custom_components/domain` 旧链接的兼容
- **新增**：完整仓库地址 + 镜像源两字段的添加向导，保存前做真实连通性检查
- **新增**：选项流分两步，先选分支（实时从 `info/refs` 读取）与镜像，再探测并选择组件
- **新增**：纯 HTTPS 实现，不依赖 GitHub API、不调用 `git` 命令
- **新增**：镜像源下拉（直连 / ghfast.top / ghproxy.net / gh-proxy.com / 自定义）
- **新增**：手动同步，按 commit 下载 codeload 压缩包，校验 `manifest.json` 后替换组件目录
- **新增**：实体属性（仓库、分支、commit、安装时间、最后错误、是否需重启）与重启通知
- **新增**：`brand/icon.png`（256×256）、`brand/logo.png`（1024×512）
- **新增**：`tests/test_repo.py` 单元测试与真实 GitHub 联调测试

### 行为说明

- 不做定时检查、不轮询远端；实体上“可用版本”显示分支名，点“安装”即同步到该分支 head
- 同步采用先删后拷，校验全部在删除前完成
- 删除集成条目不删除已安装的组件目录
- 私有仓库不支持

### 验证

- `python -m unittest discover -s tests -v`：12 项通过（含真实拉取本仓库 dev 分支）
- `py_compile`：全部模块通过
- JSON（manifest / hacs / strings / translations）解析通过

### 回滚

重写前 dev 分支最新提交为 `199a769`，需要回退时：

```bash
git reset --hard 199a769
```

## 1.0.3

- 旧版本：通过 gitee 上的 shell 脚本执行 `git clone`，先删后拷
