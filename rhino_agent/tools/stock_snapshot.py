"""个股快照：行情、技术指标、K 线形态、支撑压力、估值，输出 Markdown 给 agent 读。

用法：
  python3 tools/stock_snapshot.py AAPL                # 日线完整报告
  python3 tools/stock_snapshot.py AAPL --weekly       # 周线（长线用）
  python3 tools/stock_snapshot.py AAPL MSFT --brief   # 多只简要（持仓体检用）
  python3 tools/stock_snapshot.py AAPL --options      # 附带期权 ATM 报价与 68% 区间

指标参数尽量按笔记里博主的设置（见 PARAMS 注释里的期数）；
脚本只算数，不下结论，判断交给 agent 按笔记规则做。
数据来源：Yahoo Finance（yfinance），可能有延迟或缺失。
"""
import argparse
import math
import sys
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

# 指标参数（括号里是出处期数）
PARAMS = {
    "ma": [5, 10, 20, 30, 60, 120, 200],  # 均线（第22期：最常用 5/10/20/30/60/200，120 半年线）
    "rsi": [6, 12, 24],               # RSI（第30期，日线 6/12/24，主要看 RSI6）
    "macd": (12, 26, 9),              # MACD（第31期）
    "kdj": (9, 3, 3),                 # KDJ（第32期）
    "boll": (20, 2),                  # 布林线（第52期）
    "bias": [6, 12, 24],              # 乖离率（第34期）
    "bias_th": {6: 6, 12: 8, 24: 11},  # 美股阈值 ±6% / ±8% / ±11%（第34期）
    "sar": (0.02, 0.2),               # SAR（第64期没给参数，用券商常见默认值）
    "atr": 14,                        # ATR（第71期）
    "kc": (20, 2),                    # 肯特纳通道：EMA20 ± 2×ATR（第71期）
    "bbi": [3, 6, 12, 24],            # BBI 多空指标（第67期）
}


# ---------------------------------------------------------------- 指标
def sma(s, n):
    return s.rolling(n).mean()


def ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def rsi(close, n):
    # 用 Wilder/SMA 平滑（与多数行情软件一致）
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def macd(close, fast, slow, sig):
    dif = ema(close, fast) - ema(close, slow)
    dea = ema(dif, sig)
    return dif, dea, 2 * (dif - dea)  # 柱子按国内软件口径 ×2


def kdj(df, n, m1, m2):
    low_n = df["Low"].rolling(n).min()
    high_n = df["High"].rolling(n).max()
    rsv = (df["Close"] - low_n) / (high_n - low_n) * 100
    k = rsv.ewm(alpha=1 / m1, adjust=False).mean()
    d = k.ewm(alpha=1 / m2, adjust=False).mean()
    return k, d, 3 * k - 2 * d


def atr(df, n):
    pc = df["Close"].shift()
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def sar(df, step, mx):
    """抛物线 SAR（标准 Wilder 算法）。"""
    h, l = df["High"].values, df["Low"].values
    n = len(df)
    out = np.full(n, np.nan)
    up, af, ep, ps = True, step, h[0], l[0]
    for i in range(1, n):
        ps = ps + af * (ep - ps)
        if up:
            ps = min(ps, l[i - 1], l[i - 2] if i > 1 else l[i - 1])
            if l[i] < ps:
                up, ps, ep, af = False, ep, l[i], step
            elif h[i] > ep:
                ep, af = h[i], min(af + step, mx)
        else:
            ps = max(ps, h[i - 1], h[i - 2] if i > 1 else h[i - 1])
            if h[i] > ps:
                up, ps, ep, af = True, ep, h[i], step
            elif l[i] < ep:
                ep, af = l[i], min(af + step, mx)
        out[i] = ps
    return pd.Series(out, index=df.index)


def obv(df):
    sign = np.sign(df["Close"].diff()).fillna(0)
    return (sign * df["Volume"]).cumsum()


def td_count(close):
    """九转序列：连续 N 根收盘价高于（低于）4 根前收盘价的计数（第127期）。正数=上涨计数，负数=下跌计数。"""
    cnt, out = 0, []
    c = close.values
    for i in range(len(c)):
        if i < 4:
            out.append(0)
            continue
        if c[i] > c[i - 4]:
            cnt = cnt + 1 if cnt > 0 else 1
        elif c[i] < c[i - 4]:
            cnt = cnt - 1 if cnt < 0 else -1
        else:
            cnt = 0
        out.append(cnt)
    return pd.Series(out, index=close.index)


