"""V-Master 10-Year (2016-2026) Ablation & Improvement Study — Zero Survivorship Bias, 100% Alpaca-Tradable.

Strict 3-way temporal split:
  Train      : 2016-01-01 .. 2021-12-31 (6 years)
  Validation : 2022-01-01 .. 2024-12-31 (3 years: 2022 bear + 2023-24 bull)
  Untouched OOS : 2025-01-01 .. 2026-12-21 (~2 years)

ONLY ETFs + Alpaca-listed Crypto (zero stock-list survivorship bias).
"""
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

VM_DIR = Path(__file__).resolve().parent
V2_DATA = VM_DIR.parent / "quant_lab_v2" / "data"
V1_DIR = VM_DIR.parent / "quant_lab"
sys.path.insert(0, str(V1_DIR))

from run_lab import (
    BIL_COST,
    CRYPTO_COST,
    FULL_END,
    FULL_START,
    OOS_END,
    OOS_START,
    STOCK_COST,
    TRAIN_END,
    TRAIN_START,
    VAL_END,
    VAL_START,
    calc_stats,
    get_rebal_dates,
    monte_carlo_dd,
    run_chandelier_sim,
    run_mr_sim,
    wilder_atr_df,
    year_return,
)

CANARIES = ["SPY", "EFA", "EEM", "AGG"]
OFF_BAA = ["QLD", "SSO", "UGL", "QQQ"]
DEF_BAA = ["BIL", "IEF", "UUP", "GLD"]
LEV_SET = {"QLD", "SSO", "UGL"}
IBS_ETFS = ["SPY", "QQQ", "IWM", "SMH", "GLD", "XLK", "XLF", "XLE"]
ALPACA_CRYPTO = ["BTC-USD", "ETH-USD", "SOL-USD", "LINK-USD", "XRP-USD", "AVAX-USD"]


def load_vmaster_data():
    O = pd.read_csv(V2_DATA / "open.csv", index_col="Date", parse_dates=True)
    H = pd.read_csv(V2_DATA / "high.csv", index_col="Date", parse_dates=True)
    L = pd.read_csv(V2_DATA / "low.csv", index_col="Date", parse_dates=True)
    C = pd.read_csv(V2_DATA / "close.csv", index_col="Date", parse_dates=True)

    # Merge AVAX-USD aligned to SPY dates (zero backfill before 2020-07-13 inception!)
    avax = pd.read_csv(VM_DIR / "data" / "AVAX-USD.csv", index_col=0, parse_dates=True)
    for df, col in ((O, "Open"), (H, "High"), (L, "Low"), (C, "Close")):
        df["AVAX-USD"] = avax[col].reindex(df.index).ffill(limit=3)
    return O, H, L, C


def backtest_weights_vm(w_df: pd.DataFrame, O: pd.DataFrame, C: pd.DataFrame) -> Tuple[pd.Series, float]:
    cols = list(dict.fromkeys(list(w_df.columns) + ["BIL"]))
    w = w_df.reindex(columns=cols, fill_value=0.0).fillna(0.0).copy()
    non_bil = [c for c in cols if c != "BIL"]
    w["BIL"] = np.maximum(0.0, 1.0 - w[non_bil].abs().sum(axis=1))

    w_eff = w.shift(1).fillna(0.0)
    w_prev = w_eff.shift(1).fillna(0.0)

    o_s = O[cols].reindex(w.index)
    c_s = C[cols].reindex(w.index)
    ret_on = (o_s / c_s.shift(1) - 1.0).replace([np.inf, -np.inf], np.nan).fillna(0.0)
    ret_id = (c_s / o_s - 1.0).replace([np.inf, -np.inf], np.nan).fillna(0.0)

    cvec = np.array([BIL_COST if c == "BIL" else (CRYPTO_COST if c in ALPACA_CRYPTO else STOCK_COST) for c in cols])
    turn_cost = (w_eff - w_prev).abs().values @ cvec
    r_on = (w_prev.values * ret_on.values).sum(axis=1)
    r_id = (w_eff.values * ret_id.values).sum(axis=1)
    daily_ret = (1.0 + r_on) * (1.0 + r_id) - 1.0 - turn_cost
    avg_inv = float(w_eff[non_bil].abs().sum(axis=1).loc[FULL_START:FULL_END].mean() * 100.0)
    return pd.Series(daily_ret, index=w.index), avg_inv


