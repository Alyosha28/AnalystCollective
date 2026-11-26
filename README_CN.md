[English](./README.md) | **简体中文**

<p align="center">
  <h1 align="center">AnalystCollective (v2)</h1>
  <p align="center"><em>叙事 → 数字 → 价值 &nbsp;·&nbsp; 基于 Damodaran 方法论的可复现基本面估值引擎</em></p>
</p>

---

**AnalystCollective** 是一套**透明、可复现的权益研究承销系统**。
v2 架构将**零 LLM 的确定性执行层**（`ac` CLI + `src/analyst_collective/`）与 **6 个认知 Skill**（`skills/`）彻底分离，强制执行字段级数据溯源、7 道自动化 Type-A 机械关卡以及 2 道独立跨模型 Type-B 质量关卡（`assumptions` 假设冻结与 `final` 报告/PDF 审计）。

---

## v2 核心升级

- **统一 `ac` 命令行工具（`src/analyst_collective/`）：** 将历史分散脚本重构为标准可安装 Python 包（`pip install -e .`），提供 11 个子命令：
  `ac init`、`ac fetch`、`ac sync-package`、`ac review-pack`、`ac verdict record`、`ac run`、`ac charts`、`ac render`、`ac release`、`ac status`、`ac refresh`。
- **6 个认知 Skill（由原 17 个合并精简）：**
  `underwrite-research`、`build-assumptions`、`write-report`、`type-b-review`、`critique-report`、`refresh-valuation`。
- **美股 / 港股 / A 股 + Damodaran 数据接入（`analyst_collective.data`）：**
  美股自动路由 SEC EDGAR + `yfinance`，港股与 A 股（`.HK` / `.SS` / `.SZ` / `.BJ`）自动路由 AKShare + `yfinance`，并拉取实时 Damodaran ERP、CRP、WACC 与无风险利率快照（`data/damodaran.json`）。
- **两道独立跨模型 Type-B 关卡（`analyst_collective.contracts`）：**
  `READY` 发布裁决要求在 `assumptions` 和 `final` 两道关卡均获得异构模型家族的独立裁决（`reviewer_family != author_family`）。同族模型自我豁免将被 CLI 硬性拒绝；离线/未独立审查草稿只能显式传入 `--unverified`，且释放状态上限锁定为 `INTERNAL_UNVERIFIED`。
- **独立工作区与版本归档（`coverage/<TICKER>/`）：**
  `ac refresh` 自动将历史 `model/`、`report/`、`review/` 归档至 `history/<YYYY-MM-DD>/`，并生成结构化 `data/refresh_delta.json`。

---

## 架构：6 个认知 Skill + 零 LLM `ac` CLI

```
1. underwrite-research  → ac init / ac fetch / ac status
2. build-assumptions    → ac sync-package / ac review-pack --gate assumptions
3. type-b-review (G1)   → ac verdict record --gate assumptions
4. write-report         → ac run / ac charts / ac render --verify-visual / ac review-pack --gate final
5. type-b-review (G2)   → ac verdict record --gate final → ac release
```

独立运行模式：
- **模式 B（`critique-report`）：** 审计第三方研报，附原文引证与 `ac run` 复现/逆向反推。
- **模式 C（`refresh-valuation`）：** `ac refresh` 归档 -> 更新信息扫描 -> 驱动因子变动判定 -> 重跑并重新发布。

### 6 个认知 Skill 一览

