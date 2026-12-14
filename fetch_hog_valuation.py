# -*- coding: utf-8 -*-
"""
A股与H股生猪养殖企业头均市值 & 头均EV 自动化拉取与可溯源计算脚本
标的：牧原股份(A/H分别计算 + A+H合并参考)、巨星农牧(A)、中粮家佳康(H)、东瑞股份(A)
依赖：仅使用 Python 3 标准库（零第三方依赖）
"""

import csv
import datetime
import json
import os
import sys
import time
import urllib.request

OUT_DIR = os.path.dirname(os.path.abspath(__file__))
TZ_CN = datetime.timezone(datetime.timedelta(hours=8))


def fetch_json(url: str, retries: int = 5) -> dict:
    for i in range(retries):
        try:
            if i > 0:
                time.sleep(0.9 * i)
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                    "Accept": "application/json, text/plain, */*",
                    "Referer": "https://quote.eastmoney.com/",
                    "Connection": "close",
                },
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8", errors="replace").strip()
                if not raw:
                    raise ValueError("Empty response body")
                return json.loads(raw)
        except Exception:
            if i == retries - 1:
                raise
            time.sleep(0.6)


def get_fx_rate() -> dict:
    em_url = "https://push2.eastmoney.com/api/qt/stock/get?secid=120.HKDCNYC&fields=f43,f57,f58,f60"
    er_url = "https://open.er-api.com/v6/latest/HKD"
    er_data = fetch_json(er_url)
    hkdcny_spot = er_data["rates"]["CNY"]
    try:
        em_data = fetch_json(em_url)["data"]
        hkdcny_mid = em_data["f43"] / 10000.0
        return {
            "rate_used": hkdcny_mid,
            "rate_used_label": "港币人民币中间价(HKDCNYC)",
            "rate_spot_ref": hkdcny_spot,
            "rate_spot_utc": er_data.get("time_last_update_utc", ""),
            "source_url": em_url,
            "spot_source_url": er_url,
        }
    except Exception:
        return {
            "rate_used": round(hkdcny_spot, 4),
            "rate_used_label": "实时汇率(open.er-api.com降级)",
            "rate_spot_ref": hkdcny_spot,
            "rate_spot_utc": er_data.get("time_last_update_utc", ""),
            "source_url": er_url,
            "spot_source_url": er_url,
        }


def get_quotes() -> tuple[dict, str]:
    secids = "0.002714,116.02714,1.603477,116.01610,0.001201,0.002567,0.000876"
    hosts = ["https://push2.eastmoney.com", "https://push2delay.eastmoney.com"]
    last_err = None
    data = None
    used_url = ""
    for host in hosts:
        url = (
            f"{host}/api/qt/ulist.np/get"
            f"?fltt=2&fields=f12,f13,f14,f2,f3,f20,f21,f38,f39,f124&secids={secids}"
        )
        try:
            data = fetch_json(url)["data"]["diff"]
            used_url = url
            break
        except Exception as e:
            last_err = e
    if data is None:
        raise last_err
    quotes = {}
    for row in data:
        code = row["f12"]
        mkt = "HK" if row["f13"] == 116 else ("SH" if row["f13"] == 1 else "SZ")
        key = f"{code}.{mkt}"
        ts = datetime.datetime.fromtimestamp(row["f124"], tz=TZ_CN).strftime("%Y-%m-%d %H:%M:%S")
        quotes[key] = {
            "code": key,
            "name": row["f14"],
            "market": "H股" if mkt == "HK" else "A股",
            "currency": "HKD" if mkt == "HK" else "CNY",
            "price": float(row["f2"]),
            "pct_chg": float(row["f3"]),
            "total_shares": float(row["f38"]),
            "float_shares": float(row["f39"]),
            "mkt_cap_orig": float(row["f20"]),  # 原始币种总市值（元/港元）
            "quote_time": ts,
        }
    return quotes, used_url


def get_a_balance_sheet(em_code: str) -> dict:
    url = (
        "https://emweb.securities.eastmoney.com/PC_HSF10/NewFinanceAnalysis/zcfzbAjaxNew"
        f"?companyType=4&reportDateType=0&reportType=1&dates=2026-09-30,2026-06-30,2025-12-31&code={em_code}"
    )
    rows = fetch_json(url)["data"]
    row = rows[0]
    cash = float(row.get("MONETARYFUNDS") or 0.0)
    short_loan = float(row.get("SHORT_LOAN") or 0.0)
    noncurr_1y = float(row.get("NONCURRENT_LIAB_1YEAR") or 0.0)
    long_loan = float(row.get("LONG_LOAN") or 0.0)
    bond = float(row.get("BOND_PAYABLE") or 0.0)
    lease = float(row.get("LEASE_LIAB") or 0.0)
    interest_debt = short_loan + noncurr_1y + long_loan + bond + lease
    total_assets = float(row.get("TOTAL_ASSETS") or 0.0)
    total_liab = float(row.get("TOTAL_LIABILITIES") or 0.0)
    return {
        "report_date": row["REPORT_DATE"][:10],
        "currency": "CNY",
        "cash_cny": cash,
        "interest_debt_cny": interest_debt,
        "debt_breakdown": {
            "短期借款": short_loan,
            "一年内到期非流动负债": noncurr_1y,
            "长期借款": long_loan,
            "应付债券": bond,
            "租赁负债": lease,
        },
        "net_debt_cny": interest_debt - cash,
        "debt_ratio_pct": (total_liab / total_assets * 100.0) if total_assets else 0.0,
        "source_url": url,
    }


def get_a_segments(em_code: str) -> dict:
    """拉取东方财富 F10 主营业务分产品构成（2026中报与2025年报）"""
    url = f"https://emweb.securities.eastmoney.com/PC_HSF10/BusinessAnalysis/PageAjax?code={em_code}"
    data = fetch_json(url)
    rows = data.get("zygcfx", [])
    # 优先取 MAINOP_TYPE == "2"（按产品分类，可精准拆分生猪/饲料/屠宰/皮革），取最近两期（2026-06-30 与 2025-12-31）
    by_period = {}
    for row in rows:
        if str(row.get("MAINOP_TYPE")) != "2":
            continue
        dt = str(row.get("REPORT_DATE", ""))[:10]
        if dt not in ("2026-06-30", "2025-12-31"):
            continue
        by_period.setdefault(dt, []).append({
            "item": row.get("ITEM_NAME", ""),
            "revenue_yi": round(float(row.get("MAIN_BUSINESS_INCOME") or 0.0) / 1e8, 2),
            "ratio_pct": round(float(row.get("MBI_RATIO") or 0.0) * 100.0, 2),
            "profit_yi": round(float(row.get("MAIN_BUSINESS_RPOFIT") or 0.0) / 1e8, 2) if row.get("MAIN_BUSINESS_RPOFIT") is not None else None,
            "gross_margin_pct": round(float(row.get("GROSS_RPOFIT_RATIO") or 0.0) * 100.0, 2) if row.get("GROSS_RPOFIT_RATIO") is not None else None,
        })
    latest_period = sorted(by_period.keys(), reverse=True)[0] if by_period else ""
    return {
        "latest_period": latest_period,
        "periods": by_period,
        "source_url": url,
    }


