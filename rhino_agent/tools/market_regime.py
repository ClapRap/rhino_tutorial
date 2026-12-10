"""大盘环境快照：VIX 期限结构、MOVE、利率曲线、失业率、QQQ/SPY 三个量化策略的当前信号。

用法：
  python3 tools/market_regime.py           # 完整报告
  python3 tools/market_regime.py --brief   # 简要版（个股分析前先看大盘用）

规则出处：第303期（VIX 期限结构五种情形）、第90期（VIX 推算波动范围）、第250期（MOVE）、
第48/86期（收益率曲线、衰退）、第174/175/176/219/220期（三个量化策略）、第210期（季节性）。
脚本只算数并按笔记规则标出情形；策略信号是脚本对规则的复现，以笔记原文为准。
数据来源：Yahoo Finance（yfinance）、FRED（公开 CSV，无需 key）。
"""
import argparse
import io
import math
import sys
import urllib.request
import warnings
from datetime import date

warnings.filterwarnings("ignore")
import logging
logging.getLogger("yfinance").setLevel(logging.CRITICAL)

try:
    import numpy as np
    import pandas as pd
    import yfinance as yf
except ImportError:
    sys.exit("缺少依赖，请先运行：pip3 install -r tools/requirements.txt")

START = "2005-01-01"


def dl(tickers, start=START, interval="1d"):
    d = yf.download(tickers, start=start, interval=interval, progress=False, auto_adjust=False)
    c = d["Close"]
    if isinstance(c, pd.Series):
        c = c.to_frame(tickers if isinstance(tickers, str) else tickers[0])
    c.index = pd.to_datetime(c.index).tz_localize(None)
    return c


def fred(series):
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            df = pd.read_csv(io.StringIO(r.read().decode()))
        df.columns = ["date", "v"]
        df["date"] = pd.to_datetime(df["date"])
        df["v"] = pd.to_numeric(df["v"], errors="coerce")
        return df.dropna().set_index("date")["v"]
    except Exception:
        return None


def f(x, nd=2):
    return "-" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:,.{nd}f}"