def run_g8_variant(
    O: pd.DataFrame, C: pd.DataFrame,
    tranches: int = 1,
    crash_guard: bool = False,
    vol_cap: float = 0.35,
) -> Tuple[pd.Series, float]:
    """Run G8 Keller BAA 2x with optional 4-tranche staggered rebalancing & intra-month crash guard."""
    dates = C.index
    r1m = C / C.shift(21) - 1.0
    r3m = C / C.shift(63) - 1.0
    r6m = C / C.shift(126) - 1.0
    r12m = C / C.shift(252) - 1.0
    m13612w = (12 * r1m + 4 * r3m + 2 * r6m + r12m) / 19.0
    sma50 = C.rolling(50).mean()
    vol20 = C.pct_change().rolling(20).std() * np.sqrt(252)

    cols = list(dict.fromkeys(OFF_BAA + DEF_BAA))
    m_rebal = get_rebal_dates(dates, "M")

    # Initialize staggered tranches
    tranche_holdings: List[Dict[str, float]] = [{"BIL": 1.0} for _ in range(tranches)]
    w_total = pd.DataFrame(0.0, index=dates, columns=cols)

    for i, d in enumerate(dates):
        if i >= 260:
            # Determine which tranches rebalance today
            for t_idx in range(tranches):
                do_rebal = (d in m_rebal) if tranches == 1 else ((i - 260) % 20 == t_idx * 5)
                if do_rebal:
                    if all(m13612w[c].iloc[i] > 0 for c in CANARIES):
                        top2 = sorted([(s, float(m13612w[s].iloc[i])) for s in OFF_BAA], key=lambda x: x[1], reverse=True)[:2]
                        tranche_holdings[t_idx] = {s: 0.5 for s, _ in top2}
                    else:
                        top2d = sorted([(s, float(m13612w[s].iloc[i])) for s in DEF_BAA], key=lambda x: x[1], reverse=True)[:2]
                        tranche_holdings[t_idx] = {s: 0.5 for s, _ in top2d}

            # Intra-month daily Crash Guard on held leveraged ETFs (QLD, SSO, UGL)
            if crash_guard:
                for t_idx in range(tranches):
                    new_h: Dict[str, float] = {}
                    for s, wt in tranche_holdings[t_idx].items():
                        if s in LEV_SET:
                            below_sma50 = C[s].iloc[i] < sma50[s].iloc[i]
                            high_vol = vol20[s].iloc[i] > vol_cap
                            if below_sma50 or high_vol:
                                # De-risk into best defensive asset (>0 13612W) or BIL
                                best_d = max(DEF_BAA, key=lambda x: float(m13612w[x].iloc[i]))
                                target_d = best_d if m13612w[best_d].iloc[i] > 0 else "BIL"
                                new_h[target_d] = new_h.get(target_d, 0.0) + wt
                            else:
                                new_h[s] = new_h.get(s, 0.0) + wt
                        else:
                            new_h[s] = new_h.get(s, 0.0) + wt
                    tranche_holdings[t_idx] = new_h

        # Average across tranches
        for h_map in tranche_holdings:
            for s, wt in h_map.items():
                w_total.at[d, s] += wt / float(tranches)

    return backtest_weights_vm(w_total, O, C)