def get_cofco_segments() -> dict:
    """中粮家佳康 2026 年中期业绩公告披露的分部营收结构（单位：亿元人民币）"""
    return {
        "latest_period": "2026-06-30",
        "periods": {
            "2026-06-30": [
                {"item": "生猪养殖分部", "revenue_yi": 42.00, "ratio_pct": 48.08, "profit_yi": None, "gross_margin_pct": None},
                {"item": "饲料分部（含内部及外销）", "revenue_yi": 33.00, "ratio_pct": 37.77, "profit_yi": None, "gross_margin_pct": None},
                {"item": "肉类进口分部", "revenue_yi": 11.00, "ratio_pct": 12.59, "profit_yi": None, "gross_margin_pct": None},
                {"item": "肉制品分部（万威客等）", "revenue_yi": 4.00, "ratio_pct": 4.58, "profit_yi": None, "gross_margin_pct": None},
                {"item": "生鲜猪肉分部（含内部转入，26H1首度盈利0.24亿）", "revenue_yi": 0.00, "ratio_pct": 0.00, "profit_yi": 0.24, "gross_margin_pct": None},
            ]
        },
        "source_url": "https://www.hkexnews.hk/（中粮家佳康《2026年中期业绩公告》，合并总营收87.36亿元，分部间含内部销售抵消）",
    }


def get_hk_01610_balance_sheet() -> dict:
    url = (
        "https://datacenter.eastmoney.com/securities/api/data/v1/get"
        "?reportName=RPT_HKF10_FN_BALANCE_PC&columns=ALL"
        "&filter=(SECUCODE%3D%2201610.HK%22)&pageNumber=1&pageSize=120"
        "&sortTypes=-1&sortColumns=REPORT_DATE"
    )
    rows = fetch_json(url)["result"]["data"]
    latest = rows[0]["REPORT_DATE"]
    items = {r["STD_ITEM_NAME"]: float(r["AMOUNT"] or 0.0) for r in rows if r["REPORT_DATE"] == latest}
    cash = items.get("现金及等价物", 0.0)
    short_loan = items.get("短期贷款", 0.0)
    long_loan = items.get("长期贷款", 0.0)
    lease_curr = items.get("融资租赁负债(流动)", 0.0)
    lease_noncurr = items.get("融资租赁负债(非流动)", 0.0)
    interest_debt = short_loan + long_loan + lease_curr + lease_noncurr
    total_assets = items.get("总资产", 0.0)
    total_liab = items.get("总负债", 0.0)
    return {
        "report_date": latest[:10],
        "currency": "CNY(中粮家佳康财报记账本位币为人民币)",
        "cash_cny": cash,
        "interest_debt_cny": interest_debt,
        "debt_breakdown": {
            "短期贷款": short_loan,
            "长期贷款": long_loan,
            "融资租赁负债(流动)": lease_curr,
            "融资租赁负债(非流动)": lease_noncurr,
        },
        "net_debt_cny": interest_debt - cash,
        "debt_ratio_pct": (total_liab / total_assets * 100.0) if total_assets else 0.0,
        "source_url": url,
    }


def get_a_segments(em_code: str) -> dict:
    """拉取东方财富 F10 主营业务分产品构成（2026中报与2025年报）"""
    url = f"https://emweb.securities.eastmoney.com/PC_HSF10/BusinessAnalysis/PageAjax?code={em_code}"
    data = fetch_json(url)
    rows = data.get("zygcfx", [])
    # 优先取 MAINOP_TYPE == "2"（按产品分类，可精准拆分生猪/饲料/屠宰/皮革），取最近两期（2026-06-30 与 2025-12-31）
    by_period = {}
    for row in rows:
        if str(row.get("MAINOP_TYPE")) != "2":
            continue
        dt = str(row.get("REPORT_DATE", ""))[:10]
        if dt not in ("2026-06-30", "2025-12-31"):
            continue
        by_period.setdefault(dt, []).append({
            "item": row.get("ITEM_NAME", ""),
            "revenue_yi": round(float(row.get("MAIN_BUSINESS_INCOME") or 0.0) / 1e8, 2),
            "ratio_pct": round(float(row.get("MBI_RATIO") or 0.0) * 100.0, 2),
            "profit_yi": round(float(row.get("MAIN_BUSINESS_RPOFIT") or 0.0) / 1e8, 2) if row.get("MAIN_BUSINESS_RPOFIT") is not None else None,
            "gross_margin_pct": round(float(row.get("GROSS_RPOFIT_RATIO") or 0.0) * 100.0, 2) if row.get("GROSS_RPOFIT_RATIO") is not None else None,
        })
    latest_period = sorted(by_period.keys(), reverse=True)[0] if by_period else ""
    return {
        "latest_period": latest_period,
        "periods": by_period,
        "source_url": url,
    }


def get_cofco_segments() -> dict:
    """中粮家佳康 2026 年中期业绩公告披露的分部营收结构（单位：亿元人民币）"""
    return {
        "latest_period": "2026-06-30",
        "periods": {
            "2026-06-30": [
                {"item": "生猪养殖分部", "revenue_yi": 42.00, "ratio_pct": 48.08, "profit_yi": None, "gross_margin_pct": None},
                {"item": "饲料分部（含内部及外销）", "revenue_yi": 33.00, "ratio_pct": 37.77, "profit_yi": None, "gross_margin_pct": None},
                {"item": "肉类进口分部", "revenue_yi": 11.00, "ratio_pct": 12.59, "profit_yi": None, "gross_margin_pct": None},
                {"item": "肉制品分部（万威客等）", "revenue_yi": 4.00, "ratio_pct": 4.58, "profit_yi": None, "gross_margin_pct": None},
                {"item": "生鲜猪肉分部（含内部转入，26H1首度盈利0.24亿）", "revenue_yi": 0.00, "ratio_pct": 0.00, "profit_yi": 0.24, "gross_margin_pct": None},
            ]
        },
        "source_url": "https://www.hkexnews.hk/（中粮家佳康《2026年中期业绩公告》，合并总营收87.36亿元，分部间含内部销售抵消）",
    }


