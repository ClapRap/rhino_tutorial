---
name: options-plan
description: 按博主的期权用法设计 Sell Put 建仓、Covered Call 增收、Buy Put 保护、LEAPS 等方案，并检查是否适合用户。用户问期权、想用期权建仓或保护持仓时使用。
argument-hint: TICKER [策略，例如 sell put / covered call / 保护]
---

# 期权方案

参数：$ARGUMENTS

## 步骤

1. 先确认用户懂期权且账户有权限；博主强调「期权不是正股，不懂别做」，
   新手别碰流动性差的产品（`../主题_05_期权ETF_基本面估值.md` 跨期原则）。
2. 读规则原文：
   - Covered Call：[第5期](../notes/第005期_备兑开仓卖出看涨期权.md)、[第96期](../notes/第096期_CoveredCall使用经验.md)
   - Sell Put 建仓：[第7期](../notes/第007期_裸卖看跌期权建仓策略.md)、[第98期](../notes/第098期_SellPut使用经验与Bull%20Put价差.md)
   - Buy Put 保护：[第6期](../notes/第006期_买入看跌期权保险策略与CLL组合.md)、[第51期](../notes/第051期_期权Put保护正股.md)
   - LEAPS：[第99期](../notes/第099期_LEAPS长期期权投资.md)；合成头寸：[第260期](../notes/第260期_期权合成头寸入门.md)
   - ATM 报价推算 68% 波动范围：[第189期](../notes/第189期_用期权ATM报价推算股价68%波动范围.md)
3. 运行 `python3 tools/stock_snapshot.py TICKER --options`，拿到现价、支撑压力、
   最近几个到期日的 ATM 报价、隐含波动率和 68% 区间。
4. 按博主的条件选行权价和到期日（例如 Sell Put 选在愿意接货的支撑位附近），
   算出权利金年化收益、接货成本、最坏情况，并给出到期前的处理规则（展期、平仓、接货）。
5. 用 CLAUDE.md 的回答格式，执行计划里写清：合约（到期日、行权价、方向、张数）、
   需要的保证金或现金、最大风险、什么情况下调整。