| Skill | 职责 | 核心 `ac` 命令 |
|---|---|---|
| [`underwrite-research`](skills/underwrite-research/SKILL.md) | 初始化工作区、拉取美/港/A 股与 Damodaran 数据、双维度分类（商业原型+生命周期）、行业/主题/公司/护城河持久性研究 | `ac init`、`ac fetch`、`ac status` |
| [`build-assumptions`](skills/build-assumptions/SKILL.md) | 量化会计调整（研发资本化、租赁、SBC 稀释、周期标准化）、四大驱动因子、`data/assumptions.json`、Gate 1 冻结 | `ac sync-package`、`ac review-pack` |
| [`write-report`](skills/write-report/SKILL.md) | 运行估值引擎套件、七视角交叉验证（禁止简单平均）、渲染图表与 PDF（含页面预览）、撰写投资者报告、Gate 2 打包 | `ac run`、`ac charts`、`ac render`、`ac review-pack` |
| [`type-b-review`](skills/type-b-review/SKILL.md) | 对 `assumptions_bundle.md` 及 `final_bundle.md` + `previews/page_*.png` 进行 8 维独立跨模型审计并记录 JSON 裁决 | `ac verdict record`、`ac release` |
| [`critique-report`](skills/critique-report/SKILL.md) | 模式 B：按严重程度分级审计外部研报，复现原模型并反推市场隐含预期 | `ac init`、`ac run`、`ac render` |
| [`refresh-valuation`](skills/refresh-valuation/SKILL.md) | 模式 C：归档至 `history/<date>/`，计算驱动因子 delta（`CONFIRMS`/`STRENGTHENS`/`WEAKENS`/`BREAKS`），重跑并重新发布 | `ac refresh`、`ac fetch`、`ac run`、`ac release` |

---

## 快速开始

```bash
# 安装可编辑包及可选依赖（data / charts / pdf / dev）
python -m venv .venv
source .venv/bin/activate
pip install -e ".[all]"

# 初始化个股工作区
ac init NVDA --company "NVIDIA Corporation (NVDA)" --author-family anthropic \
  --underwriting-status target_ready

# 拉取财务与 Damodaran 数据
ac fetch NVDA
# ac fetch 601899.SS            # A 股（AKShare + yfinance）
# ac fetch 0700.HK              # 港股（AKShare + yfinance）

# 同步溯源账本并导出 Type-B Gate 1（假设冻结）审查包
ac sync-package NVDA
ac review-pack NVDA --gate assumptions
ac verdict record NVDA --gate assumptions --in /path/to/cross_model_verdict.json
# 若无独立跨模型审查员，仅可显式记录为内部未验证草稿：
# ac verdict record NVDA --gate assumptions --unverified

# 运行估值套件、生成图表、严格质检并渲染 PDF（含视觉预览 PNG）
ac run NVDA --price 409 --trials 20000
ac charts NVDA --theme default --lang zh-CN
ac render NVDA --lang zh --verify-visual

# 导出 Type-B Gate 2（终稿）审查包、记录裁决并计算发布状态
ac review-pack NVDA --gate final
ac verdict record NVDA --gate final --in /path/to/final_verdict.json
ac release NVDA --json
```

复现 Damodaran NVIDIA（2023 年 6 月，`$409` 市价）基准测试（`templates/assumptions.example.json`）：
- 内在 DCF 价值：**`$235.73/股`**
- 市价在蒙特卡洛分布中的分位：**~94 分位**（`P(低估) ≈ 5%`）
- 逆向 DCF：`$409` 隐含第 10 年营收约 `$489B`（比基准高约 83%）

---

## 包结构（`src/analyst_collective/`）

| 子包 | 职责 |
|---|---|
| `engine/` | 纯标准库核心数学引擎：`inputs`、`dcf`、`monte_carlo`、`breakeven`、`reverse_dcf`、`comps`、`sotp`、`financials`、`cyclical`、`stress`、`strategic`、`credibility`、`industry_memory`、`runner` |
| `data/` | 数据源路由（`edgar`、`yfinance_adapter`、`cn_hk` AKShare）+ `damodaran` ERP/CRP/无风险利率抓取 |
| `charts/` | 引擎输出自动发现、图表覆盖率校验、12 种金融图表渲染器（SVG + PNG）、CJK 字体检测与主题（`default`、`goldman`） |
| `publishing/` | 严格报告 Linter（`lint.py`）+ 多引擎 PDF 渲染器（`pdf.py`：WeasyPrint / Playwright / Chrome / Pandoc，支持 Base64 内嵌、Logo 页边距保护与 PNG 页面预览） |
| `contracts/` | `research_package`、`review_bundle`、`verdict`（动态 `author_family != reviewer_family` 校验）、`audit_state`（7 道 Type-A + 2 道 Type-B + SHA-256 哈希）、`release`（`READY` / `INTERNAL_UNVERIFIED` / `DRAFT_ONLY` / `BLOCKED`） |
| `cli.py` & `workspace.py` | 统一 `ac` 入口及 `coverage/<TICKER>/`、`history/<date>/` 生命周期管理 |