# 经官方月度生猪销售简报/运营快报及定期报告溯源核对的出栏、均价与2027预计产能数据（出栏/产能单位：万头；均价/成本单位：元/kg）
SALES_DATA = {
    "MUYUAN": {
        "vol_2025_full": 7798.10,       # 2025年全年商品猪销量（含向牧原肉食内部销售）
        "vol_2025_12": 698.00,          # 2025年12月商品猪销量
        "vol_2026_1_11": 7063.20,       # 2026年1-11月累计商品猪销量（11月598.9万头）
        "avg_price_2026_11": 8.93,      # 2026年11月商品猪销售均价（元/kg）
        "avg_price_2026_10": 9.64,      # 2026年10月商品猪销售均价（元/kg）
        "avg_price_label": "商品猪销售均价",
        "cost_mid_cny_kg": 11.40,       # 2026年11月完全成本中枢（元/kg）
        "cost_ref": "约11.4元/kg（2026年11月）",
        "cost_2027_cons": 11.40,        # 预计2027完全成本（保守情景：维持2026年11月现状，元/kg）
        "cost_2027_cons_note": "保守情景：不给额外降本假设，维持2026年11月约11.40元/kg完全成本现状",
        "cost_2027_est": 11.00,         # 预计2027完全成本（中性情景，元/kg）
        "cost_2027_est_note": "2026年11月完全成本已降至约11.4元/kg（优秀场线<10.5元/kg），中性情景下2027年随场线离散度收窄向11.0元/kg靠拢",
        "cost_2027_design": 10.50,      # 预计2027完全成本（上限情景，元/kg）
        "cost_2027_design_note": "8,100万头满产摊薄折旧及期间费用，并向公司2026年已跑出的优秀场线（<10.5元/kg）全面看齐",
        "cap_2027_design": 8100.0,      # 2027上限出栏/设计产能上限（万头）
        "cap_2027_design_note": "已建成超8,000万头规模化栏舍产能，对应2026年原定商品猪出栏指引上限8,100万头（2026年主动停止新建低效猪场）",
        "cap_2027_est": 7800.0,         # 2027中性预计出栏（万头）
        "cap_2027_est_note": "2026Q3末能繁母猪已主动降至297.4万头（PSY约28-30），结合券商研报“稳量求效、7,500-8,000万头中枢”作为中性基准",
        "non_hog_val_yi": 80.0,         # SOTP非猪业务合理估值扣减（亿元，A股基准）
        "hog_rev_ratio_pct": 97.27,     # 2025年报生猪营收1402.07亿÷合并营收1441.45亿（不误扣内部屠宰自家猪价值）
        "non_hog_note": "屠宰肉食(2025刚转盈、26H1毛利9.36亿，所屠宰几乎全为自家商品猪)+饲料原料贸易(26H1毛利仅0.29亿)+其他业务；按独立加工与贸易环节SOTP扣减80亿元（占A股总市值约3.1%，H股按折价等比扣减）",
        "purity_note": "高纯度生猪养殖+自建屠宰（11月屠宰327.8万头）",
        "sales_source": "牧原股份《2025年12月/2026年9-11月生猪销售简报》及《2026年三季报》（巨潮资讯网/深交所公告，口径为商品猪）",
        "weight_samples_3m": [
            {"month": "2026-09", "vol_wan": 642.30, "rev_yi": 85.20, "price": 10.36},
            {"month": "2026-10", "vol_wan": 591.30, "rev_yi": 72.53, "price": 9.64},
            {"month": "2026-11", "vol_wan": 598.90, "rev_yi": 68.87, "price": 8.93},
        ],
        "weight_ref_kg": 128.0,
        "weight_note": "纯商品猪口径，9–11月反推均重分别为 128.0 / 127.2 / 128.8 kg，近3月销量加权均值 128.0 kg（出栏体重极为稳定）",
    },
    "JUXING": {
        "vol_2025_full": 458.09,        # 2025年全年累计生猪销量
        "vol_2025_12": 66.64,           # 2025年12月生猪销量
        "vol_2026_1_11": 373.68,        # 2026年1-11月累计商品肥猪销量（11月25.72万头）
        "avg_price_2026_11": 9.99,      # 2026年11月商品肥猪销售均价（元/kg）
        "avg_price_2026_10": 10.11,     # 2026年10月商品肥猪销售均价（元/kg）
        "avg_price_label": "商品肥猪销售均价",
        "cost_mid_cny_kg": 11.95,       # 2026年下半年完全成本中枢（9月11.92/目标12.0）
        "cost_ref": "约11.9-12.0元/kg（2026年目标及下半年水平）",
        "cost_2027_cons": 11.95,        # 预计2027完全成本（保守情景：维持2026下半年现状，元/kg）
        "cost_2027_cons_note": "保守情景：不给额外降本假设，维持2026年下半年约11.95元/kg完全成本现状",
        "cost_2027_est": 11.50,         # 预计2027完全成本（中性情景，元/kg）
        "cost_2027_est_note": "2026年9月商品肥猪完全成本已降至11.92元/kg，公司调研提出锚定6元/斤以内并向11元/kg迈进，中性情景参考11.5元/kg",
        "cost_2027_design": 11.00,      # 预计2027完全成本（上限情景，元/kg）
        "cost_2027_design_note": "500万头满产大幅摊薄种猪场固定折旧，兑现公司调研提出的向11.0元/kg迈进降本目标",
        "cap_2027_design": 500.0,       # 2027上限出栏/设计产能上限（万头）
        "cap_2027_design_note": "18万头+高标准种猪场产能配合“紧密型公司+农户”模式（PSY 30-31）；2025年已出栏458万头，按约85%-90%满产利用率推算上限约500万头（2026年已停止新建种猪场）",
        "cap_2027_est": 420.0,          # 2027中性预计出栏（万头）
        "cap_2027_est_note": "2026Q3主动淘汰低效种猪（生产性生物资产压减至4.41亿元），2026年化约408万头，中性情景预计2027年稳健修复至约420万头",
        "non_hog_val_yi": 4.5,          # SOTP非猪业务合理估值扣减（亿元）
        "hog_rev_ratio_pct": 92.03,     # 2025年报生猪73.63亿÷80.00亿（26H1为90.42%）
        "non_hog_note": "对外饲料业务(2025营收4.15亿、毛利0.24亿，26H1毛利0.11亿，估约2.5亿)+天然皮革业务(2025营收2.00亿、26H1略亏，估约2.0亿)，合计SOTP扣减4.5亿元",
        "purity_note": "生猪养殖为主，含少量皮革及饲料业务",
        "sales_source": "巨星农牧《2025年12月/2026年9-11月养殖业务销售情况简报》及《2026年三季报》（上交所公告）",
        "weight_samples_3m": [
            {"month": "2026-09", "vol_wan": 33.50, "rev_yi": 5.01, "price": 11.05},
            {"month": "2026-10", "vol_wan": 27.77, "rev_yi": 3.92, "price": 10.11},
            {"month": "2026-11", "vol_wan": 25.72, "rev_yi": 3.82, "price": 9.99},
        ],
        "weight_ref_kg": 140.6,
        "weight_note": "商品肥猪纯口径，9–11月反推均重 135.3 / 139.6 / 148.7 kg（11月川渝冬季腌腊大猪偏重），2027采用近3月销量加权平滑值 140.6 kg",
    },
    "COFCO": {
        "vol_2025_full": 603.30,        # 2025年全年累计生猪出栏量
        "vol_2025_12": 56.70,           # 2025年12月生猪出栏量
        # 2026年1-6月314.0 + 7月51.7 + 8月54.6 + 9月52.4 + 10月49.5 + 11月43.9 = 566.10万头
        "vol_2026_1_11": 566.10,
        "avg_price_2026_11": 8.91,      # 2026年11月商品标猪销售均价（元/kg）
        "avg_price_2026_10": 9.56,      # 2026年10月商品标猪销售均价（元/kg）
        "avg_price_label": "商品标猪销售均价",
        "cost_mid_cny_kg": 12.75,       # 未按月披露精确值；此前季度及券商测算约12.5-13.0元/kg区间中枢
        "cost_ref": "约12.5-13.0元/kg（季度区间，未按月披露精确值）",
        "cost_2027_cons": 12.75,        # 预计2027完全成本（保守情景：维持2026年区间中枢，元/kg）
        "cost_2027_cons_note": "保守情景：不给额外降本假设，维持2026年12.5-13.0元/kg区间中枢12.75元/kg",
        "cost_2027_est": 12.20,         # 预计2027完全成本（中性情景，元/kg）
        "cost_2027_est_note": "公司推进九大降本专项、基因组育种及AI智慧养殖，由12.5-13.0元/kg区间向12元/kg梯队稳步压降（中性情景参考12.2元/kg）",
        "cost_2027_design": 11.80,      # 预计2027完全成本（上限情景，元/kg）
        "cost_2027_design_note": "800万头设计产能满负荷释放显著摊薄固定资产折旧，叠加九大降本专项突破12.0元/kg关口至11.8元/kg",
        "cap_2027_design": 800.0,       # 2027上限出栏/设计产能上限（万头）
        "cap_2027_design_note": "中粮集团及公司公开披露全国近200个高标准生态养殖基地，整体生猪养殖设计产能近800万头",
        "cap_2027_est": 640.0,          # 2027中性预计出栏（万头）
        "cap_2027_est_note": "2025全年603万头、2026年化618万头，中性情景按约80%稳健产能利用率推演2027温和增长至约640万头",
        "non_hog_val_yi": 12.0,         # SOTP非猪业务合理估值扣减（亿元）
        "hog_rev_ratio_pct": 56.00,     # 26H1生猪养殖分部42亿+内部屠宰生猪部分估算权重（剔除肉类进口11亿、肉制品4亿及外销饲料）
        "non_hog_note": "拥有独立盈利的肉类进口分部(26H1营收11亿)+万威客肉制品(26H1营收4亿)+品牌生鲜猪肉(26H1首度盈利0.24亿)+规模化饲料板块(26H1营收33亿含内销)；结合港股低估值环境，SOTP保守扣减12.0亿元",
        "purity_note": "生猪养殖+生鲜品牌肉+肉类进口业务（11月生鲜肉销量3.81万吨）",
        "sales_source": "中粮家佳康《2025年12月/2026年7-11月运营快报》《2026年中期业绩》及集团官网产能披露（港交所披露易，口径为商品标猪）",
        "weight_samples_3m": [],
        "weight_ref_kg": 120.0,
        "weight_note": "月度运营快报仅披露商品标猪出栏量与均价、未披露月度收入，无法直接公式反推；按「商品标猪」常态参考 120.0 kg（可在表内自定微调）",
    },
    "DONGRUI": {
        "vol_2025_full": 147.74,        # 2025年全年累计生猪销量
        "vol_2025_12": 13.28,           # 2025年12月生猪销量
        "vol_2026_1_11": 154.22,        # 2026年1-11月累计生猪销量（11月16.25万头）
        "avg_price_2026_11": 10.96,     # 2026年11月商品猪销售均价（元/kg）
        "avg_price_2026_10": 11.67,     # 2026年10月商品猪销售均价（元/kg）
        "avg_price_label": "商品猪销售均价",
        "cost_mid_cny_kg": 13.80,       # 2026年下半年完全成本中枢（元/kg）
        "cost_ref": "约13.8元/kg（2026年下半年，年底目标<14元/kg）",
        "cost_2027_cons": 13.80,        # 预计2027完全成本（保守情景：维持2026下半年现状，元/kg）
        "cost_2027_cons_note": "保守情景：不给额外降本假设，维持2026年下半年约13.80元/kg完全成本现状",
        "cost_2027_est": 12.50,         # 预计2027完全成本（中性情景，元/kg）
        "cost_2027_est_note": "公司在投资者关系活动及“311工程”降本规划中明确提出下阶段完全成本目标稳步压降至12.5元/kg以下（作为中性情景）",
        "cost_2027_design": 12.00,      # 预计2027完全成本（上限情景，元/kg）
        "cost_2027_design_note": "自养200万+代养50万合计250万头满产摊薄高固定折旧，兑现“311工程”压降至12.5元/kg以下深水区（12.0元/kg）",
        "cap_2027_design": 250.0,       # 2027上限出栏/设计产能上限（万头）
        "cap_2027_design_note": "公司披露已建成自养产能200万头 + 机构调研纪要披露的“公司+家庭农场”2027年代养目标50万头，合计潜在产能250万头",
        "cap_2027_est": 210.0,          # 2027中性预计出栏（万头）
        "cap_2027_est_note": "2026年化168万头、11月单月提速至16.25万头，结合自养产能爬坡与代养逐步放量，中性情景按设计上限约84%兑现率测算",
        "non_hog_val_yi": 1.0,          # SOTP非猪业务合理估值扣减（亿元）
        "hog_rev_ratio_pct": 96.33,     # 2025年报生猪营收占比96.33%（26H1为95.31%）
        "non_hog_note": "生猪纯度最高（2025年生猪占比96.33%、26H1占比95.31%）；仅含极少量对外饲料(26H1营收0.28亿)与屠宰肉食(0.18亿)，合计SOTP扣减1.0亿元",
        "purity_note": "高纯度供港+大湾区生猪养殖企业（11月均价10.96元/kg高于全国）",
        "sales_source": "东瑞股份《2025年12月/2026年9-11月生猪销售简报》及机构调研纪要（巨潮资讯网/深交所公告）",
        "weight_samples_3m": [
            {"month": "2026-09", "vol_wan": 12.11, "rev_yi": 1.77, "price": 11.94},
            {"month": "2026-10", "vol_wan": 12.77, "rev_yi": 1.88, "price": 11.67},
            {"month": "2026-11", "vol_wan": 16.25, "rev_yi": 2.09, "price": 10.96},
        ],
        "weight_ref_kg": 121.6,
        "weight_note": "按公告生猪总销量与总收入推算，9–11月均重 122.4 / 126.2 / 117.3 kg，近3月销量加权均值 121.6 kg（若含少量仔猪则纯商品猪略高）",
    },
    "TANGRENSHEN": {
        "vol_2025_full": 533.25,        # 2025年全年累计生猪销量（商品猪507.52万头+仔猪25.73万头）
        "vol_2025_12": 49.46,           # 2025年12月生猪销量（商品猪45.74万头+仔猪3.72万头）
        "vol_2026_1_11": 516.88,        # 2026年1-11月累计生猪销量（商品猪340.39万头+仔猪176.49万头；11月57.75万头）
        "avg_price_2026_11": None,      # 官方月度简报仅披露销量(57.75万头)与销售收入(4.43亿元)，未披露公斤均价
        "avg_price_2026_10": None,      # 10月销量49.95万头、收入4.15亿元
        "avg_price_label": "月报未披露公斤均价（11月销量57.75万头/收入4.43亿元，其中仔猪23.98万头占41.5%）",
        "cost_mid_cny_kg": 12.80,       # 2025Q3公司+农户完全成本约13.3元/kg，2026自有仔猪自给率提升、目标约12.6元/kg，现状中枢参考12.8元/kg
        "cost_ref": "约12.6-13.0元/kg（2026目标约12.6，25Q3约13.3）",
        "cost_2027_cons": 12.80,        # 保守情景：维持2026现状约12.80元/kg
        "cost_2027_cons_note": "保守情景：不给额外降本假设，维持2026年约12.80元/kg完全成本现状",
        "cost_2027_est": 12.40,         # 中性情景：兑现并略优于公司12.6元/kg目标
        "cost_2027_est_note": "2026年自有仔猪基本自给、母猪PSY约30，中性情景兑现并略优于公司12.6元/kg目标至12.40元/kg",
        "cost_2027_design": 12.00,      # 上限情景：满产摊薄折旧+100%自有仔猪育肥
        "cost_2027_design_note": "650万头满产摊薄固定折旧与期间费用，叠加自有仔猪全育肥压降至12.00元/kg",
        "cap_2027_design": 650.0,       # 2027上限出栏（湖南/广东/广西/海南产能全开）
        "cap_2027_design_note": "母猪产能利用率90%+、PSY约30，中长期规划1,000万头，2027满产上限按650万头测算",
        "cap_2027_est": 580.0,          # 2027中性预计出栏（2026年化564万头温和增长并提升肥猪占比）
        "cap_2027_est_note": "2026年化出栏564万头（含仔猪占比34%），中性情景随猪价修复温和增至580万头并提高肥猪出栏比重",
        "non_hog_val_yi": 25.0,         # SOTP非猪业务估值扣减：饲料(25年营收145亿/毛利9.95亿)+肉品(营收13.7亿/毛利0.89亿)+动保，保守扣减25亿
        "hog_rev_ratio_pct": 34.25,     # 2025年报生猪家禽营收82.94亿÷总营收242.15亿=34.25%（26H1为24.93%）
        "non_hog_note": "拥有规模庞大的饲料主业（2025年营收145.33亿、毛利9.95亿；26H1营收75.09亿、毛利4.55亿）+肉类产品（2025年毛利0.89亿、26H1毛利0.59亿）+动保；按饲料+肉品独立盈利能力保守SOTP扣减25.0亿元（占总市值约43.5%）",
        "purity_note": "饲料+生猪养殖+肉品一体化（2026年1-11月出栏中仔猪占34.1%，头均市值需结合仔猪占比与高负债综合评估）",
        "sales_source": "唐人神《2025年12月/2026年9-11月生猪销售简报》及《2026年三季报》（巨潮资讯网/深交所公告）",
        "weight_samples_3m": [],
        "weight_ref_kg": 120.0,
        "weight_note": "月报未披露公斤均价且11月含23.98万头仔猪（占41.5%，综合头均收入767元/头），无法直接反推；2027默认按纯肥猪参考 120.0 kg，若按含仔猪综合口径测算可开「表内自定」下调",
    },
    "NEWHOPE": {
        "vol_2025_full": 1379.02,       # 2025年年报披露肥猪/商品猪销量1379.02万头（另售仔猪375.52万头，合计1754.55万头；为与2026商品猪口径一致采用商品猪口径）
        "vol_2025_12": 142.18,          # 2025年12月总销量180.89万头，按2025全年商品猪占比78.6%折算商品猪约142.18万头
        "vol_2026_1_11": 1315.87,       # 2026年1-11月累计商品猪销量1315.87万头（11月商品猪119.40万头、10月128.69万头）
        "avg_price_2026_11": 8.89,      # 2026年11月商品猪销售均价（元/kg，环比-6.81%）
        "avg_price_2026_10": 9.54,      # 2026年10月商品猪销售均价（元/kg）
        "avg_price_label": "商品猪销售均价",
        "cost_mid_cny_kg": 12.10,       # 2026H1运营场线平均完全成本约12.09元/kg（10月现金成本10.6元/kg，优秀纵队11.6-11.7元/kg）
        "cost_ref": "约12.1元/kg（26H1运营场线12.09，10月现金成本10.6）",
        "cost_2027_cons": 12.10,        # 保守情景：维持2026运营场线完全成本约12.10元/kg
        "cost_2027_cons_note": "保守情景：不给额外降本假设，维持2026年运营场线约12.10元/kg完全成本现状",
        "cost_2027_est": 11.60,         # 中性情景：随低效场线关停向2026下半年优秀纵队11.6-11.7元/kg靠拢
        "cost_2027_est_note": "2026年下半年部分优秀纵队已降至11.6-11.7元/kg，中性情景按全线向11.60元/kg靠拢测算",
        "cost_2027_design": 11.20,      # 上限情景：满产摊薄折旧+持续降本至11.20元/kg
        "cost_2027_design_note": "1,600万头产能释放摊薄固定及闲置折旧，叠加料肉比优化压降至11.20元/kg",
        "cap_2027_design": 1600.0,      # 2027上限出栏（已建成栏舍满产释放上限）
        "cap_2027_design_note": "2025年总出栏曾达1,755万头，按现有高标准场线满产利用率测算商品猪上限约1,600万头",
        "cap_2027_est": 1350.0,         # 2027中性出栏（公司明确2027能繁与出栏较2026进一步主动调减）
        "cap_2027_est_note": "公司公开表态2027年能繁母猪与生猪出栏较2026年（年化1,435万头）进一步主动调减、重质轻量，中性按1,350万头测算",
        "non_hog_val_yi": 160.0,        # SOTP非猪估值：国内第一大饲料主业(25年营收760亿/毛利38.8亿；26H1毛利21.7亿)+民生银行等长股投(账面318亿)，保守扣减160亿
        "hog_rev_ratio_pct": 26.70,     # 2025年报猪产业营收285.29亿÷总营收1068.57亿=26.70%（26H1为23.28%）
        "non_hog_note": "国内第一大饲料企业（2025年饲料营收760.19亿、毛利38.77亿；26H1毛利21.69亿）+长期股权投资账面318.02亿（主要为民生银行等）；保守按SOTP扣减非猪业务股权估值160.0亿元（占总市值约45.3%），可在顶部自由微调",
        "purity_note": "饲料龙头+生猪养殖+民生银行参股（26Q3净有息负债481.5亿，头均EV显著高于头均市值）",
        "sales_source": "新希望《2025年年报》《2025年12月/2026年9-11月生猪销售情况简报》及《2026年三季报》（巨潮资讯网/深交所公告，2026年采用商品猪口径）",
        "weight_samples_3m": [
            {"month": "2026-09", "vol_wan": 113.97, "rev_yi": 13.82, "price": 10.34},
            {"month": "2026-10", "vol_wan": 128.69, "rev_yi": 14.81, "price": 9.54},
            {"month": "2026-11", "vol_wan": 119.40, "rev_yi": 12.88, "price": 8.89},
        ],
        "weight_ref_kg": 119.8,
        "weight_note": "纯商品猪口径（不含另售仔猪与种猪），9–11月反推均重 117.3 / 120.6 / 121.3 kg，近3月销量加权均值 119.8 kg（高度贴近 120 kg 标猪）",
    },
}