# ---------------------------------------------------------------- 波动率
def vix_section(L, brief):
    w = L.append
    v = dl(["^VIX9D", "^VIX", "^VIX3M", "^VIX6M", "^GSPC", "^MOVE"], start="2024-01-01").ffill()
    last = v.dropna(subset=["^VIX", "^VIX3M"]).iloc[-1]
    d = v.dropna(subset=["^VIX", "^VIX3M"]).index[-1].date()
    ratio = v["^VIX"] / v["^VIX3M"]
    r = ratio.dropna()
    rt, vix, spx = r.iloc[-1], last["^VIX"], last["^GSPC"]

    # 比率连续 > 1 的天数；近 60 天最高比率
    above = 0
    for x in reversed(r.values):
        if x <= 1:
            break
        above += 1
    max60 = r.tail(60).max()
    crossed_up_recent = (r.tail(10) > 1).any() and (r.iloc[-11:-1] <= 1).any() and rt > 1

    if vix < 16 and rt < 0.90:
        case = "情形 1：VIX < 16 且比率 < 0.90 → 维持正常仓位；保护便宜，可买远期价外 Put 或换入高质量大盘股"
    elif rt > 1.0 and above >= 15:
        case = f"情形 4：比率 > 1.0 已持续 {above} 个交易日（≥ 3 周）→ 按标普至少回调 5–10% 的预期管理仓位，抄底慎重"
    elif rt > 1.0 and vix > 25:
        case = "情形 3：比率刚过 1.0 且 VIX 冲破 25 → 降低高 Beta、垃圾债、小盘股持仓"
    elif rt < 1.0 and max60 > 1.1:
        case = f"情形 5：比率从 > 1.1（近 60 日最高 {max60:.2f}）回到 < 1.0 → 恐慌消退，可分批加仓（需价格止跌配合）"
    elif 16 <= vix <= 22 and 0.90 <= rt <= 1.0:
        case = "情形 2：VIX 16–22 且比率 0.90–1.00 → 仓位可以不动，少做重仓/满仓/杠杆追高"
    else:
        case = "不完全落在五种情形内（介于情形之间），请对照第303期原文按最接近的情形判断"

    w(f"## 1. VIX 期限结构（第303期；数据截至 {d}）\n")
    w(f"VIX9D {f(last['^VIX9D'])} | VIX {f(vix)} | VIX3M {f(last['^VIX3M'])} | VIX6M {f(last['^VIX6M'])}")
    w(f"**VIX/VIX3M = {rt:.3f}**（< 1 正常 contango，> 1 倒挂 backwardation）；"
      f"比率连续 > 1：{above} 个交易日；近 60 日最高比率 {max60:.2f}" + ("；近 10 日刚由 < 1 翻到 > 1" if crossed_up_recent else ""))
    w(f"近 5 日比率：" + "，".join(f"{i.date()} {x:.3f}" for i, x in r.tail(5).items()))
    w(f"\n**脚本判定 → {case}**")
    w("（第303期：期限结构只用来定调风险和仓位，不能作为唯一的买卖触发条件。）")

    # VIX 推算波动范围（第90期）
    w(f"\n**VIX 推算标普 1σ（约 68%）波动范围（第90期：月 ÷√12，周 ÷√50，日 ÷√252）**，标普收盘 {f(spx, 0)}：")
    for lbl, k in (("日", math.sqrt(252)), ("周", math.sqrt(50)), ("月", math.sqrt(12))):
        p = vix / k / 100
        w(f"- {lbl}：±{p * 100:.2f}%（±{spx * p:,.0f} 点）→ {spx * (1 - p):,.0f} – {spx * (1 + p):,.0f}")

    # MOVE（第250期）
    m = v["^MOVE"].dropna()
    if len(m) > 25:
        mv, chg = m.iloc[-1], m.pct_change().iloc[-1] * 100
        zone = "> 150 高波动" if mv > 150 else "< 50 低波动" if mv < 50 else "80–120 正常区间" if 80 <= mv <= 120 else "介于正常与极端之间"
        big = (m.pct_change().tail(5).abs() > 0.05).sum()
        spx_s = v["^GSPC"].dropna()
        same_dir = np.sign(m.iloc[-1] - m.iloc[-21]) == np.sign(spx_s.iloc[-1] - spx_s.iloc[-21])
        w(f"\n## 2. MOVE 债券波动率（第250期）\n")
        w(f"MOVE {f(mv)}（{zone}），日变化 {chg:+.1f}%；近 5 日单日变动 > 5% 的天数：{big}")
        w(f"近 20 日 MOVE {'上升' if m.iloc[-1] > m.iloc[-21] else '下降'}（{f(m.iloc[-21])} → {f(mv)}），"
          f"标普 {'上升' if spx_s.iloc[-1] > spx_s.iloc[-21] else '下降'} → "
          + ("同涨同跌（第250期：有风险）" if same_dir else "一涨一跌（第250期：正常）"))
        w("（第250期：只在极端位置、缓慢筑顶/筑底或与标普同向时参考；日涨 > 5% 的飙升往往已滞后。）")
    return {"vix": vix, "ratio": rt, "case": case.split("：")[0]}


# ---------------------------------------------------------------- 利率与经济
def macro_section(L):
    w = L.append
    w("\n## 3. 利率曲线与经济（第48、86、87期）\n")
    rows = []
    for sid, name in (("DGS10", "10 年期国债收益率"), ("DGS2", "2 年期国债收益率"), ("DGS3MO", "3 个月国债收益率"),
                      ("T10Y2Y", "10Y − 2Y 利差"), ("T10Y3M", "10Y − 3M 利差"), ("DFF", "联邦基金有效利率")):
        s = fred(sid)
        if s is not None and len(s):
            prev = s[s.index <= s.index[-1] - pd.Timedelta(days=30)]
            p = prev.iloc[-1] if len(prev) else float("nan")
            rows.append(f"| {name} | {s.iloc[-1]:.2f}% | {s.index[-1].date()} | {s.iloc[-1] - p:+.2f} |")
    if rows:
        w("| 指标 | 最新 | 日期 | 较 30 天前 |\n|---|---|---|---|")
        L.extend(rows)
    else:
        w("FRED 数据获取失败。")
    u = fred("UNRATE")
    if u is not None and len(u) >= 12:
        avg12 = u.tail(12).mean()
        w(f"\n失业率 {u.iloc[-1]:.1f}%（{u.index[-1].strftime('%Y-%m')}），近 12 个月均值 {avg12:.3f}% → "
          f"{'≤ 均值' if u.iloc[-1] <= avg12 else '> 均值'}（策略二条件，第175期）")
    return u