# ---------------------------------------------------------------- K 线形态
def candle_patterns(df, lookback=5):
    """识别最近几根 K 线的经典形态（第16-29、49期）。只做形状识别，位置和趋势由 agent 判断。"""
    found = []
    o, h, l, c = df["Open"], df["High"], df["Low"], df["Close"]
    body = (c - o).abs()
    rng = (h - l).replace(0, np.nan)
    upper = h - pd.concat([o, c], axis=1).max(axis=1)
    lower = pd.concat([o, c], axis=1).min(axis=1) - l
    trend20 = c / c.rolling(20).mean() - 1  # 粗略位置：在 20 日均线上方还是下方
    n = len(df)
    for i in range(max(2, n - lookback), n):
        d = df.index[i].date()
        pos = "20日线上方" if trend20.iloc[i] > 0 else "20日线下方"
        small = body.iloc[i] <= 0.35 * rng.iloc[i]
        if small and lower.iloc[i] >= 2 * body.iloc[i] and upper.iloc[i] <= 0.3 * rng.iloc[i]:
            found.append((d, "锤子线/上吊线形状（长下影）", pos))
        if small and upper.iloc[i] >= 2 * body.iloc[i] and lower.iloc[i] <= 0.3 * rng.iloc[i]:
            found.append((d, "倒锤子线/流星线形状（长上影）", pos))
        if body.iloc[i] <= 0.1 * rng.iloc[i]:
            found.append((d, "十字星", pos))
        po, pc_ = o.iloc[i - 1], c.iloc[i - 1]
        if c.iloc[i] > o.iloc[i] and pc_ < po and c.iloc[i] >= po and o.iloc[i] <= pc_:
            found.append((d, "看涨抱线（阳包阴）", pos))
        if c.iloc[i] < o.iloc[i] and pc_ > po and c.iloc[i] <= po and o.iloc[i] >= pc_:
            found.append((d, "看跌抱线（阴包阳）", pos))
        if body.iloc[i - 1] > 0 and max(o.iloc[i], c.iloc[i]) < max(po, pc_) and min(o.iloc[i], c.iloc[i]) > min(po, pc_) \
                and body.iloc[i] < 0.5 * body.iloc[i - 1]:
            kind = "看涨孕线" if pc_ < po else "看跌孕线"
            found.append((d, kind, pos))
        # 启明星 / 黄昏之星：大阴(阳) + 小实体 + 大阳(阴) 收复前者一半以上
        a, b = i - 2, i - 1
        if body.iloc[b] <= 0.3 * rng.iloc[b]:
            if c.iloc[a] < o.iloc[a] and c.iloc[i] > o.iloc[i] and c.iloc[i] > (o.iloc[a] + c.iloc[a]) / 2:
                found.append((d, "启明星", pos))
            if c.iloc[a] > o.iloc[a] and c.iloc[i] < o.iloc[i] and c.iloc[i] < (o.iloc[a] + c.iloc[a]) / 2:
                found.append((d, "黄昏之星", pos))
        # 跳空缺口（第15期）
        if l.iloc[i] > h.iloc[i - 1]:
            found.append((d, f"向上跳空缺口 {h.iloc[i-1]:.2f}–{l.iloc[i]:.2f}", pos))
        if h.iloc[i] < l.iloc[i - 1]:
            found.append((d, f"向下跳空缺口 {h.iloc[i]:.2f}–{l.iloc[i-1]:.2f}", pos))
    return found


# ---------------------------------------------------------------- 支撑压力
def swing_points(df, win=5, lookback=250):
    """局部高低点（左右各 win 根），作为有效高低点的候选（第224期）。"""
    d = df.tail(lookback)
    hi, lo = [], []
    for i in range(win, len(d) - win):
        seg = d.iloc[i - win:i + win + 1]
        if d["High"].iloc[i] == seg["High"].max():
            hi.append((d.index[i].date(), d["High"].iloc[i]))
        if d["Low"].iloc[i] == seg["Low"].min():
            lo.append((d.index[i].date(), d["Low"].iloc[i]))
    return hi, lo