def compute_weight_metrics(sales: dict) -> dict:
    """根据9-11月官方月度销售简报反推各月头均销售重量与近3月销量加权平滑均重"""
    samples = sales.get("weight_samples_3m") or []
    detail = []
    tot_kg_wan = 0.0
    tot_vol_wan = 0.0
    w_nov = None
    for s in samples:
        vol = float(s["vol_wan"])
        rev = float(s["rev_yi"])
        price = float(s["price"])
        rev_per_head = rev * 10000.0 / vol
        w_kg = rev_per_head / price
        detail.append({
            "month": s["month"],
            "vol_wan": vol,
            "rev_yi": rev,
            "price": price,
            "rev_per_head": round(rev_per_head, 0),
            "weight_kg": round(w_kg, 1),
        })
        tot_kg_wan += w_kg * vol
        tot_vol_wan += vol
        if s["month"] == "2026-11":
            w_nov = round(w_kg, 1)
    w_3m = round(tot_kg_wan / tot_vol_wan, 1) if tot_vol_wan > 0 else None
    w_default = w_3m if w_3m is not None else float(sales.get("weight_ref_kg", 120.0))
    return {
        "weight_samples_detail": detail,
        "weight_2026_11_kg": w_nov,
        "weight_3m_avg_kg": w_3m,
        "weight_2027_default_kg": round(w_default, 1),
        "weight_inferred": w_3m is not None,
    }


