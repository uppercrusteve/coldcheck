# 上游与来源记录

## 问题域来源（仅元数据调研）

- 仓库：`ericnowoslawski-clay/cold-email-2027-skills`
- URL：<https://github.com/ericnowoslawski-clay/cold-email-2027-skills>
- 今日雷达：`radar/2026-12-24/scored.json`（外层 nightshift 工作树，只读；未改动）
- 雷达记录（2026-12-24）：
  - tier：`B`，score：`53.8`，reasons：`push<=3d`、`new`、`kw5`、`permissive`
  - stars：`19`；createdDays/pushedDays：`1`/`1`（new）
  - license：`mit`；language：`Python`
  - desc：*Eric Nowoslawski's Clay GTM Skill Pack for Cold Email in 2027: 16 modular skills, 4 deployable Clay workflow blueprints, zero-dep Python tools, and standalone ChatGPT MCP + Clay Global Agent adapters.*

## 借用了什么

- 仅借用“冷邮件外联草稿/触达工具”这一问题域与“发信前先做确定性检查”的产品切入点。
- 本项目 `coldcheck` 是独立的投递前**文案卫生**体检工具：不涉及 Clay、CRM、线索抓取、发送、自动化工作流或送达率预测。

## 没有借用什么

- 没有克隆或下载上游仓库文件；以下内容均为本项目原创、从零编写：
  - `coldcheck/` 下全部 Python 源码（规则引擎、掩码与位置回映、配置校验、CLI）；
  - 全部内置启发式词表、占位标签列表、缩写白名单、CTA 类别与阈值默认值；
  - `tests/` 单元测试、`README.md`、本文件、示例与 CI 配置。
- 未复制上游文案、提示词、skill 文本、Clay blueprint 或所谓规则表；上游仓库的具体文件结构/词表未在本项目中重现。
- 上游与本项目无隶属、赞助或背书关系；上游作者未审阅或认可本项目。

## 许可记录

- 上游许可：据今日雷达元数据为 **MIT**。本记录仅依据雷达元数据与仓库简介；未在上游仓库内逐文件复核版权头。
- 本项目许可：**MIT**，Copyright (c) 2026 uppercrusteve，全文见 [LICENSE](LICENSE)。
- 运行时第三方依赖：无（仅 Python 标准库）。CI 仅使用 GitHub 官方 actions（`actions/checkout`、`actions/setup-python`）。
- 内置英文/中文短语与缩写表为本项目手写的小型启发式列表，不是从上游或其他受限制来源复制的词库。

## 雷达读法备注

外层 `scored.json` 由 PowerShell 读取时曾显示乱码风险，实际以 UTF-8 JSON 解析读取；候选元数据行 `fullName = ericnowoslawski-clay/cold-email-2027-skills` 为本次唯一查询的上游记录。未修改外层 `nightshift` 的 `lib/`、`state/`、`reports/` 等任何文件；本项目位于独立的 `coldcheck/` 目录并拥有自己的 `.git`（`main` 分支、单提交）。