# ---------------------------------------------------------------- 量化策略
def crossed_up(a, b):
    """a 在本根刚上穿 b（前一根 a ≤ b，本根 a > b）。"""
    return (a > b) & (a.shift() <= b.shift())


def run_state(dates, buy_q, buy_s, hold_q, hold_s):
    """状态机：0=空仓（七选一），1=QQQ，2=SPY。只能 1→0、2→0，不能 1↔2；卖出当天不再买入（第175、176期）。"""
    st, hist, trans = 0, [], []
    for i, d in enumerate(dates):
        new = st
        if st == 1 and not hold_q[i]:
            new = 0
        elif st == 2 and not hold_s[i]:
            new = 0
        elif st == 0:
            if buy_q[i]:
                new = 1
            elif buy_s[i]:
                new = 2
        if new != st:
            trans.append((d.date(), st, new))
        st = new
        hist.append(st)
    return hist, trans


NAMES = {0: "空仓（卖出后七选一：现金/SH/PSQ/AGG/LQD/TLT/GLD）", 1: "持有 QQQ", 2: "持有 SPY"}
SHORT = {0: "空仓", 1: "QQQ", 2: "SPY"}


def strategy_section(L, unrate):
    w = L.append
    w("\n## 4. QQQ / SPY 三个量化策略的当前信号（第174、175、176、219、220期）\n")
    w("规则要点：买入是**事件**（刚刚上穿那一刻），已在线上方不追买；持仓只能 QQQ→空仓、SPY→空仓，不能 QQQ↔SPY 直接切换；"
      "信号用收盘价；基准 SPY；卖出后七选一（只选一种，不用杠杆）。下面是脚本按规则从 2006-07 起逐日复现的状态。\n")

    px = dl(["^NDX", "^GSPC", "QQQ", "SPY"]).dropna()
    ndx, spx = px["^NDX"], px["^GSPC"]
    ma30 = ndx.rolling(30).mean()
    ma50, ma200 = spx.rolling(50).mean(), spx.rolling(200).mean()
    px = px[px.index >= "2006-07-01"]
    idx = px.index
    ma30, ma50, ma200, ndx_, spx_ = ma30[idx], ma50[idx], ma200[idx], ndx[idx], spx[idx]

    above30 = (ndx_ > ma30).values
    q_evt = crossed_up(ndx_, ma30).values
    gx = (ma50 > ma200)
    gx_evt = crossed_up(ma50, ma200).values

    # 策略一
    h1, t1 = run_state(idx, q_evt, (~above30) & gx_evt, above30, (~above30) & gx.values)

    # 策略二：SPY 条件 = NDX ≤ MA30 且（SPX ≥ 月线 MA12 或 失业率 ≤ 12 个月均值），在条件刚满足时买
    mclose = spx.resample("ME").last()
    mma12 = mclose.rolling(12).mean().shift(1)  # 用已完成月份的 12 个月均线
    mma12_d = mma12.reindex(idx, method="ffill")
    if unrate is not None:
        uavg = unrate.rolling(12).mean()
        # 失业率在次月初公布，向后平移一个月避免用到未来数据
        u_ok = (unrate <= uavg)
        u_ok.index = u_ok.index + pd.offsets.MonthBegin(1)
        u_ok_d = u_ok.reindex(idx, method="ffill").fillna(False).astype(bool)
    else:
        u_ok_d = pd.Series(False, index=idx)
    cond2 = ((spx_ >= mma12_d) | u_ok_d)
    s2_cond = (~above30) & cond2.values
    s2_evt = s2_cond & ~np.roll(s2_cond, 1)
    h2, t2 = run_state(idx, q_evt, s2_evt, above30, s2_cond)

    # 策略三（周线）：V = 最近 10 根完整周线 QQQ/SPY 均值；N = 当前 QQQ/SPY；SPY 周线 MA40
    wk = dl(["QQQ", "SPY"], interval="1wk").dropna()
    # 本周还没结束时去掉最后一根未完成周线（第176期：周中计算 V 截止到上周五）
    # 周线标签统一换成该周的周五（收盘日）
    wk.index = wk.index + pd.to_timedelta((4 - wk.index.weekday) % 7, unit="D")
    if len(wk) and wk.index[-1].date() >= date.today():
        wk = wk.iloc[:-1]
    rel = wk["QQQ"] / wk["SPY"]
    V = rel.rolling(10).mean().shift(1)  # 截止上一根完整周线
    spy_ma40 = wk["SPY"].rolling(40).mean()
    wk = wk[wk.index >= "2006-07-01"]
    widx = wk.index
    n_above = (rel[widx] > V[widx]).values
    n_evt = crossed_up(rel[widx], V[widx]).values
    spy_above = (wk["SPY"] > spy_ma40[widx]).values
    spy_evt = crossed_up(wk["SPY"], spy_ma40[widx]).values
    h3, t3 = run_state(widx, n_evt, (~n_above) & spy_evt, n_above, (~n_above) & spy_above)

    lt = idx[-1]
    w(f"**数据截至 {lt.date()}**：纳指 100 {f(ndx_.iloc[-1], 0)}，MA30 {f(ma30.iloc[-1], 0)}（{'上方' if above30[-1] else '下方'}）；"
      f"标普 MA50 {f(ma50.iloc[-1], 0)} {'>' if gx.iloc[-1] else '<'} MA200 {f(ma200.iloc[-1], 0)}；"
      f"标普 {f(spx_.iloc[-1], 0)} vs 月线 MA12 {f(mma12_d.iloc[-1], 0)}")
    q_now = (rel.iloc[-1] if len(rel) else float('nan'))
    live = px[["QQQ", "SPY"]].iloc[-1]
    w(f"策略三：最新 N = QQQ/SPY = {live['QQQ'] / live['SPY']:.4f}，V（近 10 根完整周线均值）= {V.iloc[-1]:.4f}；"
      f"SPY {f(live['SPY'])} vs 40 周 MA {f(spy_ma40.iloc[-1])}\n")
    w("| 策略 | 当前状态 | 最近三次切换 |\n|---|---|---|")
    for name, h, t in (("策略一 双轨趋势（第174期）", h1, t1), ("策略二 双轨+失业率（第175期）", h2, t2),
                       ("策略三 相对强弱（第176期，周线）", h3, t3)):
        recent = "；".join(f"{d} {SHORT[a]}→{SHORT[b]}" for d, a, b in t[-3:])
        w(f"| {name} | **{NAMES[h[-1]]}** | {recent} |")
    w("\n⚠️ 脚本复现的口径假设：用指数（^NDX、^GSPC）而不是 ETF 价格算均线；均线用简单平均；"
      "策略二的月线 MA12 用已完成月份；失业率按公布月滞后一个月；策略三按周线收盘判断，未使用第176期的 2% 偏差。"
      "笔记里没说清的口径以笔记原文和评论区为准。"
      "\n按此口径回测 2006-07 至 2024-10（卖出后持有 GLD）：策略一年化约 13.5%（第219期公布 14.60%）、"
      "策略二约 14.7%（第220期 15.30%）、策略三约 12.1%（第220期 17.15%，差距较大，策略三的复现口径可能与博主不同，"
      "其信号仅供参考）。只有出现**刚刚满足**的买入事件时才是买点，持有状态不是追买理由。")


def seasonality(L):
    m = date.today().month
    note = {9: "9 月历史上偏弱，第210期提醒进入 9 月（及选举年 9、10 月）注意保护利润",
            10: "选举年 9、10 月偏弱（第210期）"}.get(m, "季节性只当参考日历（第210期）")
    L.append(f"\n## 5. 季节性\n\n当前 {m} 月：{note}。")


def main():
    ap = argparse.ArgumentParser(description="大盘环境快照")
    ap.add_argument("--brief", action="store_true")
    a = ap.parse_args()
    L = [f"# 大盘环境快照（生成于 {date.today()}）\n"]
    vix_section(L, a.brief)
    if not a.brief:
        u = macro_section(L)
        strategy_section(L, u)
        seasonality(L)
    else:
        u = fred("UNRATE")
        strategy_section(L, u)
    L.append("\n> 数据来源 Yahoo Finance、FRED，可能有延迟；情形和信号为脚本按笔记规则的复现，结论须对照笔记原文判断。")
    print("\n".join(L))


if __name__ == "__main__":
    main()