def main():
    use_local = "--local" in sys.argv
    existing_snap_path = os.path.join(OUT_DIR, "raw_snapshot.json")
    prev = None
    if os.path.exists(existing_snap_path):
        try:
            with open(existing_snap_path, "r", encoding="utf-8") as fh:
                prev = json.load(fh)
        except Exception:
            prev = None

    if use_local and prev:
        run_time = datetime.datetime.now(TZ_CN).strftime("%Y-%m-%d %H:%M:%S")
        fx = prev["fx"]
        quotes = prev["quotes"]
        quote_url = prev["quote_url"]
        bs_map = prev["balance_sheets"]
        seg_map = prev["segments"]
    else:
        run_time = datetime.datetime.now(TZ_CN).strftime("%Y-%m-%d %H:%M:%S")
        fx = get_fx_rate()
        quotes, quote_url = get_quotes()

        def safe_fetch(fn, arg, cache_bucket, key):
            time.sleep(0.25)
            try:
                return fn(arg) if arg is not None else fn()
            except Exception:
                if prev and prev.get(cache_bucket, {}).get(key):
                    return prev[cache_bucket][key]
                raise

        bs_map = {
            "MUYUAN": safe_fetch(get_a_balance_sheet, "SZ002714", "balance_sheets", "MUYUAN"),
            "JUXING": safe_fetch(get_a_balance_sheet, "SH603477", "balance_sheets", "JUXING"),
            "COFCO": safe_fetch(get_hk_01610_balance_sheet, None, "balance_sheets", "COFCO"),
            "DONGRUI": safe_fetch(get_a_balance_sheet, "SZ001201", "balance_sheets", "DONGRUI"),
            "TANGRENSHEN": safe_fetch(get_a_balance_sheet, "SZ002567", "balance_sheets", "TANGRENSHEN"),
            "NEWHOPE": safe_fetch(get_a_balance_sheet, "SZ000876", "balance_sheets", "NEWHOPE"),
        }

        seg_map = {
            "MUYUAN": safe_fetch(get_a_segments, "SZ002714", "segments", "MUYUAN"),
            "JUXING": safe_fetch(get_a_segments, "SH603477", "segments", "JUXING"),
            "COFCO": get_cofco_segments(),
            "DONGRUI": safe_fetch(get_a_segments, "SZ001201", "segments", "DONGRUI"),
            "TANGRENSHEN": safe_fetch(get_a_segments, "SZ002567", "segments", "TANGRENSHEN"),
            "NEWHOPE": safe_fetch(get_a_segments, "SZ000876", "segments", "NEWHOPE"),
        }

    hkd_to_cny = fx["rate_used"]
    muyuan_a_cap_yi = quotes["002714.SZ"]["mkt_cap_orig"] / 1e8

    # 构建计算列表：A/H 分别计算，并附牧原 A+H 合并真实总市值参考行
    entities = [
        ("002714.SZ", "牧原股份(A股)", "MUYUAN", "A股单市场口径(A股价×总股本)"),
        ("02714.HK", "牧原股份(H股)", "MUYUAN", "H股单市场口径(H股价×汇率×总股本)"),
        ("MUYUAN_AH", "牧原股份(A+H合并参考)", "MUYUAN", "真实合并市值(A股股本×A股价+H股股本×H股价×汇率)"),
        ("603477.SH", "巨星农牧(A股)", "JUXING", "A股单市场口径"),
        ("01610.HK", "中粮家佳康(H股)", "COFCO", "H股单市场口径(港币折人民币)"),
        ("001201.SZ", "东瑞股份(A股)", "DONGRUI", "A股单市场口径"),
        ("002567.SZ", "唐人神(A股)", "TANGRENSHEN", "A股单市场口径"),
        ("000876.SZ", "新希望(A股)", "NEWHOPE", "A股单市场口径"),
    ]

    results = []
    for key, label, comp_key, basis_note in entities:
        sales = SALES_DATA[comp_key]
        wt_info = compute_weight_metrics(sales)
        bs = bs_map[comp_key]
        vol_2025 = sales["vol_2025_full"]
        vol_ttm = round(sales["vol_2025_12"] + sales["vol_2026_1_11"], 2)
        vol_2026_ann = round(sales["vol_2026_1_11"] / 11.0 * 12.0, 2)
        cap_2027_cons = vol_2026_ann
        cap_2027_design = sales["cap_2027_design"]
        cap_2027_est = sales["cap_2027_est"]

        p11 = sales["avg_price_2026_11"]
        p10 = sales["avg_price_2026_10"]
        p_mom = round((p11 - p10) / p10 * 100.0, 2) if (p11 is not None and p10) else None
        cost_mid = sales["cost_mid_cny_kg"]
        spread_11 = round(p11 - cost_mid, 2) if (p11 is not None and cost_mid is not None) else None

        if key == "MUYUAN_AH":
            qa = quotes["002714.SZ"]
            qh = quotes["02714.HK"]
            # H股股本采用港交所披露的H股流通股本(f39)，A股股本 = A股口径总股本 - H股股本
            h_shares = qh["float_shares"]
            a_shares = qa["total_shares"] - h_shares
            mkt_cap_cny = a_shares * qa["price"] + h_shares * qh["price"] * hkd_to_cny
            price_str = f"A:{qa['price']:.2f}CNY / H:{qh['price']:.2f}HKD"
            mkt_cap_orig_str = f"{mkt_cap_cny/1e8:.2f}亿CNY"
            quote_time = qa["quote_time"]
            market = "A+H合并"
            code_display = "002714.SZ+02714.HK"
        else:
            q = quotes[key]
            mkt_cap_cny = q["mkt_cap_orig"] * hkd_to_cny if q["currency"] == "HKD" else q["mkt_cap_orig"]
            price_str = f"{q['price']:.3f} {q['currency']}" if q["price"] < 5 else f"{q['price']:.2f} {q['currency']}"
            mkt_cap_orig_str = f"{q['mkt_cap_orig']/1e8:.2f}亿{q['currency']}"
            quote_time = q["quote_time"]
            market = q["market"]
            code_display = q["code"]

        mkt_cap_yi = mkt_cap_cny / 1e8
        cash_yi = bs["cash_cny"] / 1e8
        debt_yi = bs["interest_debt_cny"] / 1e8
        net_debt_yi = bs["net_debt_cny"] / 1e8
        total_ev_yi = mkt_cap_yi + net_debt_yi

        # 生猪养殖业务对应市值（默认按SOTP扣除非生猪业务估值；牧原H股与A+H合并按相对A股市值比例等比折算扣减额）
        base_non_hog = float(sales["non_hog_val_yi"])
        if comp_key == "MUYUAN" and muyuan_a_cap_yi > 0:
            non_hog_deduct_yi = round(base_non_hog * (mkt_cap_yi / muyuan_a_cap_yi), 2)
        else:
            non_hog_deduct_yi = round(base_non_hog, 2)
        hog_mkt_cap_yi = max(mkt_cap_yi - non_hog_deduct_yi, 0.1)
        hog_cap_ratio_pct = (hog_mkt_cap_yi / mkt_cap_yi * 100.0) if mkt_cap_yi else 100.0
        # 生猪业务对应EV = 生猪养殖对应市值 + 净有息负债（有息负债主要对应重资产养殖产能建设）
        hog_ev_yi = hog_mkt_cap_yi + net_debt_yi

        # 头均市值/EV（元/头）统一采用“生猪养殖业务对应市值 / 生猪业务对应EV”计算
        per_head_mc_2025 = hog_mkt_cap_yi / vol_2025 * 10000.0
        per_head_mc_ttm = hog_mkt_cap_yi / vol_ttm * 10000.0
        per_head_mc_2026ann = hog_mkt_cap_yi / vol_2026_ann * 10000.0
        per_head_mc_2027_design = hog_mkt_cap_yi / cap_2027_design * 10000.0
        per_head_mc_2027_est = hog_mkt_cap_yi / cap_2027_est * 10000.0

        per_head_ev_2025 = hog_ev_yi / vol_2025 * 10000.0
        per_head_ev_ttm = hog_ev_yi / vol_ttm * 10000.0
        per_head_ev_2026ann = hog_ev_yi / vol_2026_ann * 10000.0
        per_head_ev_2027_design = hog_ev_yi / cap_2027_design * 10000.0
        per_head_ev_2027_est = hog_ev_yi / cap_2027_est * 10000.0

        results.append({
            "公司键": comp_key,
            "代码": code_display,
            "简称": label,
            "市场": market,
            "最新价": price_str,
            "原币总市值": mkt_cap_orig_str,
            "折合人民币总市值(亿元)": round(mkt_cap_yi, 2),
            "非猪业务扣减估值(亿元)": non_hog_deduct_yi,
            "生猪业务对应市值(亿元)": round(hog_mkt_cap_yi, 2),
            "生猪市值占比(%)": round(hog_cap_ratio_pct, 2),
            "生猪营收占比参考(%)": sales["hog_rev_ratio_pct"],
            "货币资金(亿元)": round(cash_yi, 2),
            "有息负债(亿元)": round(debt_yi, 2),
            "净有息负债(亿元)": round(net_debt_yi, 2),
            "资产负债率(%)": round(bs["debt_ratio_pct"], 2),
            "总企业价值EV(亿元)": round(total_ev_yi, 2),
            "企业价值EV(亿元)": round(hog_ev_yi, 2),
            "非猪业务剥离依据": sales["non_hog_note"],
            "2026年11月销售均价(元/kg)": p11,
            "2026年10月销售均价(元/kg)": p10,
            "11月均价环比(%)": p_mom,
            "均价口径": sales["avg_price_label"],
            "11月公斤价差_均价减成本(元/kg)": spread_11,
            "11月推算均重(kg/头)": wt_info["weight_2026_11_kg"],
            "近3月平滑均重(kg/头)": wt_info["weight_3m_avg_kg"],
            "2027默认均重(kg/头)": wt_info["weight_2027_default_kg"],
            "均重口径说明": sales["weight_note"],
            "2025全年出栏(万头)": vol_2025,
            "2026年1-11月出栏(万头)": sales["vol_2026_1_11"],
            "TTM滚动12月出栏(万头)": vol_ttm,
            "2026年化出栏(万头)": vol_2026_ann,
            "2027设计产能上限(万头)": cap_2027_design,
            "2027E中性出栏(万头)": cap_2027_est,
            "2027E保守出栏_2026年化(万头)": cap_2027_cons,
            "头均市值_TTM(元/头)": round(per_head_mc_ttm, 0),
            "头均市值_2026年化(元/头)": round(per_head_mc_2026ann, 0),
            "头均市值_2025全年(元/头)": round(per_head_mc_2025, 0),
            "头均市值_2027设计(元/头)": round(per_head_mc_2027_design, 0),
            "头均市值_2027E保守(元/头)": round(per_head_mc_2027_est, 0),
            "头均EV_TTM(元/头)": round(per_head_ev_ttm, 0),
            "头均EV_2026年化(元/头)": round(per_head_ev_2026ann, 0),
            "头均EV_2025全年(元/头)": round(per_head_ev_2025, 0),
            "头均EV_2027设计(元/头)": round(per_head_ev_2027_design, 0),
            "头均EV_2027E保守(元/头)": round(per_head_ev_2027_est, 0),
            "参考完全成本": sales["cost_ref"],
            "当前完全成本中枢(元/kg)": cost_mid,
            "预计2027完全成本_保守(元/kg)": sales["cost_2027_cons"],
            "预计2027完全成本(元/kg)": sales["cost_2027_est"],
            "预计2027完全成本_设计上限(元/kg)": sales["cost_2027_design"],
            "预计2027成本依据_保守": sales["cost_2027_cons_note"],
            "预计2027成本依据": sales["cost_2027_est_note"],
            "预计2027成本依据_设计上限": sales["cost_2027_design_note"],
            "业务纯度说明": sales["purity_note"],
            "市值口径说明": basis_note,
            "2027设计产能依据": sales["cap_2027_design_note"],
            "2027E保守出栏依据": sales["cap_2027_est_note"],
            "行情更新时间": quote_time,
            "财报截止日": bs["report_date"],
            "出栏量来源": sales["sales_source"],
            "财报API溯源": bs["source_url"],
        })

    # 为 sales_data 补充动态计算的 2026年化出栏 与 近3月反推均重明细
    sales_data_out = {}
    for ck, sv in SALES_DATA.items():
        s_copy = dict(sv)
        s_copy["cap_2027_cons"] = round(sv["vol_2026_1_11"] / 11.0 * 12.0, 2)
        s_copy["cap_2027_cons_note"] = f"保守情景直接采用 2026年化出栏（{s_copy['cap_2027_cons']} 万头，即 2026年1-11月 ÷ 11 × 12），不给额外扩产假设"
        s_copy.update(compute_weight_metrics(sv))
        sales_data_out[ck] = s_copy

    snapshot_payload = {
        "run_time": run_time,
        "fx": fx,
        "quote_url": quote_url,
        "quotes": quotes,
        "balance_sheets": bs_map,
        "segments": seg_map,
        "sales_data": sales_data_out,
        "scenario_2027_presets": {
            "conservative": {
                "label": "保守",
                "hog_price_cny_kg": 13.0,
                "note": "弱复苏底线：2026年化出栏（无额外扩产）+ 维持2026现状成本（11.40 / 11.95 / 12.75 / 13.80）+ 行业基准卖价 13.0 元/kg",
            },
            "neutral": {
                "label": "中性",
                "hog_price_cny_kg": 14.0,
                "note": "温和复苏基准：中性预计出栏（7800 / 420 / 640 / 210）+ 稳健降本（11.00 / 11.50 / 12.20 / 12.50）+ 行业基准卖价 14.0 元/kg",
            },
            "design": {
                "label": "上限",
                "hog_price_cny_kg": 16.0,
                "note": "周期景气满产弹性：设计产能上限（8100 / 500 / 800 / 250）+ 满产最优成本（10.50 / 11.00 / 11.80 / 12.00）+ 行业基准卖价 16.0 元/kg",
            },
        },
        "calculated_results": results,
    }

    def atomic_write(target_path: str, content: str, encoding: str = "utf-8") -> None:
        tmp_path = target_path + ".tmp"
        with open(tmp_path, "w", encoding=encoding, newline="") as fh:
            fh.write(content)
        os.replace(tmp_path, target_path)

    # 1. 导出 CSV (UTF-8-SIG 便于 Excel 直接打开)
    csv_path = os.path.join(OUT_DIR, "hog_valuation_data.csv")
    csv_tmp = csv_path + ".tmp"
    with open(csv_tmp, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        writer.writeheader()
        writer.writerows(results)
    os.replace(csv_tmp, csv_path)

    # 2. 导出原始快照 JSON（完全可溯源审计，供线上网页 fetch）
    snapshot_path = os.path.join(OUT_DIR, "raw_snapshot.json")
    snapshot_json = json.dumps(snapshot_payload, ensure_ascii=False, indent=2)
    atomic_write(snapshot_path, snapshot_json, encoding="utf-8")

    # 3. 导出前端直读脚本 data.js（支持本地 file:// 双击 index.html 零跨域直接打开）
    data_js_path = os.path.join(OUT_DIR, "data.js")
    atomic_write(
        data_js_path,
        "// Auto-generated by fetch_hog_valuation.py\nwindow.__HOG_SNAPSHOT__ = " + snapshot_json + ";\n",
        encoding="utf-8",
    )

    # 打印控制台汇总表
    print(f"拉取时间: {run_time} | 汇率({fx['rate_used_label']}): 1 HKD = {hkd_to_cny:.4f} CNY (Spot参考: {fx['rate_spot_ref']:.4f})")
    print("-" * 130)
    header = f"{'简称':<18} {'总市值(亿)':>10} {'净负债(亿)':>10} {'EV(亿)':>10} {'TTM出栏(万)':>11} {'26年化(万)':>10} {'头均市值TTM':>11} {'头均EV_TTM':>11} {'头均EV_26年化':>12}"
    print(header)
    print("-" * 130)
    for r in results:
        print(
            f"{r['简称']:<18} "
            f"{r['折合人民币总市值(亿元)']:>10.2f} "
            f"{r['净有息负债(亿元)']:>10.2f} "
            f"{r['企业价值EV(亿元)']:>10.2f} "
            f"{r['TTM滚动12月出栏(万头)']:>11.2f} "
            f"{r['2026年化出栏(万头)']:>10.2f} "
            f"{r['头均市值_TTM(元/头)']:>11.0f} "
            f"{r['头均EV_TTM(元/头)']:>11.0f} "
            f"{r['头均EV_2026年化(元/头)']:>12.0f}"
        )
    print("-" * 130)
    print("已生成文件:")
    print("  CSV:", csv_path)
    print("  JSON快照:", snapshot_path)
    print("  前端数据:", data_js_path)


if __name__ == "__main__":
    main()