def volume_profile(df, lookback=120, bins=24):
    """近 N 根 K 线按收盘价分箱的成交量分布，近似密集交易区 / 筹码峰（第222、11期）。"""
    d = df.tail(lookback)
    edges = np.linspace(d["Low"].min(), d["High"].max(), bins + 1)
    idx = np.clip(np.digitize(d["Close"], edges) - 1, 0, bins - 1)
    vol = pd.Series(d["Volume"].values).groupby(idx).sum()
    top = vol.sort_values(ascending=False).head(3)
    return [((edges[i] + edges[i + 1]) / 2, edges[i], edges[i + 1], v / vol.sum()) for i, v in top.items()]


def fib_levels(df, lookback=120):
    """最近 N 根 K 线最高最低之间的斐波那契回撤位（第12期）。"""
    d = df.tail(lookback)
    hi, lo = d["High"].max(), d["Low"].min()
    hi_d, lo_d = d["High"].idxmax().date(), d["Low"].idxmin().date()
    up = lo_d < hi_d  # 先低后高 = 上涨后的回撤
    lv = {}
    for r in (0.236, 0.382, 0.5, 0.618, 0.786):
        lv[r] = hi - (hi - lo) * r if up else lo + (hi - lo) * r
    return hi, hi_d, lo, lo_d, up, lv


# ---------------------------------------------------------------- 数据
def load(ticker, weekly=False):
    t = yf.Ticker(ticker)
    df = t.history(period="10y" if weekly else "3y", interval="1wk" if weekly else "1d", auto_adjust=False)
    if df.empty:
        return t, None
    df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
    df.index = df.index.tz_localize(None)
    return t, df


def add_indicators(df):
    c = df["Close"]
    for n in PARAMS["ma"]:
        df[f"MA{n}"] = sma(c, n)
    for n in PARAMS["rsi"]:
        df[f"RSI{n}"] = rsi(c, n)
    df["DIF"], df["DEA"], df["MACD柱"] = macd(c, *PARAMS["macd"])
    df["K"], df["D"], df["J"] = kdj(df, *PARAMS["kdj"])
    n, k = PARAMS["boll"]
    mid, sd = sma(c, n), c.rolling(n).std(ddof=0)
    df["BOLL中"], df["BOLL上"], df["BOLL下"] = mid, mid + k * sd, mid - k * sd
    df["BOLL带宽%"] = (df["BOLL上"] - df["BOLL下"]) / mid * 100
    for n in PARAMS["bias"]:
        df[f"BIAS{n}"] = (c / sma(c, n) - 1) * 100
    df["ATR"] = atr(df, PARAMS["atr"])
    n, k = PARAMS["kc"]
    df["KC中"] = ema(c, n)
    df["KC上"], df["KC下"] = df["KC中"] + k * df["ATR"], df["KC中"] - k * df["ATR"]
    df["SAR"] = sar(df, *PARAMS["sar"])
    df["量MA5"] = df["Volume"].rolling(5).mean()
    df["BBI"] = sum(sma(c, n) for n in PARAMS["bbi"]) / len(PARAMS["bbi"])
    df["OBV"] = obv(df)
    df["量比20"] = df["Volume"] / df["Volume"].rolling(20).mean()
    df["九转"] = td_count(c)
    return df


def f(x, nd=2):
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return "-"
    return f"{x:,.{nd}f}"


def pct(a, b):
    return f"{(a / b - 1) * 100:+.1f}%" if a and b else "-"


def cross_events(df, a, b, lookback=10):
    s = np.sign(df[a] - df[b])
    ch = s.diff().fillna(0)
    out = []
    for i in range(len(df) - lookback, len(df)):
        if ch.iloc[i] > 0:
            out.append(f"{df.index[i].date()} {a} 上穿 {b}")
        elif ch.iloc[i] < 0:
            out.append(f"{df.index[i].date()} {a} 下穿 {b}")
    return out


def streak(cond):
    """序列末尾连续为 True 的根数。"""
    n = 0
    for v in reversed(cond.values):
        if not v:
            break
        n += 1
    return n


