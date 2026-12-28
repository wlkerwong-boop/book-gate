# bookgate · 质量闸门优先的 AI 书籍翻译流水线

> 市面上的 AI 翻译工具解决的是"翻得快"；bookgate 解决的是**"翻完怎么知道它没翻错"**。

一条把外文书变成中文 epub 的流水线，每个环节都有守门人：段落数不对、数字丢了、否定词没了、引语被改成转述、术语前后不一——都会在落盘前被拦下。改不动的硬伤交给三家模型联合审校，只挑错、不改写，最后落成唯一命中的字符串替换。

写给**愿意为质量多跑几步**的人。如果你只想十分钟翻完一本爽文，这个仓库帮不上你。

---

## 不懂命令行？双击就行

**Windows x64 真机未验，macOS（Apple Silicon / Intel）真机未验。** Windows 包未签名，Mac 包没有 Developer ID 签名、未公证，SmartScreen 或 Gatekeeper 可能拦截。

1. 在 [Releases](https://github.com/wlkerwong-boop/book-gate/releases) 找到带平台 ZIP 的正式版。Windows 选 `windows-x86_64`，Mac M 系列选 `macos-arm64`，Intel 选 `macos-x86_64`。首次发布前可使用通过自检的 CI 构建产物，先解开外层压缩包。
2. 完整解压平台 ZIP，双击 **安装.bat**（Windows）或 **安装.command**（Mac）。包内已带 Python、PDF 和封面依赖，安装与自检可断网运行。
3. 打开用户主目录的 **Bookgate**，双击 **找书**、**开始翻译** 或 **读书笔记**。拖入电子书或粘贴路径，翻译和笔记需选择 AI，也可以使用本机已配置的 Ollama。扫描件 OCR 另需 Tesseract 和语言包。

书架、工作区、输出和密钥仍在 `~/Bookgate` 下。双击「自检」可离线检查安装和模拟出书。三个业务入口每 24 小时最多自动检查一次更新，发现新版时询问，输入 y 才下载，校验通过后下次启动生效。也可双击「检查更新」。

[构建命令、更新清单、回退与验证范围](docs/distribution.md)。原有 `bash installer/build_package.sh` 仍生成需预装 Python、联网安装依赖的源码朋友版。

---

## 找书、翻译、笔记可单独使用

```bash
bookgate find --book 书.epub                    # 上传到本机书架
bookgate find 书名                              # 按文件名查书架
bookgate find Conrad --online                   # 另查 Open Library 书名、作者和作品链接
bookgate translate --book 书.epub --provider ollama --yes
bookgate notes --book 原书.md --provider ollama --yes
```

在线找书只发送关键词，返回书目链接，电子版可得性与授权需自行核实。翻译和笔记直接读取所选文件，使用云端模型时会把文本发送给所选服务。仅处理有权使用的书。

`notes`（别名 `mindmap`）按提取顺序逐章、逐块阅读原书，核对每块原文摘录，再从全部章节归纳 4–7 个主题。每次请求的材料 JSON 上限为 6,000 字符（不含指令，不等同于模型 token 数）。归纳材料超限时分批提炼多个主题侧面，每个候选保留原章号或块号和侧面序号。再次超限只压缩候选文字，保留全部原号与证据映射。每条依据均回查对应章摘要、主题解释或块摘要与摘录中的连续 8–50 字。单项超限或无法合并时停止并报错。来源链接仅指向该主题引用的原章号或章内块号，逐条依据见 reading.json 的 evidence。每章单独生成 1–7 个主题，内容较少时可以只有一个。每个主题包含简单解释、例子或类比、常见误解与纠正。模型理解和自拟类比仍需对照原文核实。

打开 `输出/<书名>-笔记/导图.html`，点主题展开，沿来源链接从全书跳到章节、再到原文摘录。可切换章节、缩放和滚动，打开导图无需联网。旁边的 `笔记.md` 和导图由同一次阅读的 `reading.json` 生成。每次运行都会重新阅读，失败时不发布半本笔记。可用 `--out` 指定新目录。

章节边界取自 EPUB 的 spine 正文文件、PDF 提取器或文本标题（Markdown 的一至三级标题、独立成行的“第一章 标题”或“Chapter 1”）。无标题文本按长度分段。请核对抽取结果，尤其是扫描件、图表、一个文件包含多章的 EPUB。笔记支持 `--ocr`，须整书处理。

## 它拦得住什么（都是真实踩过的）

| 事故 | 现在会被谁拦住 |
|---|---|
| `"social" doesn't refer to…` 译成"指的是…"（否定词整体消失） | 否定闸门 |
| 一整段 5 处百分比、样本量全部蒸发 | 逐段数字闸门 |
| 模型中途截断，交了半段就收工 | 段落过短闸门 |
| 同一术语前半本"青少年"、后半本"少年" | 术语锁定 + 归一 |
| 引语 `"...", he said.` 被照搬成「……，」他说 | 引语标点规则 + 引号计数闸门 |
| 文风改写把「住过」改成「体验过」、「聊到最后」改成「临别时」 | **语义守门**（逐段判等价，改坏就退回） |
| 一个引擎抽风只交半段，整批作废 | **多引擎对译**（另一引擎顶上，闸门择优） |

## 三条设计主张（每条都有代价）

**1. 逐批守门，而不是翻完再校**
每翻完一批就过一遍闸门，只用文本本身判断，不调模型，零成本。错误不会滚成雪球。代价：失败批要重跑，吞吐降一档。

**2. 不让文风层裸跑**
让中文更好看的那一步，同时是把意思改掉最多的一步——实测 360 段改写里 89 段（24.7%）被改坏。所以文风层后面必须跟语义守门，改坏的退回原译。

**3. 初译用两个引擎，不赌一个模型**
同一模型两次跑分差能到 38%，单引擎撑不起一本 15 万字的书。两个独立初译 + 闸门择优 + 裁判决胜，把"运气"摊平成"下限"。代价：token 与时间翻倍。

## 实测数字（不是承诺，是跑出来的）

同一本书，152,000 字，三种做法盲评（匿名打乱、10 组对照、第三方模型当裁判）：

| 做法 | 翻译腔分 | 胜出段数 |
|---|---|---|
| A：规则 + 逐批守门 | **3.53** | **5** |
| B：裸翻（同一模型） | 6.87 | 0 |
| C：另一家模型 + 同一套规则 | 2.89 | 5 |

**方法比模型值钱**：同一家模型，加规则从 0 胜变 5 胜；两家模型在同一套规则下打成 5:5。
代价是 C 的最长句 111 字、带网络腔、字数多 6.9%，所以赢的是 A。

**但这条结论不普适**——换一本书、换一种文体，裸翻也可能赢。见下面的竞品对照，我们把它写出来而不是藏起来。

文风层的实测代价，第二本书（55,000 字）：

| 阶段 | 腔分 | P0 硬伤 / 70 组样本 |
|---|---|---|
| 直译 | 4.83 | — |
| + 文风层 | **3.01** | 0.90 |
| + 语义守门（退回 89/360 段 = **24.7%**） | 3.42 | **0.64** |

## 和竞品的对照（同一模型、同一原文、同一把尺子）

对照组用主流开源工具 `bilingual_book_maker`（8k★）的**默认提示词原文**，就是它仓库里的两句：

```
system: You are a professional book translator. Translate given paragraphs into
        {language} and be accurate, faithful, and fluent.
        Return translated {language} paragraphs only.
user:   Translate the following paragraphs into {language}. Text:
```

同一模型（DeepSeek）、同一份 828 词原文、6 段一批，跑三轮。**同一批译文，换裁判，结论就翻**：

| 裁判 | 裸提示词平均腔分 | bookgate 平均腔分 | 闸门报错（裸/我们） | 胜负 |
|---|---|---|---|---|
| DeepSeek（与两个候选同族，有自评偏好） | 14.48 | **12.73** | 2 / 1 | 裸提示词 **2 : 1** |
| Kimi（第三方，不同家族） | 14.22 | **12.49** | 2 / 1 | bookgate **3 : 0** |

**这张表最有用的不是胜负，是"胜负会翻"**：三轮、6 段一批的盲评，选不出谁更强。所以我原来那句"方法比模型值钱"只在 10 组 × 三个裁判的规模下站得住，在小样本上不成立。任何小样本 A/B 只要没写明裁判是谁，结论都不可信——包括对手写的，也包括我写的。

## 同一引擎、同一本书：工具对工具

两章伊索寓言（10 段，公有领域），**同一个引擎（本机 codex）**，一个用 `bilingual_book_maker`（8k★，默认设置），一个用 bookgate：

| 指标 | bilingual_book_maker | bookgate |
|---|---|---|
| 翻译腔分 | 3.76 | **1.49** |
| 汉字数 | 283 | 304 |
| 闸门报错 | **1**（段数 3≠4，译文把两段并了） | **0** |

它的译文（原文照录）：

> 于是北风使出全力吹了起来，可它越是猛吹，旅人就越把斗篷裹紧；最后，北风只好放弃了

我们的译文：

> 北风越吹越猛，旅人却把斗篷裹得越紧。吹到最后，北风认了输。

差距不在"会不会译"，在**它把两段并成了一段而没有任何人发现**——这正是闸门存在的理由。样本只有 10 段，别当统计结论，当成"事故会不会被看见"的演示。

**所以这个项目的卖点不是"提示词更强"**——提示词谁都能抄，一分钟的事。

真正的差异在后面几步，这些竞品都没有：

| 能力 | 只换提示词 / 同类工具 | bookgate |
|---|---|---|
| 段落数/截断/数字/否定/术语 自动拦截 | ✗（实测漏了段数） | ✓ 逐批零成本 |
| 文风层 + 语义等价守门 | ✗ | ✓ 实测拦下 24.7% 漂移 |
| 三家角色审校 → 可执行替换（唯一命中） | ✗ | ✓ |
| 双引擎对译 + 裁判决胜（带证据留档） | ✗ | ✓ `bookgate duel` |
| 成书体检（封面/nav/ncx/spine） | 部分 | ✓ |

**我们也不做的宣称**：不比竞品快（双引擎慢一倍）、不比竞品便宜、不保证规则在每种文体上都赢。规则在学理/政策类文本上收益最大，在口语记叙文上要放宽。

## 库级对照：19,260 词、四臂、两裁判

拿一本 2025 年教育类非虚构的第 4、5、8 章（11 批 / 218 段 / 19,260 词），**只换一个变量**：

| 臂 | 引擎 | 方法 | 翻译腔分 | 闸门报错 | 专名残留英文 | 直角引号「」 |
|---|---|---|---|---|---|---|
| A | DeepSeek | 行业默认提示词 | 21.70 | **15** | 25 | 0 |
| B_v1 | DeepSeek | 规则 v1 | 18.53 | 5 | 42 | 222 |
| B | DeepSeek | 规则 v2 | 17.68 | 6 | **6** | **0** |
| C | DeepSeek | 规则 v1 + 闸门重试 | 18.43 | **3** | 46 | 211 |
| **D** | **codex** | **规则 v2** | **13.75** | **0** | **0** | **0** |

盲评（24 组段落级、匿名、左右随机）：A vs B **71%**（Kimi）/ **58%**（codex）；B vs D **75%**（Kimi，D 更好）。

三条结论，全部可复现：

1. **方法有用，但幅度有限**：同一引擎，21.70 → 17.68（−18.5%）。
2. **引擎的影响不比方法小**：同一套规则，17.68（DeepSeek）→ 13.75（codex）（−22.2%）。
3. **闸门管的是裁判看不见的错**：A 臂 15 处硬错（10 批整段丢数字），盲评里它照样赢了 29% 的段落。读者感觉不到"这段少了五个百分比"。

完整方法、原始数字、以及**这份对照不能证明什么** → [`docs/bench-report.md`](docs/bench-report.md)。

## 文学类对照：腔分和盲评会一起骗人

同一套四臂，换一部公有领域的文学作品（Conrad《黑暗的心》，12 批 / 18,731 词 / 80 段）：

| 臂 | 腔分 | 长句占比（原文 16.0%） | 句子数 | 盲评 |
|---|---|---|---|---|
| A 裸提示词 | 11.80 | 19.2% | 1.03× | — |
| B 规则 v2 | 9.81 | **16.3%** | 1.03× | A vs B：B 胜 **67%** |
| C 规则+闸门 | 9.39 | 16.5% | 1.02× | — |
| **D codex** | **6.54** | **10.4%** | **1.22×** | B vs D：D 胜 **75%** |

D 的句子数比原文多 22%——它把 Conrad 的长句劈碎了。腔分给它最高分，盲评裁判也选它。

**这说明什么**：腔分和盲评都只问"读起来顺不顺"，都不问"像不像这个作者"。文学文本上必须先看**句长分布漂移**，再谈谁译得好。

`gates.style_drift()` 就是干这个的：长句占比漂移 >5 点、或句子数增加 >15%，报错。四臂里只有 D 被拦。

另外两个坑也在这轮踩到并修了（都属于**闸门误报**）：
- 中文用"到…才""除非""否则"表达否定，逐字对否定词会把正确译文判成错译 → 放行这些句式
- 阿拉伯数字写成汉字（60 → 六十）也算法 → 补数字→汉字展开表（但个位数不展开，收了会漏判真缺失）

完整数据、修法、以及**这轮不能证明什么** → [`docs/bench-report-fiction.md`](docs/bench-report-fiction.md)。

## 30 秒上手

```bash
pip install -e .            # 无第三方依赖，只用标准库（PDF 需要 PyMuPDF）

bookgate extract book.epub --root mybook     # 抽章 → mybook/src/00.txt…
bookgate jobs    --root mybook               # 切批 → mybook/jobs.json（每批 ≤1800 词）

# 单引擎
bookgate translate --root mybook --engine codex --model <你的模型>

# 双引擎对译（推荐：两个独立初译，闸门择优，可选裁判决胜）
bookgate duel --root mybook --engines codex:gpt-x,kimi --judge api:deepseek \
        --term "sanctuary=避风港"

bookgate terms   --root mybook --suggest --engine api ...   # 抽术语表 → mybook/glossary.tsv
bookgate translate --root mybook --glossary-file mybook/glossary.tsv \
        --style-guard                        # 文学文本加 --style-guard：劈句就重译那批
bookgate style   --root mybook               # 风格漂移体检（文学必查）
bookgate report  --root mybook               # 一页质量报告 → mybook/report.md

bookgate voice   --root mybook               # 文风层（可选，但建议）
bookgate semantic --root mybook              # 使用 voice 后，先确认改写再拼书
bookgate build   --root mybook --out 中文版.epub \
        --title "书名" --author "作者" --cover cover.jpg
bookgate qa      中文版.epub                  # 体检
```

### 文学文本的额外两步

```bash
# 1) 先定术语：不喂词表，同一人名会在几十批里出现三四种译法
bookgate terms --root mybook --suggest --engine api --base-url ... --model ...
#    输出 glossary.tsv，ambiguous 的（Hope/Grace 这类）自动跳过，避免定错

# 2) 翻译时开风格守卫：某批把长句劈成短句，自动带补丁重译一次，取漂移小的那版
bookgate translate --root mybook --glossary-file mybook/glossary.tsv --style-guard
```

实测依据（《黑暗的心》）：codex 版句子数比原文多 22%、长句占比 16%→10.4%，腔分却给它第一。开守卫后漂移回到 ±1 点内。

## 能吃三种输入：epub / PDF / 纯文本

```bash
bookgate extract book.epub --root mybook      # 按 epub 的块结构取段
bookgate extract book.pdf  --root mybook      # 需要 pip install 'bookgate[pdf]'
bookgate extract book.md   --root mybook      # 纯文本 / 复制的 markdown
bookgate check   book.pdf  --root mybook      # 抽完体检：丢没丢字、有没有噪声
```

PDF 不比 epub——它没有"段落"，只有一行行按坐标摆好的字。直接按行翻是满地断句，
只按块又常把整页并成一段，所以取文时按行重建结构：

| 处理 | 为什么 |
|---|---|
| 按**行距 + 首行缩进**重切段落 | 块常把整页并成一块（见过 1,612 词的"段"） |
| 复合词保留连字符、拆词接回 | 查系统词典判断：`left-to-right` / `well-known` 保留，`transla-/tion` 接回 |
| 页眉页脚按"跨页重复"删，页边取页高 15% | 中文书页眉是单字"河""山"，固定在 68pt，固定 70pt 的边线抓不到 |
| 目录页整页丢（结构判据） | 没有点线的目录会当正文混进来；**不认"目录"字样**，否则页眉印着 Table of Contents 的书整本被丢 |
| 跨页断句缝回去 | 页边界会把一句话切成两半，缝完再切掉 >2500 字的巨段 |
| 表格按行重组成 `a ｜ b ｜ c` | 不重组会被拆成几十个"段"（16 页论文 500+ 碎片） |
| 脚注按字号挪到章末【注释】 | 留在原位会插进正文中间，毁掉语义 |
| 双栏按 x 坐标先分栏 | 按内容流顺序会把左右栏交错 |
| 分章：书签 → 字号 → 兜底 | 第一个标题之前的封面/摘要补成「前置」，不许丢 |

**扫描件也能进**（需要 tesseract）：

```bash
bookgate extract 扫描版.pdf --root mybook --ocr --pages 18-27   # 先试 10 页
bookgate extract 扫描版.pdf --root mybook --ocr                 # 满意了跑整本
```

每页结果落盘缓存：411 页的书第一次约十几分钟，中断后重跑只补没做的页
（实测 10 页首次 16 秒、二次 0.13 秒）。不带 `--ocr` 遇到扫描件会直接报错并说明两条路，
不装死。加密 PDF 同样明确报错给解密命令。

### 抽完自己检：`bookgate check`

```bash
bookgate check 书.pdf --root mybook                 # 覆盖率 / 噪声 / 段落粒度
bookgate check 书.pdf --root mybook --truth 原文.txt # 有原文时算"丢了多少字"
```

退出码非 0 就是没通过，能直接进 CI。检查逻辑在 `bookgate/check.py`，
bench 里的 `bench/pdf_check.py` 是同一份的薄壳。

### 实测（四份真文件 + 一份有标准答案的合成书）

| 文件 | 页数 | 覆盖率 | 段数 | 中位段长 | 结论 |
|---|---|---|---|---|---|
| 《河山》中文书 | 489 | **0.983** | 3,962 | 70 字 | PASS |
| 双语《美国教育的地下历史》 | 440 | **0.982** | 7,731 | 136 字 | PASS |
| BERT 论文（双栏 + 满页表格） | 16 | **0.977** | 627 | 33 字 | PASS |
| 《黑暗的心》排成 45 页的书（有原文对照） | 45 | 0.974 | 108 | 725 字 | PASS，8 字窗口命中 **0.976** |
| 《第三帝国的语言》411 页扫描件 | 411 | — | — | — | 要求 `--ocr`；10 页 16 秒 |

改前改后的关键数字：BERT 覆盖率 0.932 → **0.977**、段数 1,005 / 中位 6 字 → **627 / 33 字**；
河山页码残留 140 → **0**；双语书巨段 2 → **0**。合成书那 2.4% 的缺口全部来自连字符与
破折号的接法差异，逐条查过，**没有整句丢失**。

细节、每种失败模式的处理依据与已知限制：**[docs/pdf-extraction.md](docs/pdf-extraction.md)**。

## 没有 DeepSeek / codex 也能用

工具不绑定任何一家。翻译要一个模型，剩下全是本地逻辑（闸门、术语、报告、出书都不联网）。

```bash
bookgate providers                      # 看内置预设
bookgate init --root mybook --provider ollama   # 写 mybook/bookgate.json，之后不用再带参数
bookgate translate --root mybook
```

| 预设 | 要什么 | 说明 |
|---|---|---|
| `openai` `deepseek` `moonshot` `zhipu` `qwen` `openrouter` | 一个 key | 任何 OpenAI 兼容接口，改一个词就换家 |
| `ollama` `lmstudio` `vllm` | **什么都不要** | 本地跑，不联网、不要 key |
| `codex` `kimi` `agy` | 本机已登录的 CLI | 零 key，但有额度 |

自定义后端（自建网关、公司内网）：

```bash
bookgate translate --root mybook --engine api \
    --base-url http://10.0.0.5:8000/v1 --api-key-env MY_KEY --model my-model
```

**注意：没有 key 时不会静默失败**，会明确告诉你缺哪个环境变量，并提示可以改用 `--provider ollama` 本地跑。

这条链路有离线测试兜底（`tests/test_providers.py` 6 例）+ `bench/mock_server.py`（假的 OpenAI 服务）：
用 mock 跑完 抽段→翻译→闸门→报告 全程 0.5 秒，不碰外网。**闸门照样会把占位译文拦下来**——这是设计，不是毛病。

## 三种引擎接法，都不需要改代码：

```bash
# 1) 本机已登录的编码 agent（零 API key）
bookgate translate --root mybook --engine codex --model gpt-x
bookgate translate --root mybook --engine agy  --model <gemini 模型>
bookgate translate --root mybook --engine kimi

# 2) 任何 OpenAI 兼容接口
bookgate translate --root mybook --engine api \
    --base-url https://api.deepseek.com/v1 --api-key-env DEEPSEEK_API_KEY --model deepseek-chat

# 3) 只跑某几批（补跑失败批次）
bookgate translate --root mybook --only 03-01,03-02
```

自检：

```bash
pytest -q tests/test_gates.py                   # 闸门单测，不碰模型（秒级）
python3 tests/smoke.py --engine codex           # 两章伊索寓言，端到端
python3 tests/duel_test.py                      # 双引擎对译流程
```

## 流水线

```
抽取  →  切批  →  逐批翻译 ─┬→ 机械闸门（段数/字数比/截断/英文残留/删改标记）
                            ├→ 事实闸门（逐段数字、缩写、引号对数）
                            ├→ 语气闸门（否定词）
                            └→ 体例闸门（术语锁定、引号体例）
                     ↓
                 文风层  →  语义守门（逐段判等价，改坏退回）
                     ↓
            三家联合审校（翻译家/编辑/出版商，只挑错）
                     ↓
            P0 → {find, replace}（唯一命中才落地）
                     ↓
                   出书 + 体检
```

闸门只用文本本身判断，不调模型，所以每批翻完就能零成本跑一遍。这就是"逐批守门"和"翻完再校对"的区别：**错误不会滚成雪球**。

## 双引擎对译（`bookgate duel`）

选择顺序，按成本从低到高：

1. 只有一个候选过闸门 → 直接要它
2. 都过闸门 → 先比机械指标（腔分、字数比），差 ≥0.6 分就不花裁判钱
3. 指标接近 → 交裁判，只回答"谁更准确、为什么"，**不许改写**
4. 都不过闸门 → 取错误最少的，并把证据写进 `meta/<批次>.json`

每批的胜者、裁判理由、两个候选的指标都落盘，事后可以审计"这本书到底哪几批是哪个引擎写的"。

实测两批（伊索寓言样本，样本很小，只证明流程能跑通，不证明谁更强）：

```
00-00 ok ← codex   judge: A更简洁准确，B有冗余和翻译腔
01-00 ok ← kimi    mech 8.02/0.0
```

注意 `01-00`：codex 那一路腔分 8.02，kimi 0.0——**腔分低不等于译得好**（kimi 那段偏短）。机械指标只是筛子，最终仍要闸门 + 裁判 + 人工抽查这三层。

### 要不要逐段拼？（实测：多数情况不要）

`duel` 支持 `--arbitrate paragraph`：两臂都过闸门后，按段落让裁判选。听着应该更强，实测相反：

| 版本 | 腔分 | 闸门错 |
|---|---|---|
| DeepSeek + 规则 | 17.68 | 6 |
| codex + 规则 | **13.75** | **0** |
| 逐段拼（75% 取自 codex） | 14.67 | 1 |

盲评（24 组，Kimi）：拼版 7 : 9 输给 codex 单臂。原因是**仲裁者比被仲裁的臂弱**——用 DeepSeek 当仲裁，它留下的那 25% 段落把整体往下拉。

规矩：**两臂腔分差 ≥2 就别拼**，直接选强的那臂；只有两臂接近、且仲裁者不弱于两者时，拼才有意义。

## 三家审校怎么用

```bash
bookgate audit pack  --root mybook --book-meta "作者《书名》，文体特征一句话"
# 把 mybook/audit_pack.md 连同角色提示词分别喂给三个模型，存成
#   mybook/audit_codex.md / audit_gemini.md / audit_kimi.md
bookgate audit merge --root mybook     # 合并去重，按"几家同时开炮"排序
bookgate audit fix   --root mybook     # 生成 P0 → 替换对的提示词
bookgate fix --root mybook --file fixes.json
```

唯一命中规则写在代码里：`find` 在全书出现 0 次或 ≥2 次一律弃用并记录。宁可不改，也不改错地方。

## 目录结构

```
bookgate/
  extract.py     epub / pdf → 段落（PDF 按行距与缩进还原段落，脚注分离）
  translate.py   切批 + 并发 + 断点续跑 + 逐批过闸门（段数不符自动重试一次）
  duel.py        双引擎对译 + 闸门择优 + 裁判决胜 + 证据留档
  gates.py       四类闸门 + 翻译腔体检（可量化）
  voice.py       文风层 + 语义守门 + 归一
  audit.py       证据包 / 合并 / P0 → 替换
  epub.py        拼章 / 出书 / 体检 / 自动生成封面
  engines.py     codex / agy / kimi / OpenAI 兼容接口
  cli.py         命令行
bench/
  compare_prompts.py   和"裸提示词"的对照基准（复现上面那张表）
```

## 已知局限（别被 README 骗了）

1. **P0 密度不是单调下降的**。同一本书连跑四轮审校，修掉 78 条硬伤，P0/样本对 0.90 → 0.71 → 0.79 → 0.64。修错能压，但压不到 0；决定上限的是初译质量。
2. **审校角色提示词必须每本重写**。把 A 书的提示词套到 B 书，模型会按错的文体标准开炮，三轮数字全作废（真事）。
3. **规则不是普遍更强**。口语记叙文上裸翻可能赢，见竞品对照。
4. **CLI 引擎不稳定**。实测：Gemini 会撞额度或用工具被拒；kimi 输出带项目符号和会话尾巴（已在 `_strip_fence` 清洗）。对译的第二个引擎最好是 API，别假设 CLI 一定交东西。
5. **只做中译**。术语表、文体判断、六条判据都是为中文写作习惯写的。
6. **输入支持 epub / pdf / UTF-8 txt、md**。docx、mobi 没做。
7. **不解决版权**。能用它翻什么，取决于你手上有什么权利。

## 授权与免责

MIT。仅用于你拥有翻译权的文本：自有作品、公有领域、或已获授权的材料。仓库不含任何书籍内容。
