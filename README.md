# Rubric Paper Grader (v2.5)

**AI 模拟大学教授按学校官方 Rubric 打分、生成原生 Word 红线修订与中文批注、并在降 AI 后极简微调与自动排版的学术 Skill。**

Calibrated university-examiner Skill for **Codex / Antigravity / Claude** — automatically extracts criteria & weights from your course Assignment Brief / Grading Rubric, outputs native Microsoft Word Track Changes (`<w:del>` / `<w:ins>`) + sidebar Chinese comments via a **zero-dependency Python stdlib** script, and aligns Word formatting (font, size, line spacing, margins, APA/Harvard hanging indent) without rewriting your text.

> 📦 **一键下载免解压 `.zip` 技能包 + 30 秒图文安装教程 + 视频实操演示**：[https://royxuezhang.com](https://royxuezhang.com)

---

## 核心特性 / Key Features

1. **自动识别任意学科官方 Rubric 权重（绝不写死权重）**
   - 直接读取你上传的课程 `Assignment Brief / Syllabus / Grading Rubric`（PDF 或 Word），自动提取评分维度、百分比权重、字数/页数和格式要求。
   - 内置 5 条经真实评分对齐的校准规则：按学位层次与单节字数预算评判、先锚定优势再定档、区分官方 Rubric 与辅助模板、语言问题不跨内容项重复扣分。
2. **原生 Microsoft Word 红线修订 + 右侧中文批注（零外部依赖）**
   - 内置纯 Python 3.9+ 标准库脚本 `scripts/apply_word_revisions.py`，直接操作 OOXML 生成真正可逐条「接受 / 拒绝」的 Word 红线修改与右侧中文教授批注，不覆盖原稿，自动保护表格、脚注、超链接与域代码。
3. **证据锁（零编造）与分阶段编辑纪律**
   - 缺数据、缺文献或教材模型子项未核实时，只挂 `[仅批注·待补材料]` 中文侧边批注，绝不编造虚假引用或数字。
   - 区分 **Mode A（只打分）**、**Mode B（降 AI 前大改拉分）**、**Mode C（降 AI 后 / 纯手写极简微调 + 按 Brief 自动排版）**；Mode C 严控正文词级改动率，润色建议一律退入侧边批注，并自动统一字体、字号、行距、页边距与参考文献悬挂缩进（不动正文文字，0 额外 AI 率风险）。

---

## 目录结构 / Repository Structure

```text
rubric-paper-grader/
├── SKILL.md                                # Skill 主规则（三模式调度 + 5 条校准规则 + 证据锁）
├── references/
│   ├── marking_bands_reference.md          # 无官方 Rubric 时的定性诊断参考档位
│   └── anti_ai_fingerprint_rules.md        # 降 AI 后极简修错纪律与去机械 AI 句式核对表
└── scripts/
    └── apply_word_revisions.py             # 零依赖 Python OOXML 原生 Word 红线/批注/排版脚本
```

---

## 30 秒安装 / Quick Install

### 1. Codex（推荐）
- **最省事**：前往 [https://royxuezhang.com](https://royxuezhang.com) 下载打包好的 `rubric-paper-grader.zip`，直接拖进 Codex 对话框发送 `安装这个skill`；
- **或用 Git 直接克隆到本机 Codex Skills 目录**：
  - Windows：`git clone https://github.com/huangroy333-commits/rubric-paper-grader.git "$HOME/.codex/skills/rubric-paper-grader"`
  - macOS / Linux：`git clone https://github.com/huangroy333-commits/rubric-paper-grader.git ~/.codex/skills/rubric-paper-grader`
- 装好后新开对话，输入 `$ru` 选中 **`Rubric Paper Grader`** 即可使用。

### 2. Antigravity
- 将本仓库放入工作区 `.agents/skills/rubric-paper-grader/`（或全局 skills 目录），重启/新开对话即可自动加载。

### 3. Claude（Web / Desktop）
- 前往 **Settings → Capabilities / Skills**，直接上传包含 `SKILL.md`、`references/` 与 `scripts/` 的 `rubric-paper-grader.zip` 并开启。

---

## 四句常用指令 / Ready-to-Use Prompts

将你的 **英文论文 Word** 和 **学校官方 Rubric / Syllabus（PDF 或 Word）** 一起拖入对话窗口：

| 场景 | 直接复制发送 |
|---|---|
| **① 初稿打分 / 改后复评** | `$rubric-paper-grader 对照这份评分标准，先给这篇论文打分，先别改稿。` |
| **② 大改拉分（出红线 + 中文批注）** | `对照这份评分标准大改这篇论文，输出带红线修改和中文批注的 Word。` |
| **③ 降 AI 后极简微调 + 自动排版** | `$rubric-paper-grader 这篇已经降完 AI 了，跑第四步极简微调，只修致命错、润色建议放侧边批注，并按学校要求调好排版。` |
| **④ 纯自己手写（只挂批注 + 排版）** | `$rubric-paper-grader 这篇是我自己写的，只挂中文批注查漏补缺，并按学校要求调好排版，不要重写我的句子。` |

> 💡 **进阶提示**：如果课程提供过带分数的往届高分范文（Exemplar），可以与 Rubric 一起上传，在指令中注明「参考这份范文的给分尺度进行校准」，估分会更贴近任课教授本人的松紧标准。

---

## 适用范围与声明 / Scope & Academic Integrity

- **适用场景**：本科与授课型硕士英文论文（Essay / Report / Case Study / Literature Review，5,000 词以内最佳；大论文建议按章节分批审阅）。不适合纯数学公式推导或纯代码作业。
- **独立检测提醒**：不同论文的降 AI 表现存在波动，交稿前请务必自行核查格式、引用与学校规定的检测要求。
- **学术规范声明**：本 Skill 定位为「按课程评分标准自查缺陷、理解扣分点与规范排版」的辅助审阅工具，请严格遵守所在院校的学术诚信政策。

---

## 致谢与灵感来源 / Acknowledgements

本 Skill 整合了社区开源文档修订与学术去 AI 味诊断的工程思路（包括 Anthropic 官方 DOCX XML 修订理念、`blader/humanizer` 去套话检查模式以及学术审阅防编造规范），并针对海外高校 Rubric 打分与 Word 原生修订稳定性做了零依赖重写。

更多免费工具包、完整实操视频与安装指引：[https://royxuezhang.com](https://royxuezhang.com)