def weak_line(df, lookback=30):
    """第249期：就近找最近一根独立放量上涨 K 线（量高于前一日且高于 20 日均量），跌破其实体下沿视为短期走弱。"""
    d = df.tail(lookback)
    for i in range(len(d) - 1, 0, -1):
        x, px = d.iloc[i], d.iloc[i - 1]
        if x["Close"] > x["Open"] and x["Close"] > px["Close"] and x["Volume"] > px["Volume"] and x["量比20"] > 1:
            body_lo = min(x["Open"], x["Close"])
            lower_shadow = body_lo - x["Low"]
            line = x["Low"] if lower_shadow > abs(x["Close"] - x["Open"]) else body_lo
            fri = "（周五，期权结算日放量要打折扣）" if d.index[i].weekday() == 4 else ""
            state = "已跌破" if df["Close"].iloc[-1] < line else "未跌破"
            return f"{d.index[i].date()} 放量阳线{fri}，警戒线 {line:.2f}（{'下影线低点' if line == x['Low'] else '实体下沿'}），现价{state}；若该 K 线处在平台内，以平台下沿为准"
    return None


def divergence(df, col, lookback=60):
    """粗略背离检测：近 lookback 根内，价格创新高/新低而指标没有（第30、31期）。"""
    d = df.tail(lookback)
    half = lookback // 2
    a, b = d.iloc[:half], d.iloc[half:]
    msgs = []
    if b["Close"].max() > a["Close"].max() and b[col].max() < a[col].max():
        msgs.append(f"顶背离迹象：近 {half} 根收盘价创新高 {b['Close'].max():.2f}，{col} 高点 {b[col].max():.1f} 低于前段 {a[col].max():.1f}")
    if b["Close"].min() < a["Close"].min() and b[col].min() > a[col].min():
        msgs.append(f"底背离迹象：近 {half} 根收盘价创新低 {b['Close'].min():.2f}，{col} 低点 {b[col].min():.1f} 高于前段 {a[col].min():.1f}")
    return msgs


# ---------------------------------------------------------------- 报告
def fundamentals(t):
    try:
        i = t.info
    except Exception:
        return {}
    keys = {
        "longName": "名称", "sector": "板块", "industry": "行业", "quoteType": "类型", "marketCap": "市值",
        "trailingPE": "PE(TTM)", "forwardPE": "Forward PE", "trailingPegRatio": "PEG", "pegRatio": "PEG(备用)",
        "priceToBook": "PB", "priceToSalesTrailing12Months": "PS", "returnOnEquity": "ROE",
        "trailingEps": "EPS(TTM)", "forwardEps": "Forward EPS", "earningsGrowth": "EPS 增长(季度同比)",
        "revenueGrowth": "营收增长(季度同比)", "profitMargins": "净利率", "debtToEquity": "负债/权益",
        "beta": "Beta", "dividendYield": "股息率", "averageDailyVolume10Day": "10日均量",
        "recommendationKey": "分析师评级", "targetMeanPrice": "分析师目标价均值", "numberOfAnalystOpinions": "分析师数",
        "fiftyTwoWeekHigh": "52周高", "fiftyTwoWeekLow": "52周低", "sharesShort": "做空股数",
        "shortPercentOfFloat": "做空占流通股", "heldPercentInstitutions": "机构持股比例",
    }
    return {v: i.get(k) for k, v in keys.items() if i.get(k) is not None}


def fmt_fund(k, v):
    if k in ("ROE", "EPS 增长(季度同比)", "营收增长(季度同比)", "净利率", "做空占流通股", "机构持股比例"):
        return f"{v * 100:.1f}%"
    if k == "股息率":
        return f"{v:.2f}%" if v > 0.5 else f"{v * 100:.2f}%"
    if k in ("市值", "10日均量", "做空股数"):
        return f"{v / 1e9:.2f}B" if v >= 1e9 else f"{v / 1e6:.1f}M"
    if isinstance(v, float):
        return f"{v:.2f}"
    return str(v)


def next_earnings(t):
    try:
        cal = t.calendar
        d = cal.get("Earnings Date") if isinstance(cal, dict) else None
        if d:
            return ", ".join(str(x) for x in d)
    except Exception:
        pass
    return None


