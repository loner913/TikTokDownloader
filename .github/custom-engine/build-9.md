# DouK-Downloader 5.8 Custom 20261210

这份 Windows X64 便携版是 DouK Manager v0.1.7 接入上游 5.8 时使用的引擎。保留 2026-12-10 的原始构建，供后续版本对照和程序回退使用。它保留了可配置的批次休息、账号主页长链接本地解析和账号信息批量预取。

## 版本与下载

| 项目 | 内容 |
|---|---|
| 版本标签 | `v5.8-custom-20261210` |
| 上游基线 | [5.8 Stable · 207e2184](https://github.com/JoeanAmier/TikTokDownloader/releases/tag/5.8) |
| 构建来源 | [GitHub Actions #9](https://github.com/loner913/TikTokDownloader/actions/runs/48489969659) · [243ccfaaa46f3180f13e6cddf136228c3fe9f0bf](https://github.com/loner913/TikTokDownloader/commit/243ccfaaa46f3180f13e6cddf136228c3fe9f0bf) |
| Windows X64 原包 | `DouK-Downloader_Windows_X64_20261210.zip`（25,908,459 字节） |
| SHA-256 | `552bbe8ed34412cac159ecee5363918da9d2bc8b62983d695ecbec6738ca2a59` |

请下载上表指定的成品 ZIP，完整解压到独立目录，在管理器中选择 `DouK-Downloader.exe`。GitHub 自动提供的 Source code 压缩包仅含源码。配置和下载记录位于 EXE 同级的 `Volume`。回退引擎程序时保留当前数据，旧版 `main.exe` 的目录布局需要另行迁移。

## 验证范围与已知限制

适配联调覆盖了下载、去重、日志汇总、同包更新和程序回退。[适配记录](https://github.com/loner913/TikTokDownloader/pull/1)

- 此版本会在日期筛选和去重之前探测原画地址，重复扫描也可能耗时。后续拟仅对确需下载的视频执行探测。此原包尚未包含该优化。
- 关闭原画探测后仍会从接口候选中选择视频。重新开启不会自动替换已有下载记录的文件。
- 实测中曾有三条视频传输失败，复跑后补齐，具体原因未确定。进程正常退出也可能有作品未下载成功，请核对任务汇总和日志。
