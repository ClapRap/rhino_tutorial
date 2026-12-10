# Rhino 投资助手（本地 Claude Code agent）

把上一级目录的 142 期学习笔记当作方法论，结合实时行情数据，回答投资问题、给出具体操作计划。
基于 [Claude Code](https://docs.claude.com/en/docs/claude-code)，在终端里一条命令启动。

## 第一次使用

1. 安装 Claude Code 并登录（已经装过可跳过）。
2. 安装行情脚本依赖（Python 3.9+）：
   ```bash
   pip3 install -r tools/requirements.txt
   ```
3. （可选）填写个人资料，agent 会自动读取。`my/` 目录不会上传 GitHub：
   ```bash
   mkdir -p my && cp my_template/*.md my/
   ```
   然后编辑 `my/profile.md`（投资定位、周期、风险承受力）和 `my/portfolio.md`（持仓）。

## 启动

```bash
cd rhino_agent
claude
```

第一次在这个文件夹启动时，Claude Code 会询问是否信任该目录，选「信任」。
信任之后 agent 才能读取上一级目录的笔记（`.claude/settings.json` 里授权了 `..`）。

## 怎么问

直接用中文提问即可，agent 会自动选择合适的技能；也可以用斜杠命令指定：

| 命令 | 用途 | 例子 |
|---|---|---|
| `/analyze-stock` | 个股能不能买、买点、止损止盈、仓位 | `/analyze-stock NVDA 波段` |
| `/market-regime` | 大盘环境、VIX 期限结构、建议整体仓位、QQQ/SPY 量化策略信号 | `/market-regime` |
| `/review-portfolio` | 按风控规则体检持仓，逐只给出动作 | `/review-portfolio` |
| `/options-plan` | Sell Put / Covered Call / 买保护 方案 | `/options-plan AAPL sell put` |
| `/ask-kb` | 查博主对某个问题的观点，带出处 | `/ask-kb 移动止盈怎么设` |

其他例子：「我 180 买的 AAPL 现在该怎么办」「现在适合开始定投 QQQ 吗」「TSLA 和 RIVN 选哪个」。

## 文件结构

```
rhino_agent/
├── CLAUDE.md                 # agent 的角色、知识库地图、工作流程、回答格式、忠实性规则
├── .claude/
│   ├── settings.json         # 授权读取上级笔记、允许运行行情脚本和联网搜索；禁止修改笔记
│   └── skills/               # 5 个技能（每个一个 SKILL.md）
├── tools/
│   ├── stock_snapshot.py     # 个股：行情、指标（按笔记参数）、K 线形态、支撑压力、估值、期权
│   ├── market_regime.py      # 大盘：VIX 期限结构、MOVE、利率曲线、失业率、三个量化策略信号
│   └── requirements.txt
├── my_template/              # 个人资料模板
└── my/                       # 你自己的资料（.gitignore 排除，不上传）
```

行情脚本也可以单独运行：

```bash
python3 tools/stock_snapshot.py AAPL            # 日线完整报告
python3 tools/stock_snapshot.py AAPL --weekly   # 周线
python3 tools/stock_snapshot.py AAPL MSFT --brief
python3 tools/stock_snapshot.py AAPL --options  # 附期权报价和价外期权链
python3 tools/market_regime.py
```

## 说明与局限

- 指标参数按笔记设置：均线 5/10/20/30/60/120/200（第 22 期）、RSI 6/12/24（第 30 期）、MACD 12/26/9（第 31 期）、
  KDJ 9/3/3（第 32 期）、BOLL 20/2（第 52 期）、BIAS 6/12/24 与 ±6/8/11% 阈值（第 34 期）、BBI 3/6/12/24（第 67 期）、
  KC = EMA20 ± 2×ATR14（第 71 期）。SAR 笔记没给参数，用券商默认 0.02/0.2。
- K 线形态、背离、支撑压力是程序自动识别的**候选**，位置、趋势和有效性要由 agent 按笔记规则判断，最好自己看图确认。
- 三个量化策略是脚本按笔记规则复现的。回测 2006-07 至 2024-10（卖出后持有 GLD）：
  策略一年化约 13.5%（笔记 14.60%）、策略二约 14.7%（笔记 15.30%）、策略三约 12.1%（笔记 17.15%，差距较大，策略三信号仅供参考）。
- 数据来自 Yahoo Finance 和 FRED，可能延迟或缺失。
- 每次启动 agent 都会消耗 Claude 用量；完整的个股分析会读多份笔记，用量比普通对话大。

## 声明

仅供个人学习交流，**不构成任何投资建议**。agent 的分析基于学习笔记中的方法和公开数据，可能出错；
决策和风险由使用者自己承担。内容版权归原作者「视野环球财经」所有。