def main() -> None:
    O, H, L, C = load_vmaster_data()

    # 1. Ablation of G8 Upgrades (Zero Survivorship Bias)
    g8_base = run_g8_variant(O, C, tranches=1, crash_guard=False)
    g8_cg = run_g8_variant(O, C, tranches=1, crash_guard=True, vol_cap=0.35)
    g8_4t = run_g8_variant(O, C, tranches=4, crash_guard=False)
    g8_4t_cg = run_g8_variant(O, C, tranches=4, crash_guard=True, vol_cap=0.35)

    # 2. Upgrade 3: Alpaca-Only 6-Coin Crypto Chandelier Sleeve (Zero Survivorship Bias)
    j3_alpaca = run_chandelier_sim(
        ALPACA_CRYPTO, O, H, L, C,
        lookback=20, trail_atr=3.0, max_pos=3, max_pos_wt=0.30, risk_pct=0.015, sector_cap=None,
    )

    # 3. Upgrade 4: Pure-ETF IBS Mean Reversion 3rd Sleeve (Zero Survivorship Bias)
    sma200 = C.rolling(200).mean()
    sma5 = C.rolling(5).mean()
    atr14 = wilder_atr_df(H, L, C, 14)
    ibs = (C - L) / (H - L).replace(0.0, np.nan)
    c_etf_ibs = run_mr_sim(
        IBS_ETFS, O, H, L, C, sma200, sma5, atr14,
        (C > sma200) & (ibs < 0.20), 1.0 - ibs,
        exit_mode="prev_high", max_pos=4, max_days=6, stop_atr=2.5,
    )

    # Pick best G8 variant STRICTLY on Train + Val (2016..2024) — zero OOS peeking!
    g8_candidates = {
        "G8_Baseline_Monthly": g8_base,
        "G8_U1_CrashGuard": g8_cg,
        "G8_U2_4Tranche_Wkly": g8_4t,
        "G8_U12_4Tranche_CG": g8_4t_cg,
    }
    best_g8_name, best_g8_sc = "", -999.0
    for nm, (rs, _) in g8_candidates.items():
        tr = calc_stats(rs, TRAIN_START, TRAIN_END)
        va = calc_stats(rs, VAL_START, VAL_END)
        sc = 0.40 * tr["sharpe"] + 0.45 * va["sharpe"] + 0.15 * min(va["calmar"], 3.0)
        if sc > best_g8_sc:
            best_g8_sc, best_g8_name = sc, nm
    rG, iG = g8_candidates[best_g8_name]
    rJ, iJ = j3_alpaca
    rC, iC = c_etf_ibs

    # 4. V-Master Ensembles (Zero Survivorship Bias!)
    vm_50_50 = (0.50 * rG + 0.50 * rJ, 0.50 * iG + 0.50 * iJ)
    vm_40_35_25 = (0.40 * rG + 0.35 * rJ + 0.25 * rC, 0.40 * iG + 0.35 * iJ + 0.25 * iC)

    # Inverse-Vol 3-Sleeve computed strictly on Train+Val (2016..2024)
    df_3 = pd.DataFrame({best_g8_name: rG, "J3_Alpaca_Crypto": rJ, "C_ETF_IBS": rC})
    v3 = df_3.loc[TRAIN_START:VAL_END].std()
    w3 = (1.0 / v3) / (1.0 / v3).sum()
    vm_invvol = ((df_3 * w3).sum(axis=1), float(iG * w3[best_g8_name] + iJ * w3["J3_Alpaca_Crypto"] + iC * w3["C_ETF_IBS"]))

    spy_ret = C["SPY"].pct_change().fillna(0.0)

    models = {
        **g8_candidates,
        "U3_J3_Alpaca_Crypto": j3_alpaca,
        "U4_C_ETF_IBS": c_etf_ibs,
        "VM1_50G8_50Crypto": vm_50_50,
        "VM2_40G8_35Cry_25IBS": vm_40_35_25,
        "VM3_InvVol_3Sleeve": vm_invvol,
        "BM_SPY_BuyHold": (spy_ret, 100.0),
    }

    rows = []
    for name, (rs, inv) in models.items():
        tr = calc_stats(rs, TRAIN_START, TRAIN_END)
        va = calc_stats(rs, VAL_START, VAL_END)
        oo = calc_stats(rs, OOS_START, OOS_END)
        fu = calc_stats(rs, FULL_START, FULL_END)
        y22 = year_return(rs, 2022)
        mc = monte_carlo_dd(rs)
        cap_1200_10y = 1200.0 / (fu["cagr"] / 100.0) if fu["cagr"] > 0.5 else np.nan
        cap_2400_10y = 2400.0 / (fu["cagr"] / 100.0) if fu["cagr"] > 0.5 else np.nan
        cap_1200_oos = 1200.0 / (oo["cagr"] / 100.0) if oo["cagr"] > 0.5 else np.nan
        rows.append({
            "name": name,
            "train_cagr": round(tr["cagr"], 2), "train_shp": round(tr["sharpe"], 2),
            "val_cagr": round(va["cagr"], 2), "val_shp": round(va["sharpe"], 2), "ret_2022": round(y22, 2),
            "oos_cagr": round(oo["cagr"], 2), "oos_shp": round(oo["sharpe"], 2), "oos_dd": round(oo["max_dd"], 2),
            "full_cagr": round(fu["cagr"], 2), "full_shp": round(fu["sharpe"], 2), "full_dd": round(fu["max_dd"], 2),
            "full_calmar": round(fu["calmar"], 2), "mc95_1y_dd": round(mc["mc_1y_95_dd"], 1),
            "cap_1200_10y": round(cap_1200_10y, 0) if not np.isnan(cap_1200_10y) else None,
            "cap_2400_10y": round(cap_2400_10y, 0) if not np.isnan(cap_2400_10y) else None,
            "cap_1200_oos": round(cap_1200_oos, 0) if not np.isnan(cap_1200_oos) else None,
        })

    df_res = pd.DataFrame(rows)
    df_res.to_csv(VM_DIR / "ablation_results.csv", index=False)

    # Pick best V-Master among VM1, VM2, VM3 strictly by Train+Val Sharpe+Calmar
    vm_picks = ["VM1_50G8_50Crypto", "VM2_40G8_35Cry_25IBS", "VM3_InvVol_3Sleeve"]
    best_vm_name = max(
        vm_picks,
        key=lambda n: 0.4 * calc_stats(models[n][0], TRAIN_START, TRAIN_END)["sharpe"]
                    + 0.45 * calc_stats(models[n][0], VAL_START, VAL_END)["sharpe"]
                    + 0.15 * calc_stats(models[n][0], FULL_START, VAL_END)["calmar"],
    )

    lines = [
        "=== V-MASTER ABLATION & IMPROVEMENT STUDY (2016-2026, ZERO SURVIVORSHIP BIAS) ===",
        f"Best G8 Variant (selected strictly on Train+Val): {best_g8_name}",
        f"InvVol 3-Sleeve Weights (2016-2024): " + ", ".join(f"{k}={v*100:.1f}%" for k, v in w3.items()),
        f"Best V-Master Ensemble (selected strictly on Train+Val): {best_vm_name}",
        "",
    ]
    for _, r in df_res.iterrows():
        c12 = f"${r['cap_1200_10y']:,.0f}" if pd.notna(r["cap_1200_10y"]) else "N/A"
        c24 = f"${r['cap_2400_10y']:,.0f}" if pd.notna(r["cap_2400_10y"]) else "N/A"
        coos = f"${r['cap_1200_oos']:,.0f}" if pd.notna(r["cap_1200_oos"]) else "N/A"
        lines.append(
            f"  {r['name']:22s} | 10Y:{r['full_cagr']:+5.1f}% Shp:{r['full_shp']:4.2f} DD:{r['full_dd']:6.1f}% Cal:{r['full_calmar']:.2f} | "
            f"2022:{r['ret_2022']:+5.1f}% | ValShp:{r['val_shp']:4.2f} | "
            f"OOS:{r['oos_cagr']:+5.1f}% Shp:{r['oos_shp']:4.2f} DD:{r['oos_dd']:5.1f}% | "
            f"MC95:{r['mc95_1y_dd']:5.1f}% | $1.2k:{c12} ($2.4k:{c24}, OOS$1.2k:{coos})"
        )

    lines.append("\n=== PAIRWISE DAILY CORRELATION (3 V-Master Sleeves, 2016-2026) ===")
    lines.append(df_3.loc[FULL_START:FULL_END].corr().round(2).to_string())

    lines.append("\n=== YEAR-BY-YEAR RETURNS (V-Master vs G8 Baseline vs SPY) ===")
    for y in range(2016, 2027):
        lines.append(
            f"  {y}: {best_vm_name}={year_return(models[best_vm_name][0], y):+6.1f}% | "
            f"VM1_50_50={year_return(vm_50_50[0], y):+6.1f}% | "
            f"G8_Base={year_return(g8_base[0], y):+6.1f}% | "
            f"SPY={year_return(spy_ret, y):+6.1f}%"
        )

    report = "\n".join(lines)
    (VM_DIR / "ablation_summary.txt").write_text(report + "\n")
    print(report)

    # Plot 3-panel publication chart
    plot_vmaster_chart(best_vm_name, models[best_vm_name][0], vm_50_50[0], g8_base[0], spy_ret)


