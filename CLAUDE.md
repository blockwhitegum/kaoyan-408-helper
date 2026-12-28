# CLAUDE.md — 给接手本项目的 agent

「考研备考助手」：本地运行的考研复习进度 + 刷题软件，覆盖 **计算机 408 / 数学一 / 数学二** 三门。
Flask 后端 + 原生 JS 前端，数据全在本机 `data/`，不联网。

- 详细交接与待办：[`docs/进度与交接.md`](docs/进度与交接.md) ← **先读这个**
- 用户功能说明：[`README.md`](README.md)

## 跑起来

```bash
py app.py          # 端口 8408；NO_BROWSER=1 可禁用自动开浏览器
```

**本机 `python` 是坏的 Windows Store 快捷方式**（静默失败，bash 里退出码 49、PowerShell 里 9009）。
一律用 `py`。中文输出加 `PYTHONIOENCODING=utf-8`（控制台是 GBK，`print` 含 emoji 会 UnicodeEncodeError）。

停服务器不要用 `taskkill //IM python.exe` —— 会把自己的后台切图任务一起杀掉（踩过）。

## 结构

```
app.py                 后端全部逻辑（数据层 / PDF / OCR / 题库 CRUD / 数据包导入 / 备份）
static/
  index.html           单页应用骨架
  app.js               前端全部逻辑
  data_syllabus.js     三门考试的大纲树 + 真题卷面结构（改这里等于改数据模型）
  mathmd.js            LaTeX + 精简 Markdown 渲染
  vendor/katex/        内置 KaTeX，离线渲染公式（604KB）
seed/                  内置原创题 148 道（q_<科目>.json）
tools/
  daguan_cards.py      导图海报切卡引擎（可单独运行做可视化检查）
  make_daguan_pack.py  单个专题 -> 题库数据包
  run_daguan_all.py    全部专题批量出包（断点续跑）
  import_packs.py      批量把数据包导入运行中的软件（预览 / --go 写库）
docs/                  格式说明 / 导入指南 / 进度交接
data/                  用户数据（不要提交、不要随意删）
```

## 关键约定（改之前必读）

**id 体系**：考试 `408`/`math1`/`math2`；科目 `ds co os net`（408）、`m1g m1x m1p`（数一）、`gs xd`（数二）；
考点 id = 科目+章号-题号，如 `m1g6-3`、`gs3-2`。全部定义在 `static/data_syllabus.js`。

**数一没有复用数二的 gs/xd**：数一高数 8 章、数二 5 章，章节结构对不上，共用会让进度错位。

**数学二考点与旧版 `考研数学二进度管理.html` 严格 1:1**（高数 9/10/8/6/7、线代 3/6/4/4/3/3 = 63 个）。
`/api/import-mathbak` 的迁移映射 (`g3-2`→`gs3-2`、`x1`→`xd1`) 依赖此顺序，**改大纲顺序会破坏旧版数据迁移**。

**公式渲染只对含 `$` 的内容生效**，纯文本仍走 CSS `pre-wrap`——这是为了保住 408 题目里的代码缩进。
见 `static/app.js` 的 `isRich/qBody/qInline/qPlain`。

**写接口必须加 `@locked`**：`load_data → 改 → save_data` 不是原子的，并发会静默丢数据。
新增写接口忘了加装饰器就是 bug。

**题目字段**：`type(single/fill/comp) subj ch stem opts ans ansText expl src diff img ansImg tags core`，
外加来源标识 `packId`（数据包导入）/ `migId`（旧版迁移）。
**新增字段时** `_clean_question` 和 `api_questions_edit` 的 PUT 保留逻辑都要同步，
否则编辑一次就丢字段（`packId` 曾因此丢失，导致重新导入产生重复题）。

**做题记录**：`{attempts, correct, wrong, fav, mastery, note, last}`。
`mastery` 是 0未做/1完全不会/2不熟练/3已掌握；`wrong = mastery < 3`（错题本口径）。

## 自检脚本

改完务必跑：

```bash
py tools/daguan_cards.py "<某个分块.pdf>" --out 预览目录   # 切卡可视化：seg_boxes.png / seg_tiles.png
```

新增数学题后**必须**在浏览器里用 `katex.renderToString` 批量校验每个公式片段，
并检查 `expl`/`ansText` 里有没有混进"验算 agent 的审校笔记"（"原解答…已改为…"这类元评论对考生无用）。