def options_block(t, last):
    out = ["\n## 期权\n", "### ATM 跨式报价与 68% 区间（第189期：X = ATM Call Ask + Put Ask，行权价高于收盘价时 X 减去差价、低于时加上差价；H/L = 收盘价 ± X）\n"]
    try:
        exps = list(t.options)
    except Exception:
        exps = []
    if not exps:
        return out + ["无期权数据。"]
    today = date.today()
    dte = {e: (pd.Timestamp(e).date() - today).days for e in exps}
    picks = []
    for target in (7, 14, 30, 45, 60, 90, 180):
        e = min(exps, key=lambda x: abs(dte[x] - target))
        if e not in picks:
            picks.append(e)
    out.append("| 到期日 | 天数 | ATM 行权价 | Call Ask | Put Ask | X（修正后） | 68% 区间 | ATM IV |")
    out.append("|---|---|---|---|---|---|---|---|")
    chains = {}
    for e in picks:
        try:
            ch = t.option_chain(e)
        except Exception:
            continue
        calls, puts = ch.calls, ch.puts
        if calls.empty or puts.empty:
            continue
        chains[e] = (calls, puts)
        k = calls.iloc[(calls["strike"] - last).abs().argsort()[:1]]["strike"].iloc[0]
        cr, pr = calls[calls.strike == k].iloc[0], puts[puts.strike == k]
        if pr.empty:
            continue
        pr = pr.iloc[0]
        ca, pa = cr["ask"] or cr["lastPrice"], pr["ask"] or pr["lastPrice"]
        x = ca + pa - (k - last)  # k > last 时减去差价，k < last 时加上差价
        iv = (cr["impliedVolatility"] + pr["impliedVolatility"]) / 2 * 100
        out.append(f"| {e} | {dte[e]} | {k:g} | {f(ca)} | {f(pa)} | {f(x)} | {f(last - x)}–{f(last + x)} | {iv:.0f}% |")

    # 30–45 天附近的价外期权链，供 Sell Put / Covered Call 选行权价
    e = min(chains, key=lambda x: abs(dte[x] - 38)) if chains else None
    if e:
        calls, puts = chains[e]
        cols = ["strike", "bid", "ask", "impliedVolatility", "openInterest", "volume"]
        def spread(df, lo, hi, asc):
            d = df[(df.strike >= lo) & (df.strike <= hi)].sort_values("strike", ascending=asc)
            if len(d) > 10:
                d = d.iloc[np.linspace(0, len(d) - 1, 10).round().astype(int)]
            return d[cols]
        p_otm = spread(puts, last * 0.85, last * 0.999, False)   # 现价下方 0 ~ -15%
        c_otm = spread(calls, last * 1.001, last * 1.15, True)   # 现价上方 0 ~ +15%
        for title, tbl, side in (("价外 Put（Sell Put 参考）", p_otm, "P"), ("价外 Call（Covered Call 参考）", c_otm, "C")):
            out.append(f"\n### {e}（{dte[e]} 天）{title}\n")
            out.append("| 行权价 | 距现价 | Bid | Ask | IV | 未平仓 | 成交量 | 权利金年化（按 Bid / 行权价） |")
            out.append("|---|---|---|---|---|---|---|---|")
            for _, r in tbl.iterrows():
                ann = r["bid"] / r["strike"] * 365 / max(dte[e], 1) * 100 if r["bid"] else float("nan")
                out.append(f"| {r['strike']:g} | {(r['strike'] / last - 1) * 100:+.1f}% | {f(r['bid'])} | {f(r['ask'])} "
                           f"| {r['impliedVolatility'] * 100:.0f}% | {int(r['openInterest'] or 0)} | {int(r['volume'] or 0) if r['volume'] == r['volume'] else 0} | {f(ann, 1)}% |")
    out.append("\n（盘后或周末 Bid/Ask 可能为 0 或失真，以交易时段数据为准；第189期要求用收盘价和交易时段的 Ask。）")
    return out