---

## 公司原型与七视角交叉验证

`ac run --archetype <name>` 按公司商业原型自动调度引擎（`default`、`growth`、`mature`、`young`、`cyclical`、`financials`、`holding`/`sotp`）：

| 原型 | 调度引擎 | 核心纪律 |
|---|---|---|
| **默认 / 成长型** | `engine.dcf` + MC + 盈亏平衡 + 逆向 DCF | 研发调整利润率、分业务 TAM × 份额、`terminal_growth <= risk_free_rate` |
| **金融股**（银行、保险） | `engine.financials`（`RIM ≡ DDM`）+ `engine.stress` | 超额权益回报 `(ROE - Ke) × BV` + 5 种宏观一致性压力情景 |
| **周期 / 大宗商品** | `engine.cyclical` / 标准化 `engine.dcf` | 跨周期利润率与价格中枢、成本曲线定位、隐含周期点逆向 DCF |
| **亏损 / 初创型** | `engine.dcf` + 失败分支 | 负利润率向目标利润率收敛路径、`failure_probability`、分布而非点估计 |
| **成熟 / 衰退型** | `engine.dcf`（低/负增长） | 营运资金释放、分红回购现金流覆盖检验、近期现金流主导 |
| **控股 / 多业务分部** | `engine.sotp` + 核心 `engine.dcf` | 核心业务独立 DCF + 投资组合折价重估 + 净现金（隐含核心倍数交叉验证） |

所有报告均通过 **7 个独立视角**（内在 DCF、蒙特卡洛、盈亏平衡、逆向 DCF、可比公司、分部估值、熊市/怀疑检查清单）并列对照、**禁止简单平均**，锁定**分歧焦点**并给出可证伪的**差异化认知**与**安全边际买入区间**。

---

## 仓库目录

```
AnalystCollective/
├── SKILL.md                  # 主编排器与模式路由
├── pyproject.toml            # 包配置（`ac` 命令入口与可选依赖）
├── skills/                   # 6 个认知 Skill
│   ├── underwrite-research/SKILL.md
│   ├── build-assumptions/SKILL.md
│   ├── write-report/SKILL.md
│   ├── type-b-review/SKILL.md
│   ├── critique-report/SKILL.md
│   └── refresh-valuation/SKILL.md
├── src/analyst_collective/   # 零 LLM 引擎、数据、图表、排版、契约与 CLI
├── references/               # Damodaran 方法论、原型手册、发布契约与双关协议
├── templates/                # 基准模板 JSON/MD 与 Schema
├── tests/                    # 自动化测试套件（`pytest`）
├── evals/                    # 评估用例（`evals.json`）
├── agents/                   # Agent 配置元数据（`openai.yaml`）
└── README.md / README_CN.md
```

---

## 纪律红线

- **仅供研究分析，不构成个人投资建议。** 必须明示 `underwriting_status`、`disclosure_mode` 与数据日期。
- **未核验严禁对外发布：** 对外传播要求 `READY`（7 道 Type-A 全通过 + 两道跨模型 Type-B 全通过 + `disclosure_verified_by_user == true`）。
- **禁止同族模型自我豁免：** Type-B 裁决必须满足 `reviewer_family != author_family`，否则只能显式标记为 `--unverified`（`INTERNAL_UNVERIFIED`）。
- **数字台账与严格 Lint：** 每个关键数字必须绑定 `SRC-...` 来源 ID、T0-T4 置信度层级、单位与截至日期。

## License

MIT —— 详见 [LICENSE](LICENSE)。
