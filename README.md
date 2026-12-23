# coldcheck

[![CI](https://github.com/uppercrusteve/coldcheck/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/uppercrusteve/coldcheck/actions/workflows/ci.yml)

**冷邮件草稿的投递前确定性文案体检。** 零运行时依赖，Python 3.10+，`unittest`，中文报告，可解释、可调阈值。

> **English TLDR:** `coldcheck` is a zero-dependency Python 3.10+ CLI/library that lints cold-email drafts before sending: empty fields, leftover merge tags, length/shape, spammy phrases, all-caps ratio, repeated exclamation marks, link count and bare URLs, competing CTAs and question count, plus opt-in advisory identity/opt-out/postal-address reminders. It is deterministic copy hygiene only — it does **not** predict deliverability or inbox placement and is **not** legal advice. JSON output, honest thresholds, MIT licensed, original implementation.

## 做什么

`coldcheck` 接收一封冷邮件草稿（主题 + 正文，可选元数据），按一组公开、确定性的启发式规则检查**文案卫生**，给出：

- 每条发现的**规则 id、严重级别、位置（字段 + 行列号）、证据、中文建议**；
- 0–100 的文案卫生分与 A/B/C/D 等级（`--json` 或 API 的 `score` / `grade` / `findings`）；
- 机器可判断的退出码（见下表），方便在草稿仓库、发信前流程或 CI 里做门禁。

它不会登录邮箱、不会发信、不会联网、不会调用任何外部模型；同一份草稿和规则配置永远得到同一份报告。

### 规则与默认阈值（全部可调）

“超过/大于”均指严格大于；“≥”含边界。所有数字阈值都可通过 `--rules` 或 `RuleConfig.from_mapping()` 覆盖。

| 规则 id | 默认级别 | 默认阈值 / 触发条件 | 可调键 |
| --- | --- | --- | --- |
| `empty-subject` | high | 主题为空或只有空白 | — |
| `empty-body` | high | 正文为空或只有空白 | — |
| `merge-tag` | high | 残留 `{{...}}`（最多 80 字符、不含换行与花括号）；方括号合并标签（见下）；或 `placeholders` 列表里的自定义未替换 token | `placeholder_labels` |
| `subject-length` | low / medium | 主题长度（Unicode 码点数，去首尾空白）`> subject_low` 为 low，`> subject_high` 为 medium；默认 60 / 80 | `subject_low`、`subject_high` |
| `body-length` | low / medium | 正文词数 `> body_words_low` 为 low，`> body_words_high` 为 medium；默认 180 / 300 | `body_words_low`、`body_words_high` |
| `paragraph-count` | low / medium | 段落数 `> paragraphs_low` 为 low，`> paragraphs_high` 为 medium；默认 6 / 10 | `paragraphs_low`、`paragraphs_high` |
| `sentence-length` | low / medium | 单句词数 `> sentence_words_low` 为 low，`> sentence_words_high` 为 medium；默认 32 / 55 | `sentence_words_low`、`sentence_words_high` |
| `spam-phrase` | medium（强）/ low（弱） | 整短语命中内置或自定义推销/垃圾邮件措辞；默认词表见下 | `spam_medium`、`spam_low`（整表替换） |
| `all-caps` | low / medium | 全大写英文词占合格英文词比例 `≥ caps_ratio_low` 为 low，`≥ caps_ratio_high` 为 medium，且全大写词数 `≥ caps_min_tokens`；默认 0.25 / 0.50 / 2 | `caps_ratio_low`、`caps_ratio_high`、`caps_min_tokens`、`caps_allow` |
| `exclamation-run` | low / medium | 连续 `!`/`！`（可混用）长度 `≥ excl_low_run` 为 low，`≥ excl_high_run` 为 medium；默认 2 / 3；单个感叹号不报 | `excl_low_run`、`excl_high_run` |
| `link-count` | low / medium | 主题 + 正文链接总数 `> links_low` 为 low，`> links_high` 为 medium；默认 2 / 4 | `links_low`、`links_high` |
| `bare-link` | low | 每个直接暴露的裸 URL（`http(s)://…` 或 `www.…`，且不是 Markdown / HTML 锚链接 / `<…>` 自动链接）各报一条 | —（二进制规则，可用词表/阈值思路见“误报边界”） |
| `cta-conflict` | low / medium | 正文命中不同 CTA 类别数 `≥ cta_low` 为 low，`≥ cta_high` 为 medium；默认 2 / 3 | `cta_low`、`cta_high`、`cta_categories` |
| `question-count` | low / medium | 正文问号（`?` / `？`）个数 `≥ questions_low` 为 low，`≥ questions_high` 为 medium；默认 3 / 5 | `questions_low`、`questions_high` |
| `sender-identity` | info | 启用合规清单时：`sender.name` 缺失或 `sender.email` 不是形如 `a@b.c` 的字符串 | — |
| `opt-out` | info | 启用合规清单时：正文没有退订/停止接收措辞，且 `sender.unsubscribe_url` 为空 | — |
| `postal-address` | info | 启用合规清单时：`sender.address` 为空，且正文没有英文/中文街道地址样式 | — |

### 计分公式与等级

每条发现固定扣分，同类多条累加：

| 严重级别 | high | medium | low | info |
| --- | --- | --- | --- | --- |
| 扣分 | 30 | 15 | 5 | 0 |

```text
score = max(0, 100 - Σ 每条 finding 的扣分)
grade = A（90–100）| B（75–89）| C（60–74）| D（0–59）
```

等级只描述这份启发式清单的得分；**是否“通过”看退出码**。只有 low/info 时退出码为 0（即使多条 low 把分数拉到 B 或更低）。info 不影响分数。

### 退出码

| 退出码 | 含义 |
| --- | --- |
| `0` | 没有 high / medium 发现；允许存在 low / info 提醒 |
| `1` | 至少一条 high 或 medium 发现，建议修改后再发送 |
| `2` | 输入错误：参数组合、文件读取、UTF-8、JSON、草稿 schema 或 `--rules` 配置无效；错误信息写到 stderr，不带 traceback |

## 怎么跑

要求 Python 3.10 及以上，无需安装任何第三方运行时依赖。在仓库根目录：

```bash
# 1) JSON 草稿，人类可读中文报告
python -m coldcheck examples/draft.json

# 2) 同一份草稿，机器可读 JSON（含 score / grade / findings）
python -m coldcheck examples/draft.json --json

# 3) 主题 + 正文字文件（均为 UTF-8）
python -m coldcheck --subject "Quick question about onboarding" --body-file body.txt

# 4) 正文从标准输入读取（- 表示 stdin）；JSON 草稿也可用 - 从 stdin 读
python -m coldcheck --subject "Quick question" --body-file - < body.txt
python -m coldcheck - --json < examples/draft.json

# 5) 覆盖阈值/词表，并附带合规清单提醒
python -m coldcheck examples/draft.json --rules my-rules.json --compliance
```

`examples/` 目录提供可跑的最小草稿与自定义规则示例；也可以不安装直接运行 `python -m coldcheck`，需要命令行入口时执行 `pip install .`（会安装 `coldcheck` 命令，无运行时依赖）。

### 输入格式

**JSON 草稿**（模式 1/2/4）：

```json
{
  "subject": "Question for {{first_name}}",
  "body": "Hi {{first_name}}, quick idea for [Company].",
  "to": "maya@acme.com",
  "placeholders": {"{{first_name}}": "Maya", "[Company]": "Acme"},
  "sender": {
    "name": "Alex Rivera",
    "email": "alex@example.com",
    "address": "100 Market Street, Suite 300, San Francisco, CA",
    "unsubscribe_url": "https://example.com/unsubscribe"
  },
  "check_compliance": false
}
```

- `subject`、`body`：必填字符串。允许空串/纯空白，此时分别产生 high 的 `empty-subject` / `empty-body`，退出码 1（这是内容问题，不是输入错误）。
- `to`：可选，字符串或字符串列表，仅作为元数据接收，不参与评分、不校验邮箱格式。
- `placeholders`：可选。
  - **对象** `{token: value}`：在检查前按“最长 token 优先”对主题和正文做字面替换，用于把已确认的合并字段填好；例如 `{"[Company]": "Acme"}`。值必须是字符串。
  - **字符串列表** `["<RECIPIENT>"]`：额外声明需要视为未替换合并标签的字面 token，命中即 `merge-tag` high。
- `sender`：可选对象，仅含 `name`、`email`、`address`、`unsubscribe_url` 四个可选字符串字段；只在 `check_compliance` 为 true 或命令行带 `--compliance` 时用于 info 级提醒。
- `check_compliance`：可选布尔值，默认 false。命令行 `--compliance` 等价于把它设为 true。
- 未知顶层字段、缺失必填字段、错误类型 → 退出码 2（避免 `subjet` 这类拼写错误被静默忽略）。

**主题 + 正文模式**（`--subject` 与 `--body-file` 必须同时出现）：正文文件按 UTF-8（容忍 BOM）读取，`--body-file -` 从 stdin 读取；该模式不接受 `to`/`placeholders`/`sender` 元数据，但可加 `--compliance` 做提醒、加 `--rules` 调阈值、加 `--json` 输出 JSON。`--subject ""` 是空主题 high，不是输入错误；stdin 为空同理产生 `empty-body` high。JSON 草稿模式不能同时给 `--subject` / `--body-file`。

### `--rules` 自定义

传入一个 JSON 对象文件；**只替换出现的键**，未出现的键沿用默认值。列表键采用整表替换（传 `[]` 可清空该类词表）。未知键、错误类型、`*_low > *_high`、比例超出 0–1 等都会以退出码 2 拒绝。

```json
{
  "subject_low": 50,
  "subject_high": 70,
  "body_words_low": 150,
  "body_words_high": 260,
  "links_low": 1,
  "links_high": 3,
  "caps_ratio_low": 0.2,
  "caps_ratio_high": 0.6,
  "caps_min_tokens": 3,
  "spam_medium": ["act now", "限时优惠"],
  "spam_low": ["urgent", "synergy"],
  "caps_allow": ["API", "CRM", "ACME"],
  "placeholder_labels": ["Name", "Company", "Custom Field"],
  "cta_categories": {
    "call": ["book a call", "schedule a demo"],
    "reply": ["reply to this email", "just reply"]
  }
}
```

全部可调键：`subject_low`、`subject_high`、`body_words_low`、`body_words_high`、`paragraphs_low`、`paragraphs_high`、`sentence_words_low`、`sentence_words_high`、`links_low`、`links_high`、`excl_low_run`、`excl_high_run`、`cta_low`、`cta_high`、`questions_low`、`questions_high`、`caps_ratio_low`、`caps_ratio_high`、`caps_min_tokens`、`spam_medium`、`spam_low`、`caps_allow`、`placeholder_labels`、`cta_categories`。规则 id、严重级别映射和扣分权重是固定的。

### 内置启发式词表（透明、可整套替换）

以下词表由本项目手写，用于小范围启发式匹配；不来自任何第三方授权词库。英语短语按整短语、忽略大小写匹配，词间允许任意空白，`'`/`’` 等价；ASCII 开头/结尾的短语要求外侧不是字母或数字。中文短语可在连续中文中命中。URL 目标与 Markdown/HTML 标记会被掩码为空格（锚文本仍可见并参与检查），因此 URL slug 不会误报。

- **`spam_medium`（20 条，medium）**：`act now`, `buy now`, `order now`, `limited time offer`, `risk-free`, `100% free`, `click here`, `no obligation`, `cash bonus`, `earn extra income`, `congratulations`, `winner`, `call now`, `apply now`, `限时优惠`, `立即抢购`, `点击这里`, `保证收益`, `免费领取`, `恭喜中奖`。
- **`spam_low`（17 条，low）**：`urgent`, `guaranteed`, `exclusive deal`, `special promotion`, `amazing offer`, `lowest price`, `act fast`, `last chance`, `don't miss out`, `best price`, `incredible deal`, `once in a lifetime`, `best offer`, `紧急`, `最后机会`, `错过不再`, `史无前例`。
- **`placeholder_labels`（22 个，大小写不敏感、内部空白宽松）**：`Name`, `First Name`, `FirstName`, `Last Name`, `LastName`, `Full Name`, `Company`, `Company Name`, `CompanyName`, `Job Title`, `JobTitle`, `Title`, `Role`, `Email`, `Phone`, `City`, `Country`, `Account`, `Recipient`, `Recipient Name`, `Your Name`, `Sender Name`。匹配为 `[标签]`；若紧跟 `(` 或 `[`（如 `[Company](https://…)` 的 Markdown 锚链接）或前面被奇数个反斜杠转义，则不算合并标签。任何 `{{…}}` 都按未替换合并标签处理。
- **`caps_allow`（82 个常见缩写）**：`AI, ML, LLM, GPT, API, SDK, CLI, SQL, CRM, ERP, SEO, SEM, SDR, AE, CSM, CTO, CEO, CFO, COO, CMO, CIO, CISO, VP, SVP, EVP, ROI, KPI, OKR, ETA, ASAP, FYI, EOD, EOW, PDF, CSV, JSON, YAML, HTML, CSS, HTTP, HTTPS, URL, URI, UTC, GMT, PST, EST, CET, USD, EUR, GBP, RFP, RFQ, RFI, MVP, NPS, ARR, MRR, LTV, CAC, ICP, GTM, MCP, AWS, GCP, IBM, SAP, UPS, DHL, USA, UK, EU, NASA, MIT, IEEE, GDPR, SOC, HIPAA, PCI, SAAS, B2B, B2C`。全大写统计只看得见的英文词（URL 已被掩码）；长度小于 4 的词与白名单不进入分子/分母。
- **`cta_categories`（7 类）**：`call`（预约通话/演示：`book a call`, `book a demo`, `book a time`, `schedule a call`, `schedule a demo`, `schedule time`, `set up a call`, `jump on a call`, `hop on a call`, `grab time`, `request a demo`, `预约通话`, `预约演示`, `约个时间`）；`reply`（`reply to this email`, `reply to this message`, `just reply`, `let me know`, `get back to me`, `drop me a line`, `回复邮件`, `直接回复`, `回信`, `告诉我`）；`click`（`click here`, `click the link`, `open this link`, `点击这里`, `点击链接`, `戳这里`）；`signup`（`sign up`, `register now`, `register for`, `注册`, `报名`）；`download`（`download the guide`, `download our`, `download the report`, `download now`, `下载`）；`purchase`（`buy now`, `order now`, `apply now`, `claim your`, `立即购买`, `立即下单`, `立即领取`）；`start`（`get started`, `start your free trial`, `start a free trial`, `开始试用`, `立即体验`）。同一类里的近义短语只计一次；同类多次命中不累计类别数。

### 文本度量口径（公式）

- **Unicode 与字符位置**：所有字符串按 Python `str` 的 Unicode 码点处理；位置格式为 `subject@行:列` 或 `body@行:列`，行列均从 1 开始，列按码点计；字段级指标位置为 `subject` / `body`。`😀` 之类的非 BMP 字符计 1 个码点。
- **链接掩码**：先用同一长度掩码副本处理主题/正文。`[text](url)`、`![alt](url)`、Markdown 锚文本保留原文位置，HTML `<a href="http(s)://…">inner</a>` 保留内部文本并抹去标签，`<https://…>` 与裸 URL 替换为一个 ` link ` 词并补齐空格。掩码不改变字符串长度，所以匹配位置可直接回映原文取证。
- **词数**：对掩码后正文计数。每个 CJK 字符（汉字、假名、谚文等 Unicode 区段）计 1；每个拉丁/数字词串计 1（内部允许 `'’` 与连字符）；纯标点、emoji 不计。每个裸/自动链接计 1 个 `link` 词；Markdown/HTML 链接只计可见锚文本，URL 目标不计词。
- **段落数**：连续非空行算一段，一个或多个纯空白行分段；软换行不会增加段数。
- **句子数 / 句长**：在换行以及 `.`、`!`、`?`、`。`、`！`、`？` 处切分（连续标点不产生空句），对每个切分片段按上面“词数”口径计数，0 词的片段不计。缩写、小数点造成的切分只会低估句长，不会凭空提高；至多对前 10 个超长句各报一条。
- **全大写占比**：`ratio = 全大写合格词数 / 全部合格英文词数`；合格词为掩码后长度 ≥4 的纯 ASCII 字母词且不在 `caps_allow` 中；全大写用 `str.isupper()` 判断（`Title`、`SaaS`、`iPhone` 不算）。仅当全大写词数 ≥ `caps_min_tokens` 时按 `ratio ≥ caps_ratio_low → low`、`ratio ≥ caps_ratio_high → medium` 报告（高阈值优先）。`--json` 的 `metrics` 给出 `all_caps_count`、`eligible_alpha_tokens`、`all_caps_ratio`。
- **链接提取**：优先识别 HTML 锚链接、Markdown 链接/图片、`<…>` 自动链接，其余空隙再用 `http(s)://` 或 `www.` 识别裸链接；裸 URL 末尾的句读和被多余的右括号会被裁掉。链接数按主题 + 正文合计；`mailto:` 不计。每条裸链接各报一条 low，`link-count` 是总数维度。
- **问号**：正文掩码文本中 `?` 与 `？` 的字符数之和；不做语义问句识别。
- **感叹号**：主题与正文掩码文本中 `[!！]{2,}` 的每一段连续串各报一条；单感叹号不报。
- **合规清单**：仅在启用时运行。`opt-out` 线索（忽略大小写）：`unsubscribe`, `opt out`, `opt-out`, `optout`, `stop receiving`, `no longer receive`, `退订`, `取消订阅`, `不再接收`, `停止接收`。实体地址识别为启发式：`sender.address` 非空，或正文含 `数字 + 若干词 + Street/St/Avenue/Ave/Road/Rd/Boulevard/Blvd/Lane/Ln/Drive/Dr` 的英文样式，或含 `中文…路/街/大道/弄 + 数字 + 号` 的中文样式。三项都是 info，扣 0 分，不改变退出码。

### 库用法

```python
from coldcheck import Draft, RuleConfig, check_draft, lint_text

report = check_draft(
    Draft(
        subject="Quick question about onboarding handoffs",
        body="Hi Maya,\n\nI noticed your support team is hiring...",
    ),
    RuleConfig.from_mapping({"subject_high": 70}),
)
print(report.score, report.grade, report.exit_code)   # 100 A 0
for finding in report.findings:
    print(finding.rule, finding.severity, finding.location, finding.message, finding.advice)

# 便捷函数；Draft 参数可作为关键字传入
report = lint_text("Quick note", "Thanks!!")
```

公开对象：`Draft`、`RuleConfig`（`from_mapping` / `to_mapping`）、`check_draft`、`lint_text`、`Report`（`score`、`grade`、`findings`、`counts`、`metrics`、`exit_code`、`ok`、`to_dict()`）、`Finding`、`DraftError`、`ConfigError`。`Draft`/`Report`/`Finding` 为不可变 dataclass；输入不合法抛 `DraftError`，配置不合法抛 `ConfigError`（均为 `ValueError` 子类）。

### 输出格式

- 默认：中文人类可读报告，逐条列出 `[severity] rule`、`位置`、`问题`、`证据`（若有）、`建议`，并给出规模指标、退出码和边界说明。
- `--json`：UTF-8 JSON 对象，顶层含 `tool`、`version`、`score`、`grade`、`ok`、`exit_code`、`counts`（high/medium/low/info）、`metrics`、`findings`（每项 `rule`、`severity`、`category`、`location`、`message`、`advice`、`evidence`）与 `advisory`。发现按 high → medium → low → info 稳定排序。
- 截断上限：每个字段最多 40 条 `merge-tag`、每个字段最多 20 条 `spam-phrase`、最多 12 条 `exclamation-run`、最多 10 条 `sentence-length`；这些只影响报告体积，不改变确定性。`bare-link` 按数量逐条列出。

### 测试与 CI

```bash
python -m unittest discover -s tests -t . -v
```

共 86 项 `unittest`，覆盖完美草稿、空字段、过长主题、合并标签与 `placeholders` 两种形态、强/弱垃圾词、产品名与 URL 误报边界、全大写比例与缩写白名单、连续感叹号（半角/全角/混用）、链接数量、裸链接、Markdown/HTML/自动链接、多个 CTA 及同义短语、问句数量、正文词数/段落/句长边界、中文与 emoji、阈值覆盖、配置校验、评分等级、合规清单、JSON schema、退出码 0/1/2、stdin、文件与 UTF-8 错误。CI 工作流（`.github/workflows/ci.yml`）在 Python 3.10 / 3.12 / 3.13 上运行同一套 `unittest`，权限仅 `contents: read`，带 `timeout-minutes` 与 `concurrency` 取消旧任务。徽章在仓库公开并推送工作流后生效。

## 上游

本项目来自 2026-12-24 当日项目雷达的 B 档候选 `ericnowoslawski-clay/cold-email-2027-skills`（<https://github.com/ericnowoslawski-clay/cold-email-2027-skills>，雷达记录许可证 MIT、★19、new，描述为 Clay GTM Skill Pack for Cold Email in 2027：16 个模块化 skills、4 个 Clay workflow blueprints、zero-dep Python tools）。**只借鉴“冷邮件外联草稿/触达工具”这一问题域**，没有复制上游的文案、代码、提示词或规则表；全部规则、词表与实现均为本项目原创。上游与本项目无隶属或背书关系，上游许可与元数据详见 [upstream.md](upstream.md)。

## 许可

本项目以 **MIT License** 发布，见 [LICENSE](LICENSE)（Copyright (c) 2026 uppercrusteve）。零第三方运行时依赖；内置启发式词表为本项目手写，不含从上游或其他受限制来源复制的词库。上游据雷达元数据为 MIT，仅用于问题域参考，未复制其内容。

## 原创

- 规则引擎、链接掩码回映、混合中英文词数口径、短语整词匹配与重叠去重、全大写白名单比例、CTA 类别归并、评分与报告 schema 均为从零设计与实现；`coldcheck/` 下无第三方源码。
- 单元测试、README、`upstream.md`、示例与 CI 配置均为本项目新写；未从上游仓库克隆或摘抄文件。
- 词表短小透明（medium 20 条、low 17 条、7 类 CTA、22 个方括号标签、82 个缩写），不是“邮件垃圾词大全”；默认值即文档，`--rules` 可整套替换以适配自己的行业与品牌语言。

## 诚实边界（请先读）

- **不预测送达率，也不保证进入收件箱。** `score` 是文案卫生启发式得分，不是 SpamAssassin 分数、不是发信信誉分、不是打开率/回复率预测，也不代表任何 ESP 或收件箱提供商的判断。它不检查 SPF/DKIM/DMARC、IP/域名声誉、退订头、列表卫生、发送频率、图片/附件、HTML 渲染或实际投递；不做任何网络请求。
- **不是法律意见。** `--compliance` 的三项只是信息级清单提醒，不判断适用法域、不构成 CAN-SPAM / GDPR / PECR / CCPA 等合规结论，也不替代法务审阅。`sender` 元数据由你负责真实；`to` 仅作元数据保留，不做校验或去重。
- **启发式会有误报与漏报。** 垃圾词按整短语匹配：`FreeAgent`、`ClickUp`、`urgently`、`Winnerbase` 这类词内片段不会命中，但真的叫 `Act Now Labs` 的产品名或正常的 “limited time offer” 会被命中——可用 `--rules` 替换词表。词表不追求覆盖所有垃圾词；未命中不等于措辞安全。
- **全大写是统计而非语义。** 常见缩写（`API`/`CRM`/`JSON`/`SAAS` 等 82 个）与长度 <4 的词被排除，且至少需要 2 个全大写词才报告；但把品牌名全大写（如 `HUBSPOT SALESFORCE`）仍可能被计入。单字感叹/全大写词受上下文影响，阈值可调。
- **问号、问句、CTA 均为词面启发式。** `?`/`？` 计数不等于语义问句识别；反问、引用、URL 参数（URL 已掩码）之外的情况可能偏差。CTA 依赖短语列表，同义表达可能漏报，正常礼貌用语（如 `let me know`）可能被归入回复类；默认 2 类只给 low 提醒，3 类才 medium。
- **中文词数与句长按字符近似。** 没有分词词典：中文每个汉字计 1 个“词”，与英文空格词数不等价，因此默认 180/300 与 32/55 对中英文的体感不同，建议按语言用 `--rules` 调整。句长按标点/换行切分，小数点、缩写或省略号可能造成低估；引用块、主题前缀（Re:/Fwd:）不特殊处理。
- **链接识别覆盖常见写法而非全部。** 支持 Markdown 链接/图片、带双/单引号 href 的简单 HTML `<a>`、`<https://…>` 自动链接与裸 `http(s)://` / `www.`；不解析脚注式引用链接、复杂 HTML、`mailto:`、纯域名（无 `www.`）、深层嵌套括号 URL、二维码或图片中的链接。Markdown/HTML 锚文本仍会被当作可见文案检查（包括其中命中的垃圾词），只有 URL 目标被掩码。
- **合并标签识别有边界。** 任意 `{{…}}` 与 22 个常见 `[标签]`、`placeholders` 列表中的自定义 token 会被报 high；`[PDF]`、`[Demo]` 等非标签方括号不报。若正文故意讨论模板语法（如文档示例），可用 `placeholder_labels` 调整；`placeholders` 对象是朴素字面替换，不执行模板逻辑，替换后的文本会重新参与全部检查。超过 80 字符的 `{{…}}` 不匹配双花括号规则。
- **CI 徽章状态**：徽章指向 `uppercrusteve/coldcheck` 的 `main` 分支工作流；在仓库创建并首次推送前不会显示绿色状态。本项目交付前不发布、不推送。
- **可调范围有限。** 数字阈值、词表、标签、缩写与 CTA 类别可调；严重级别映射、扣分权重（30/15/5/0）、等级区间、规则 id 和二进制规则（如 `bare-link` 固定 low）固定。调整阈值不会让工具变成送达率或法律意见引擎。