def report(ticker, weekly=False, brief=False, with_options=False):
    t, df = load(ticker, weekly)
    if df is None or len(df) < 30:
        return f"# {ticker}\n\n拿不到行情数据（代码错误或 Yahoo 无数据）。\n"
    df = add_indicators(df)
    r, p = df.iloc[-1], df.iloc[-2]
    last = r["Close"]
    unit = "周" if weekly else "日"
    fund = fundamentals(t)
    L = []
    w = L.append

    w(f"# {ticker} {fund.get('名称', '')} — {unit}线快照（截至 {df.index[-1].date()}）\n")
    w(f"收盘 **{f(last)}**（{pct(last, p['Close'])}），开 {f(r['Open'])} 高 {f(r['High'])} 低 {f(r['Low'])}，"
      f"量 {r['Volume'] / 1e6:.1f}M，量比(20{unit}) {f(r['量比20'])}")
    hi52 = df["High"].tail(52 if weekly else 252).max()
    lo52 = df["Low"].tail(52 if weekly else 252).min()
    w(f"52 周高 {f(hi52)}（距 {pct(last, hi52)}），52 周低 {f(lo52)}（距 {pct(last, lo52)}）")
    perf = []
    for lbl, n in (("5日", 5), ("1月", 21), ("3月", 63), ("6月", 126), ("1年", 252)):
        nn = max(1, n // 5) if weekly else n
        if len(df) > nn:
            perf.append(f"{lbl} {pct(last, df['Close'].iloc[-nn - 1])}")
    w("涨跌幅：" + "，".join(perf))
    if "板块" in fund:
        w(f"板块/行业：{fund.get('板块')} / {fund.get('行业')}")
    ne = next_earnings(t)
    if ne:
        w(f"下次财报日期（Yahoo）：{ne}")

    w("\n## 均线（第22期）\n")
    w("| 均线 | 值 | 现价相对 | 方向(5根) |\n|---|---|---|---|")
    for n in PARAMS["ma"]:
        col = f"MA{n}"
        if pd.notna(r[col]):
            slope = "↑" if r[col] > df[col].iloc[-6] else "↓"
            w(f"| MA{n} | {f(r[col])} | {pct(last, r[col])} | {slope} |")
    w(f"| BBI(3,6,12,24)（第67期） | {f(r['BBI'])} | {pct(last, r['BBI'])} | |")
    mas = [r[f"MA{n}"] for n in (20, 30, 60) if pd.notna(r[f"MA{n}"])]
    order = "多头排列（20>30>60）" if mas == sorted(mas, reverse=True) else \
        "空头排列（20<30<60）" if mas == sorted(mas) else "交织（无明确排列）"
    w(f"\n中期均线排列（第22期看 20/30/60 的方向和排列）：{order}；"
      f"现价在 200 日线（牛熊分界）{'上' if pd.notna(r['MA200']) and last > r['MA200'] else '下'}方")
    ev = []
    for a, b in (("MA5", "MA20"), ("MA5", "MA60"), ("MA5", "MA200"), ("MA60", "MA200")):
        ev += cross_events(df, a, b, 15)
    if ev:
        w("近 15 根均线交叉（第22期：5 日线穿越 20/30/60/200 才有意义，5×20 成功率较高）：" + "；".join(ev))

    w("\n## 趋势与动量指标\n")
    zero = "都在零轴上方（多头/进攻）" if r["DIF"] > 0 and r["DEA"] > 0 else \
        "都在零轴下方（空头/防御）" if r["DIF"] < 0 and r["DEA"] < 0 else "一正一负（趋势未定）"
    w(f"- MACD(12,26,9)（第31期）：DIF {f(r['DIF'])}，DEA {f(r['DEA'])}，柱 {f(r['MACD柱'])}（前一根 {f(p['MACD柱'])}）；"
      f"DIF/DEA {zero}")
    ev = cross_events(df, "DIF", "DEA", 15)
    if ev:
        w("  - 近 15 根：" + "；".join(x.replace("上穿", "金叉上穿").replace("下穿", "死叉下穿") for x in ev))
    flags = []
    if r["RSI6"] > 90:
        flags.append("RSI6 > 90（第301期不买条件）")
    elif r["RSI6"] > 80:
        flags.append("RSI6 > 80 超买（不追涨）")
    elif r["RSI6"] < 20:
        flags.append("RSI6 < 20 超卖（不杀跌）")
    w(f"- RSI 6/12/24（第30期，主要看 RSI6 收盘值）：{f(r['RSI6'], 1)} / {f(r['RSI12'], 1)} / {f(r['RSI24'], 1)}"
      f"（前一根 {f(p['RSI6'], 1)} / {f(p['RSI12'], 1)} / {f(p['RSI24'], 1)}）" + (f" → {flags[0]}" if flags else ""))
    j_hi, j_lo = streak(df["J"] > 100), streak(df["J"] < 0)
    kd = "K>90 且 D>80（同时超买）" if r["K"] > 90 and r["D"] > 80 else \
        "K<10 且 D<20（同时超卖）" if r["K"] < 10 and r["D"] < 20 else ""
    w(f"- KDJ(9,3,3)（第32期）：K {f(r['K'], 1)}，D {f(r['D'], 1)}，J {f(r['J'], 1)}"
      + (f"；J 连续 {j_hi} 根 > 100" if j_hi else "") + (f"；J 连续 {j_lo} 根 < 0" if j_lo else "")
      + (f"；{kd}" if kd else ""))
    pos = "中轨上方（强势，持有为主）" if last > r["BOLL中"] else "中轨下方（弱势，观望为主）"
    w(f"- 布林线(20,2)（第52期）：上 {f(r['BOLL上'])} 中 {f(r['BOLL中'])} 下 {f(r['BOLL下'])}，现价在{pos}；"
      f"带宽 {f(r['BOLL带宽%'], 1)}%（5 根前 {f(df['BOLL带宽%'].iloc[-6], 1)}%，60 根分位 "
      f"{df['BOLL带宽%'].tail(60).rank(pct=True).iloc[-1] * 100:.0f}%）")
    bias_hit = [f"BIAS{n} {'+' if r[f'BIAS{n}'] > 0 else '-'}{th}% 阈值" for n, th in PARAMS["bias_th"].items()
                if abs(r[f"BIAS{n}"]) >= th]
    w(f"- 乖离率 BIAS 6/12/24（第34期，美股阈值 ±6/±8/±11%）：{f(r['BIAS6'])}% / {f(r['BIAS12'])}% / {f(r['BIAS24'])}%"
      + (f" → 触及 {'、'.join(bias_hit)}" if bias_hit else ""))
    w(f"- ATR(14)（第71期）：{f(r['ATR'])}（{r['ATR'] / last * 100:.1f}% 现价）；"
      f"KC 通道 中轨 EMA20 {f(r['KC中'])}，上 {f(r['KC上'])} 下 {f(r['KC下'])}，现价在中轨{'上' if last > r['KC中'] else '下'}方")
    w(f"- SAR（第64期，参数用券商默认 0.02/0.2）：{f(r['SAR'])}，收盘在 SAR {'上方（持有）' if last > r['SAR'] else '下方（观望）'}"
      + ("，本根刚翻转" if (last > r["SAR"]) != (p["Close"] > p["SAR"]) else ""))
    td = int(r["九转"])
    w(f"- 九转 Setup 计数（第127期：连续收盘价对比 4 根前的收盘价）：{td:+d}"
      + ("（已到 9，等止跌/滞涨形态，不在当天进场）" if abs(td) >= 9 else "") + "；Countdown 13 未计算")
    o3 = df.tail(64)
    w(f"- OBV（第53期，只看近 3 个月）：近 3 个月 OBV {'创新高' if o3['OBV'].iloc[-1] >= o3['OBV'].max() else '创新低' if o3['OBV'].iloc[-1] <= o3['OBV'].min() else '在区间内'}，"
      f"近 20 根{'上升' if r['OBV'] > df['OBV'].iloc[-21] else '下降'}；价格近 20 根{'上涨' if last > df['Close'].iloc[-21] else '下跌'}")
    vol5_turn = df["量MA5"].iloc[-1] < df["量MA5"].iloc[-2] < df["量MA5"].iloc[-3]
    w(f"- 成交量：今日量比前一日 {pct(r['Volume'], p['Volume'])}；成交量 5 日均线{'连续拐头向下' if vol5_turn else '未连续下降'}（第301期缩量判断）")
    divs = divergence(df, "RSI6") + divergence(df, "DIF")
    if divs:
        w("- 背离（粗略自动检测，第30/31期定义：收盘价对 RSI6/DIF；需看图确认是否在连续趋势内、是否已修复）：" + "；".join(divs))
    wk = weak_line(df)
    if wk:
        w(f"- 第249期走弱警戒线候选：{wk}")

    if brief:
        hi, lo = swing_points(df, 5, 120)
        sup = [x for x in lo if x[1] < last][-2:]
        res = [x for x in hi if x[1] > last][-2:]
        w("\n近期支撑（局部低点）：" + ("，".join(f"{v:.2f}({d})" for d, v in sup) or "-")
          + "；近期压力（局部高点）：" + ("，".join(f"{v:.2f}({d})" for d, v in res) or "-"))
        keys = ["PE(TTM)", "Forward PE", "PEG", "Beta"]
        w("估值：" + "，".join(f"{k} {fmt_fund(k, fund[k])}" for k in keys if k in fund))
        return "\n".join(L) + "\n"

    w("\n## K 线形态（最近 5 根，仅形状识别，位置和成交量要另外判断；第16–29、49、15期）\n")
    pats = candle_patterns(df)
    w("\n".join(f"- {d}：{name}（{pos}）" for d, name, pos in pats) if pats else "- 无典型形态")
    w("\n最近 10 根 K 线：\n")
    w(f"| 日期 | 开 | 高 | 低 | 收 | 涨跌 | 量比 |\n|---|---|---|---|---|---|---|")
    tail = df.tail(11)
    for i in range(1, len(tail)):
        x, px = tail.iloc[i], tail.iloc[i - 1]
        w(f"| {tail.index[i].date()} | {f(x['Open'])} | {f(x['High'])} | {f(x['Low'])} | {f(x['Close'])} "
          f"| {pct(x['Close'], px['Close'])} | {f(x['量比20'])} |")

    w("\n## 支撑与压力候选（第213、222、224、12期；需结合图形确认有效性）\n")
    hi, lo = swing_points(df, 5, 250)
    sup = sorted([x for x in lo if x[1] < last], key=lambda x: -x[1])[:4]
    res = sorted([x for x in hi if x[1] > last], key=lambda x: x[1])[:4]
    w("- 下方局部低点（由近到远按价位）：" + ("，".join(f"{v:.2f}（{d}，{pct(v, last)}）" for d, v in sup) or "-"))
    w("- 上方局部高点：" + ("，".join(f"{v:.2f}（{d}，{pct(v, last)}）" for d, v in res) or "-"))
    w("- 近 120 根成交量密集区（近似筹码峰/密集交易区）：" +
      "，".join(f"{lo_:.2f}–{hi_:.2f}（占量 {s * 100:.0f}%）" for _, lo_, hi_, s in volume_profile(df)))
    h, hd, l, ld, up, lv = fib_levels(df)
    w(f"- 斐波那契回撤（近 120 根，{'低点 ' + str(ld) + ' → 高点 ' + str(hd) if up else '高点 ' + str(hd) + ' → 低点 ' + str(ld)}，"
      f"高 {f(h)} 低 {f(l)}）：" + "，".join(f"{k} = {v:.2f}" for k, v in lv.items()))

    if fund:
        w("\n## 基本面与估值（Yahoo Finance，第57–60、66、109、177、235期）\n")
        w("| 项目 | 值 |\n|---|---|")
        for k, v in fund.items():
            if k in ("名称", "板块", "行业"):
                continue
            w(f"| {k} | {fmt_fund(k, v)} |")
        adv = fund.get("10日均量")
        if adv:
            w(f"\n日均成交额约 {adv * last / 1e6:,.0f} 百万美元（10 日均量 × 现价）")

    if with_options:
        L += options_block(t, last)

    w("\n> 数据来源 Yahoo Finance，可能延迟或缺失；指标按笔记参数计算，形态与背离为自动识别，结论须由人按规则判断。")
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser(description="个股快照")
    ap.add_argument("tickers", nargs="+")
    ap.add_argument("--weekly", action="store_true", help="用周线")
    ap.add_argument("--brief", action="store_true", help="简要版（多只持仓）")
    ap.add_argument("--options", action="store_true", help="附带期权 ATM 报价")
    a = ap.parse_args()
    for tk in a.tickers:
        print(report(tk.upper(), a.weekly, a.brief, a.options))


if __name__ == "__main__":
    main()