def plot_vmaster_chart(win_name, win_ret, vm1_ret, g8_ret, spy_ret):
    fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(14, 11), gridspec_kw={"height_ratios": [2.3, 1.1, 1.3]})
    fig.patch.set_facecolor("#0f172a")
    for ax in (ax1, ax2, ax3):
        ax.set_facecolor("#111827")
        ax.tick_params(colors="#cbd5e1", labelsize=9)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.spines["left"].set_color("#334155")
        ax.spines["bottom"].set_color("#334155")
        ax.grid(color="#1e293b", linestyle="--", linewidth=0.6)

    for ax in (ax1, ax2):
        ax.axvspan(pd.to_datetime("2022-01-01"), pd.to_datetime("2022-12-31"), color="#ef4444", alpha=0.09)
        ax.axvspan(pd.to_datetime(OOS_START), pd.to_datetime(OOS_END), color="#22c55e", alpha=0.07)
        ax.axvline(pd.to_datetime(VAL_START), color="#38bdf8", linestyle=":", linewidth=1.3)
        ax.axvline(pd.to_datetime(OOS_START), color="#f59e0b", linestyle=":", linewidth=1.5)

    items = [
        (f"{win_name} (V-Master Winner)", win_ret, "#22c55e", 2.2),
        ("VM1_50G8_50Crypto (50/50)", vm1_ret, "#f59e0b", 1.8),
        ("G8_BAA_2x Baseline", g8_ret, "#38bdf8", 1.4),
    ]
    for nm, rs, col, lw in items:
        eq = (1.0 + rs.loc[FULL_START:FULL_END]).cumprod() * 100_000.0
        dd = (eq / eq.cummax() - 1.0) * 100.0
        ax1.plot(eq.index, eq.values, color=col, linewidth=lw, label=nm)
        ax2.plot(dd.index, dd.values, color=col, linewidth=lw - 0.2, label=f"{nm.split()[0]} DD")

    eq_s = (1.0 + spy_ret.loc[FULL_START:FULL_END]).cumprod() * 100_000.0
    dd_s = (eq_s / eq_s.cummax() - 1.0) * 100.0
    ax1.plot(eq_s.index, eq_s.values, color="#94a3b8", linewidth=1.3, linestyle="--", label="SPY Buy & Hold")
    ax2.plot(dd_s.index, dd_s.values, color="#94a3b8", linewidth=1.1, linestyle="--", label="SPY DD")

    ax1.set_yscale("log")
    ax1.set_title("V-Master (Zero-Survivorship-Bias, 100% Alpaca-Tradable) vs G8 Baseline vs SPY (2016-2026, $100k Log)", color="#f8fafc", fontsize=12, fontweight="bold", pad=10)
    ax1.set_ylabel("Equity ($, Log)", color="#cbd5e1")
    ax1.legend(loc="upper left", ncol=2, facecolor="#1e293b", edgecolor="#334155", labelcolor="#f8fafc", fontsize=8.5)
    ax2.set_ylabel("Drawdown (%)", color="#cbd5e1")
    ax2.set_title("Drawdown Comparison (%)", color="#e2e8f0", fontsize=10, pad=4)
    ax2.legend(loc="lower left", ncol=4, facecolor="#1e293b", edgecolor="#334155", labelcolor="#f8fafc", fontsize=8.5)

    yrs = list(range(2016, 2027))
    x = np.arange(len(yrs))
    w = 0.26
    ax3.bar(x - w, [year_return(win_ret, y) for y in yrs], width=w, color="#22c55e", label=win_name)
    ax3.bar(x, [year_return(g8_ret, y) for y in yrs], width=w, color="#38bdf8", label="G8 Baseline")
    ax3.bar(x + w, [year_return(spy_ret, y) for y in yrs], width=w, color="#64748b", label="SPY")
    ax3.axhline(0, color="#64748b", linewidth=0.8)
    ax3.set_xticks(x)
    ax3.set_xticklabels([str(y) for y in yrs])
    ax3.set_ylabel("Annual Return (%)", color="#cbd5e1")
    ax3.set_title("Calendar Year Returns (2016-2026)", color="#e2e8f0", fontsize=10, pad=4)
    ax3.legend(loc="upper right", ncol=3, facecolor="#1e293b", edgecolor="#334155", labelcolor="#f8fafc", fontsize=8.5)

    plt.tight_layout()
    plt.savefig(VM_DIR / "vmaster_10y_chart.png", dpi=150, facecolor=fig.get_facecolor())
    plt.close(fig)


if __name__ == "__main__":
    main()
