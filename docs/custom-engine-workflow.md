# 定制下载引擎的构建、验收与发布

**2026-12-14 采用 · 第 1 版**　适用于 `loner913/TikTokDownloader` 的定制引擎。管理器仓库沿用自己的流程。

日常路径为 **独立分支 → PR 自动检查 → Windows X64 自动构建 → 人工实际验收 → 用户确认 → 手动发布原包**。手动构建始终作为补充入口。这样可以从发布的 ZIP 追溯到验收记录和源码提交，保留每个已交付版本。

## 约定与部署状态

### 2026-12-14 第 5 阶段发布记录

香港时间 23:17:29，用户手动触发的[发布运行 49319627778](https://github.com/loner913/TikTokDownloader/actions/runs/49319627778)完成公开发布。`verify` 和 `publish` 两个作业均通过。下文“正式写入路径仅经过离线模拟”仅描述第 1～4 阶段当时的状态。

- [正式版本 v5.8-custom-20261210](https://github.com/loner913/TikTokDownloader/releases/tag/v5.8-custom-20261210) 的标签指向[构建 #9 的引擎提交](https://github.com/loner913/TikTokDownloader/commit/243ccfaaa46f3180f13e6cddf136228c3fe9f0bf)。版本日期沿用原包构建日。取回已交付程序时直接下载该 Release 的 Windows X64 ZIP，无需重跑发布入口。
- GitHub 返回的 ZIP 大小为 25,908,459 字节，ZIP 与 `SHA256SUMS.txt` 的 SHA-256 分别与本地交付原件一致。原包摘要见第 4 节。发布后核查同期 Actions 记录，未发现额外的重建、Docker 推送或镜像清理运行。

### 修复分支与新版引擎如何复用工作流

**当前 5.8 的修复分支可以直接使用。** 以最高画质优化为例，从本仓库的 `engine-5.8-stable-cxfreeze` 新建 `fix/original-quality-performance`。这里的分支名仅作示例，其他修复分支也按同一规则处理。

| 目的 | 选择方式 | 结果 |
|---|---|---|
| 自动构建修复版 | 在同一仓库开 PR，源分支选 `fix/original-quality-performance`，目标分支选 `engine-5.8-stable-cxfreeze` | 创建、重开或向该 PR 推送新提交时检查源提交。涉及产品、依赖或打包的改动通过检查后构建 Windows X64。只推分支、未开 PR 不会自动构建 |
| 单独手动构建 | 在[定制构建入口](https://github.com/loner913/TikTokDownloader/actions/workflows/Custom_engine_build.yml)选 `master`，将 `source` 改为修复分支名或其完整提交 SHA | 无需先合并 PR。保留默认 `source` 会构建 5.8 定制主线，未合入的修复不会包含在内 |
| 发布验收过的修复版 | 从 `master` 打开手动发布入口，填写新标签、运行 ID、产物 ID、实际引擎 SHA、ZIP 摘要及说明 | 先校验，再按用户确认发布同一原包。不能沿用 #9 的预填参数，也不能把入口提交当成引擎提交 |

自动和手动构建均检查[提交历史](../.github/workflows/Custom_engine_build.yml)。当前要求 `243ccfa` 本身或其后代，以防误打包旧版 `master` 或未经定制的上游源码。分支名可自选，但改名或仅移植相同代码无法满足提交历史要求。

**从上游新正式版独立定制时先做适配。** 例如未来从 5.9 或 6.0 正式标签另起分支，若历史中没有 `243ccfa`，手动构建会被拦截，面向新目标分支的 PR 也不会触发现有定制构建。即使保留了 5.8 提交历史，也要重新核对新版打包兼容性。

后续升级时建议按以下顺序处理。多版本支持尚未部署。

1. 核对上游正式标签及完整 SHA，登记各版本的定制基线和允许的 PR 目标分支。按版本检查来源，保留对误选原版的拦截。
2. 核对 Python 和依赖锁定文件、离线回归、cx_Freeze 配置、EXE 及同级 `Volume` 布局。验证新分支自动与手动构建，保留 5.8 维护能力。
3. 复用原包校验和手动发布流程前，核对构建作业名、产物命名、版本标签和来源检查。先用新包跑 `verify`，再按验收和发布流程操作。同步维护分支的工作流、脚本和本指南。

### 2026-12-14 第 1～4 阶段部署记录

下方最初记录中的“尚未部署”已由本节取代。引擎业务代码及上游工作流保持原样。默认分支和定制分支使用同一套定制工作流。维护副本位于 [maintenance/custom-workflows](https://github.com/loner913/TikTokDownloader/tree/maintenance/custom-workflows)，初次部署的自动化文件对应 [f102b2e](https://github.com/loner913/TikTokDownloader/commit/f102b2e31a9109d9ff24f3d5441b7fccb63831e4)。[master 保护规则](https://github.com/loner913/TikTokDownloader/settings/rules/29487458) 禁止删除和强制推送，没有绕过名单。

#### 构建定制版

- 对本仓库以 `engine-5.8-stable-cxfreeze` 为目标的 PR，创建、重新打开或推送新提交会检查 PR 源提交。通过后，产品、依赖或打包文件有变动才上传一个 Windows X64 包。仅改文档可执行检查但跳过打包。外部 fork 的 PR 不进入此工作流。原有 `pr-checks.yml` 仍只针对 `engine-5.8-stable-base`。
- 手动补建进入[定制引擎 · Windows X64 构建](https://github.com/loner913/TikTokDownloader/actions/workflows/Custom_engine_build.yml)。入口分支选择 `master`，在 `source` 输入定制分支名或完整 SHA。仅接受构建 #9 源提交及其后代。每次重新测试并使用同一个提交打包。手动运行页面顶部会显示入口提交，实际引擎 SHA 见 `Package Windows X64 @ …` 作业及运行摘要。
- [首次手动验证](https://github.com/loner913/TikTokDownloader/actions/runs/49317226905) 使用引擎提交 `a89944c`。81 项测试和 48 个子测试通过，9 条 Windows 事件循环相关警告。唯一产物 ID 为 `16766733368`。此包供验证自动化，未获人工交付验收。未为验证触发器单独创建 PR。

#### 手动发布

打开[定制引擎 · 校验与手动发布](https://github.com/loner913/TikTokDownloader/actions/workflows/Custom_engine_release.yml)，点击 Run workflow，入口分支始终选 `master`。原有四平台入口及网页直接新建 Release 不用于本流程。

1. 先选 `verify`，`confirm` 留空。核对摘要里的版本、源提交、运行 ID、产物 ID、字节数和 SHA-256。该模式只有读取权限，`publish` 应显示跳过。
2. 仅在用户确认已验收且同意公开发布后，再选 `publish`，在 `confirm` 原样输入版本标签。正式作业再次校验原包、创建标签、上传原始 ZIP 和 `SHA256SUMS.txt`，核对上传摘要后才公开草稿。工作流不重编、不重压，也不主动指定为 Latest。
3. 历史 #9 使用预填的 `v5.8-custom-20261210`、`48489969659`、`16374486493` 和原始 SHA、SHA-256，`notes` 留空，使用[已准备的说明](../.github/custom-engine/build-9.md)。[首次远端只读校验](https://github.com/loner913/TikTokDownloader/actions/runs/49317833075) 通过，发布作业跳过。原始 Actions 产物到期时间为 2027-03-10 06:45 UTC，提前删除或到期后该流程会停止。
4. 后续新版本要替换所有来源字段，在 `notes` 填写公开说明，版本格式如 `v5.8-custom-20261220-r1`。使用新产物的实际引擎 SHA 和验收摘要，不能沿用 #9 的参数。若已有同名标签或草稿，或上传后失败，先查标签、草稿和附件摘要，保留现场，不直接重跑、删标签或手工公开草稿。

#### 恢复范围

同步上游前后同时对照 `.github/workflows/Custom_engine_build.yml`、`.github/workflows/Custom_engine_release.yml` 和 `.github/custom-engine/` 整个目录，后者含发布脚本、离线测试和 #9 说明。维护分支还保留本指南。若有缺失，按第 5 节从已验证提交恢复，避免将整个定制引擎代码合入旧版 `master`。在维护副本更新前，记录并保留此前的已验证提交。

[新构建来源校验](https://github.com/loner913/TikTokDownloader/actions/runs/49317991811)也通过，已区分入口提交和引擎提交，发布作业跳过。两次校验均未创建标签或 Release。正式写入路径仅经过离线模拟。

### 采用时的原始记录

采用本流程时，本地定制分支的 [PR 检查](https://github.com/loner913/TikTokDownloader/blob/86d3b9dbc0828e4d3f8f9866d92a16643d32e34c/.github/workflows/pr-checks.yml) 仅匹配目标分支为 `engine-5.8-stable-base` 的 PR。[原有手动构建](../.github/workflows/Manually_build_executable_programs.yml) 仍会构建四个平台。下述两个定制工作流、维护分支和保护措施均为已选方案，尚未在本次记录中部署。实际使用前核对远端配置，不能把缺少检查结果当作检查通过。

此前仅手动构建、用发布分支复用原有构建入口的提议由本版取代。保留原作者的工作流及历史构建记录，后续流程变更按日期追加适用范围和被取代的约定。

## 1　开发与检查

1. 查明本次工作的基线提交、已有改动、PR 目标分支及检查覆盖范围。新功能、优化和修复从选定基线另开分支，保留上游基线和当前交付分支。发布归档与新功能开发分别处理。
2. 创建或更新定制开发 PR 时自动执行代码检查和回归。记录 PR、目标分支、实际受检提交及结果。目标分支未被工作流覆盖时，明确标记“检查未运行”，先解决触发范围问题。
3. 检查失败、取消或缺失时停止构建，保留日志。修正后重新检查。提交更新后以新提交的结果为准。若 CI 检查的是临时合并提交，应分别记录 PR 源提交和被测提交，确认被构建的代码已得到相应验证。

## 2　构建与触发条件

在默认分支 `master` 新增独立的定制构建和发布入口，保留上游原文件。建议文件名分别为 `Custom_engine_build.yml` 和 `Custom_engine_release.yml`。工作流所在分支、实际检出的引擎提交和最终打标签的提交需要分清。

| 操作 | 定制构建 | 正式发布 |
|---|---|---|
| 创建或更新包含产品代码、依赖或打包配置变更的 PR | 检查通过后自动构建受检版本 | 不发布 |
| 仅修改 README 等文档、单纯同步上游 | 不自动构建 | 不发布 |
| 手动指定分支或提交补建、重建 | 先解析完整提交并核对检查结果，再构建 | 不发布 |
| 用户确认发布特定已验收产物 | 不构建 | 手动触发，直接采用原包 |

定制构建只生成一个 Windows X64 便携成品 `DouK-Downloader_Windows_X64_YYYYMMDD.zip`，沿用 cx_Freeze 布局，保持 `DouK-Downloader.exe` 与同级 `Volume` 的管理器兼容性。无需构建 Windows ARM64 或 macOS。保留原有四平台工作流供其他场景使用。

记录完整提交 SHA、Actions 运行链接及运行 ID、产物 ID、文件名、字节数和 SHA-256。同一天的同名 ZIP 可能来自不同构建，不能仅凭日期或“最新成功”选包。

## 3　实际验收

取回候选原包并核对摘要。按本次变更范围分开记录自动回归、模拟验证、人工前台和真实引擎实测，明确未覆盖项。根据改动检查启动、管理器联动、去重、新文件落盘、日志汇总和回退。涉及真实账号、网络或正式数据时遵守本次操作的授权范围及环境隔离规则。

验收记录至少写明测试目标、使用的 ZIP 与 SHA-256、实际结果、已知限制和用户结论。验收不通过时保留原包和证据，修复后走新一轮检查、构建和验收。重新构建的文件不能直接沿用旧包的验收结论。

## 4　手动发布已验收原包

1. 用户明确确认要发布的版本和成品后，手动选择来源构建及 Windows X64 产物。核对仓库、构建结果、实际源码提交、产物 ID 和 SHA-256。校验不符或原件不可用时暂停，不能用重新编译的同名包替代。
2. 标签指向该 ZIP 的实际构建提交，不能默认使用 `master`、工作流运行提交或当前分支最新提交。若标签、Release 或附件已存在，先核对现状，不移动标签、不覆盖原件。
3. 发布工作流使用仓库内置 `GITHUB_TOKEN`，按需授予读构建产物和写发布内容的权限。保留原 ZIP 字节，不解压重压。附校验文件及版本说明，写清定制目的、兼容范围、验证情况、已知问题和回退边界。只发布程序及公开说明，排除运行中的配置、Cookie、数据库、日志和个人路径。
4. 复核远端标签提交、Release 附件与原包摘要，以及是否意外触发重建、Docker 推送或镜像清理。记录发布链接。合并代码、替换在用引擎与回退正式环境分别处理。

**历史基准示例**　[构建 #9](https://github.com/loner913/TikTokDownloader/actions/runs/48489969659) 的 Windows X64 原包为 `DouK-Downloader_Windows_X64_20261210.zip`，产物 ID `16374486493`，源码提交 `243ccfaaa46f3180f13e6cddf136228c3fe9f0bf`，SHA-256 为 `552bbe8ed34412cac159ecee5363918da9d2bc8b62983d695ecbec6738ca2a59`。该包来自原四平台构建，只选取其中的 Windows X64 原件。此例不表示已发布。

## 5　保护、同步与恢复

- 为 `master` 配置禁止强制推送、禁止删除并限制管理员绕过，保留正常合并能力。分支保护不能阻止普通提交误删单个文件。
- 在 `maintenance/custom-workflows` 保存两条定制工作流及维护说明。工作流发生变更后，同步保存经验证的版本并记录提交 SHA。维护说明应包含用途、手动入口、参数、同步和恢复步骤。
- 同步上游前核对当前分支、定制提交和维护副本。使用正常合并或网页的 `Sync fork → Update branch`。不得用 `Discard commits`、强制推送或重置分支解决差异。遇到同名工作流或保护规则冲突时保存差异，暂停并报告。
- 同步后核对工作流文件、手动入口、PR 触发范围、发布权限和保护规则。若定制文件丢失，从维护分支确认过的提交中仅恢复缺失文件，经 PR 检查后合并。恢复过程中无需重发历史版本或移动现有标签。
