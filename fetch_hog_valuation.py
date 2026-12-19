# -*- coding: utf-8 -*-
"""
A股与H股生猪养殖企业头均市值 & 头均EV 自动化拉取与可溯源计算脚本
标的：牧原股份(A/H+合并)、温氏股份(A)、德康农牧(H)、巨星农牧(A)、神农集团(A)、京基智农(A)、金新农(A)、中粮家佳康(H)、东瑞股份(A)、唐人神(A)、新希望(A)、天邦食品(A)、万洲国际(H)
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
    secids = "0.002714,116.02714,0.300498,116.02419,1.603477,1.605296,0.000048,0.002548,116.01610,0.001201,0.002567,0.000876,0.002124,116.00288"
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


def get_hk_balance_sheet(secucode: str, currency_note: str) -> dict:
    """拉取港股资产负债表（东方财富 RPT_HKF10_FN_BALANCE_PC 已统一折算为人民币元）"""
    url = (
        "https://datacenter.eastmoney.com/securities/api/data/v1/get"
        "?reportName=RPT_HKF10_FN_BALANCE_PC&columns=ALL"
        f"&filter=(SECUCODE%3D%22{secucode}%22)&pageNumber=1&pageSize=140"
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
        "currency": currency_note,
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


def get_dekon_segments() -> dict:
    """德康农牧 2026 年中期业绩公告披露的分部营收结构（单位：亿元人民币）"""
    return {
        "latest_period": "2026-06-30",
        "periods": {
            "2026-06-30": [
                {"item": "生猪板块", "revenue_yi": 78.29, "ratio_pct": 77.60, "profit_yi": None, "gross_margin_pct": None},
                {"item": "家禽板块（黄羽肉鸡等）", "revenue_yi": 12.75, "ratio_pct": 12.64, "profit_yi": None, "gross_margin_pct": None},
                {"item": "辅助产品（屠宰生鲜等）", "revenue_yi": 9.85, "ratio_pct": 9.76, "profit_yi": None, "gross_margin_pct": None},
            ]
        },
        "source_url": "https://www.hkexnews.hk/（德康农牧《2026年中期业绩公告》，合并总营收100.89亿元人民币）",
    }


def get_whgroup_segments() -> dict:
    """万洲国际 2025 年年报披露的分部营收与经营利润（原币为美元，按约7.0折算亿元人民币参考）"""
    return {
        "latest_period": "2025-12-31",
        "periods": {
            "2025-12-31": [
                {"item": "肉制品分部（双汇+史密斯菲尔德，占经营利润82%+）", "revenue_yi": 992.46, "ratio_pct": 50.59, "profit_yi": 149.94, "gross_margin_pct": None},
                {"item": "猪肉分部（含屠宰生鲜肉+自养生猪养殖）", "revenue_yi": 796.81, "ratio_pct": 40.62, "profit_yi": 40.46, "gross_margin_pct": None},
                {"item": "其他业务（禽类、包装材料、物流等）", "revenue_yi": 172.55, "ratio_pct": 8.79, "profit_yi": None, "gross_margin_pct": None},
            ]
        },
        "source_url": "https://www.hkexnews.hk/（万洲国际《2025年全年业绩公告》，原币总收入280.26亿美元、经营利润26.12亿美元，表中按7.0汇率折人民币参考）",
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


# 国家统计局《流通领域重要生产资料市场价格变动情况》— 生猪（外三元）2026年1-11月各月旬度均值（元/kg）
# 数据来源：国家统计局官网 https://www.stats.gov.cn/sj/zxfb/ （共31旬，2月中旬春节/10月上旬国庆例行停报）
NATIONAL_HOG_PRICE_2026 = {
    "source": "国家统计局《流通领域重要生产资料市场价格变动情况》生猪（外三元）2026年1–11月各月旬度均值",
    "source_url": "https://www.stats.gov.cn/sj/zxfb/",
    "monthly_cny_kg": {
        "2026-01": 12.700,  # 上12.5 / 中12.9 / 下12.7
        "2026-02": 11.400,  # 上12.0 / 下10.8
        "2026-03": 10.000,  # 上10.4 / 中10.1 / 下9.5
        "2026-04": 9.300,   # 上9.1 / 中9.0 / 下9.8
        "2026-05": 9.567,   # 上9.6 / 中9.5 / 下9.6
        "2026-06": 9.533,   # 上9.5 / 中9.5 / 下9.6
        "2026-07": 10.767,  # 上10.9 / 中11.0 / 下10.4
        "2026-08": 10.767,  # 上10.4 / 中11.0 / 下10.9
        "2026-09": 10.667,  # 上11.0 / 中10.7 / 下10.3
        "2026-10": 9.550,   # 中9.8 / 下9.3
        "2026-11": 9.233,   # 上8.7 / 中9.0 / 下10.0
    },
}

# 经官方月度生猪销售简报/运营快报及定期报告溯源核对的出栏、均价与2027预计产能数据（出栏/产能单位：万头；均价/成本单位：元/kg）
SALES_DATA = {
    "MUYUAN": {
        "vol_2025_full": 7798.10,       # 2025年全年商品猪销量（含向牧原肉食内部销售）
        "vol_2025_12": 698.00,          # 2025年12月商品猪销量
        "vol_2026_1_11": 7063.20,       # 2026年1-11月累计商品猪销量（11月598.9万头）
        "avg_price_2026_11": 8.93,      # 2026年11月商品猪销售均价（元/kg）
        "avg_price_2026_10": 9.64,      # 2026年10月商品猪销售均价（元/kg）
        "monthly_prices_2026": {
            "2026-01": 12.57, "2026-02": 11.59, "2026-03": 9.91, "2026-04": 9.45,
            "2026-05": 9.80, "2026-06": 9.69, "2026-07": 10.64, "2026-08": 10.30,
            "2026-09": 10.36, "2026-10": 9.64, "2026-11": 8.93,
        },
        "avg_price_label": "商品猪销售均价",
        "cost_mid_cny_kg": 11.40,       # 2026年11月完全成本中枢（元/kg）
        "cost_ref": "约11.4元/kg（2026年11月）",
        "real_cost_cny_kg": 11.70,      # 26Q3单季财报归母净利润倒推全成本（Q3资产减值为0、含全部四费0.82元/kg，1-9月11.65/11.69）
        "real_cost_period": "26Q3",
        "real_cost_note": "26Q3单季净利润-32.50亿（资产减值为0、四费仅0.82元/kg）÷ 商品猪总重25.57亿kg，叠加均价10.43元/kg还原得11.70元/kg（1-9月11.65/11.69），与宣传口径几乎严丝合缝",
        "cash_cost_cny_kg": 10.17,      # 26Q3财报现金成本 = 11.70 - 单kg折旧摊销1.53（26H1现金流量表折旧摊销81.60亿→单季40.80亿×96%猪业权重÷25.57亿kg）
        "dep_amort_cny_kg": 1.53,
        "cash_cost_note": "26H1现金流量表折旧与摊销合计81.60亿（季均40.80亿×96%猪业权重÷26Q3总重25.57亿kg = 1.53元/kg），扣减后26Q3财报现金成本10.17元/kg（与公司披露“约10元/kg”高度吻合）",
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
        "monthly_prices_2026": {
            "2026-01": 12.71, "2026-02": 11.28, "2026-03": 10.10, "2026-04": 9.00,
            "2026-05": 9.37, "2026-06": 8.92, "2026-07": 9.96, "2026-08": 10.98,
            "2026-09": 11.05, "2026-10": 10.11, "2026-11": 9.99,
        },
        "avg_price_label": "商品肥猪销售均价",
        "cost_mid_cny_kg": 11.95,       # 2026年下半年完全成本中枢（9月11.92/目标12.0）
        "cost_ref": "约11.9-12.0元/kg（2026年目标及下半年水平）",
        "real_cost_cny_kg": 12.60,      # 26Q3单季剔除资产减值0.67亿后归母倒推（含减值13.13；1-9月剔减值12.48/含减值13.05）
        "real_cost_period": "26Q3",
        "real_cost_note": "26Q3单季归母-3.13亿，剔除资产减值0.67亿后经营亏损2.46亿 ÷ 肥猪总重1.26亿kg + 均价10.65 = 12.60元/kg（含减值13.13；四费1.45元/kg，含总部/可转债财务费及淘汰母猪损益）",
        "cash_cost_cny_kg": 11.55,      # 26Q3财报现金成本 = 12.60 - 单kg折旧摊销1.05（26H1折旧摊销2.82亿→季均1.41亿×94%÷1.26亿kg）
        "dep_amort_cny_kg": 1.05,
        "cash_cost_note": "26H1折旧与摊销2.82亿（季均1.41亿×94%猪业权重÷26Q3总重1.26亿kg = 1.05元/kg），紧密型公司+农户轻资产模式下折旧偏低，26Q3财报现金成本约11.55元/kg",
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
    "SHENNONG": {
        "vol_2025_full": 263.82,        # 2025年全年商品猪销量263.82万头（全生猪含仔猪307.42万头；为与2026商品猪口径一致采用商品猪口径）
        "vol_2025_12": 28.73,           # 2025年12月商品猪销量28.73万头（总生猪31.41万头）
        "vol_2026_1_11": 320.70,        # 2026年1-11月累计商品猪销量320.70万头（9月24.28、10月42.84、11月17.45万头）
        "avg_price_2026_11": 9.56,      # 2026年11月商品猪销售均价（元/kg，环比-2.75%）
        "avg_price_2026_10": 9.83,      # 2026年10月商品猪销售均价（元/kg）
        "monthly_prices_2026": {
            "2026-01": 12.03, "2026-02": 11.20, "2026-03": 9.82, "2026-04": 8.65,
            "2026-05": 9.12, "2026-06": 9.06, "2026-07": 10.55, "2026-08": 10.62,
            "2026-09": 10.46, "2026-10": 9.83, "2026-11": 9.56,
        },
        "avg_price_label": "商品猪销售均价（含向集团内部屠宰企业销售）",
        "cost_mid_cny_kg": 11.60,       # 2026年9月完全成本约11.6元/kg（业绩说明会/机构调研披露，行业第一梯队）
        "cost_ref": "约11.6元/kg（2026年9月调研，行业第一梯队）",
        "real_cost_cny_kg": 11.95,      # 26Q3单季归母净利润-1.62亿直接倒推（H1大额减值在Q3转销抵消新计提，含四费1.29元/kg）
        "real_cost_period": "26Q3",
        "real_cost_note": "26Q3单季归母-1.62亿（含减值转销净额与四费1.29元/kg）÷ 商品猪总重1.16亿kg + 均价10.55 = 11.95元/kg（较9月宣传11.6高约+0.35元/kg）",
        "cash_cost_cny_kg": 10.89,      # 26Q3财报现金成本 = 11.95 - 单kg折旧摊销1.06（26H1折旧摊销2.67亿→季均1.34亿×92%÷1.16亿kg）
        "dep_amort_cny_kg": 1.06,
        "cash_cost_note": "26H1折旧与摊销2.67亿（季均1.34亿×92%猪业权重÷26Q3总重1.16亿kg = 1.06元/kg），26Q3财报现金成本约10.89元/kg（行业第一梯队）",
        "cost_2027_cons": 11.60,        # 保守情景：维持2026年9月约11.60元/kg完全成本现状
        "cost_2027_cons_note": "保守情景：不给额外降本假设，维持2026年9月约11.60元/kg完全成本现状",
        "cost_2027_est": 11.30,         # 中性情景：依托PIC种猪迭代、蓝耳双阴净化与代养优化至11.30元/kg
        "cost_2027_est_note": "2026年9月完全成本已降至约11.6元/kg，依托PIC育种迭代、蓝耳双阴场净化与轻资产代养，中性情景2027年向11.30元/kg优化",
        "cost_2027_design": 10.90,      # 上限情景：500万头满产摊薄折旧及费用压降至10.90元/kg
        "cost_2027_design_note": "云南300万+两广200万合计500万头满产摊薄固定折旧与期间费用，上限情景向10.90元/kg看齐",
        "cap_2027_design": 500.0,       # 公司战略规划2027年出栏目标500万头（云南300万+广西100万+广东100万）
        "cap_2027_design_note": "公司长期规划2027年实现生猪出栏500万头（云南300万+广西100万+广东100万，“自养+轻资产家庭农场”稳健扩张）",
        "cap_2027_est": 400.0,          # 2026年化商品猪350万头，结合两广产能爬坡与低负债稳健扩产，中性按400万头测算
        "cap_2027_est_note": "2026年化商品猪出栏约350万头（同比高增），26Q3负债率仅46.0%财务稳健，随两广新产能释放中性情景预计2027年增至400万头",
        "non_hog_val_yi": 12.0,         # 对外饲料(25年营收2.00亿/毛利0.39亿)+屠宰及食品加工(25年毛利1.09亿、26H1毛利0.45亿，主要屠宰自家商品猪)，保守SOTP扣减12.0亿
        "hog_rev_ratio_pct": 72.84,     # 2025年报生猪营收38.98亿÷总营收53.52亿=72.84%（含内部屠宰生猪后实际养殖纯度超90%，26H1生猪分部占比90.68%）
        "non_hog_note": "对外饲料业务（2025营收2.00亿、毛利0.39亿）+屠宰及食品加工（2025猪肉制品及猪副营收11.37亿/毛利1.09亿，26H1分部毛利0.45亿，所屠宰主要为自家商品猪）；按独立对外饲料与屠宰加工环节保守SOTP扣减12.0亿元（占总市值约6.9%）",
        "purity_note": "西南高纯度低成本低负债猪企（26Q3负债率仅46.0%，完全成本约11.6元/kg行业第一梯队，云南+两广布局）",
        "sales_source": "神农集团《2025年12月/2026年1-11月养殖业务主要经营数据公告》《2026年三季报》及业绩说明会调研（上交所公告，口径为商品猪）",
        "weight_samples_3m": [
            {"month": "2026-09", "vol_wan": 24.28, "rev_yi": 3.44, "price": 10.46},
            {"month": "2026-10", "vol_wan": 42.84, "rev_yi": 5.91, "price": 9.83},
            {"month": "2026-11", "vol_wan": 17.45, "rev_yi": 2.43, "price": 9.56},
        ],
        "weight_ref_kg": 140.0,
        "weight_note": "商品猪纯口径，9–11月反推均重 135.4 / 140.3 / 145.7 kg（云南及西南冬季大猪特征明显），2027采用近3月销量加权平滑值 140.0 kg",
    },
    "KINGKEY": {
        "vol_2025_full": 198.87,        # 2025年全年商品肥猪销量198.87万头（总生猪231.29万头减仔猪32.42万头；为与2026商品肥猪口径一致采用肥猪口径）
        "vol_2025_12": 18.67,           # 2025年12月商品肥猪销量18.67万头（总生猪20.16万头减仔猪1.49万头）
        "vol_2026_1_11": 192.23,        # 2026年1-11月累计商品肥猪销量192.23万头（9月15.82、10月17.48、11月18.96万头）
        "avg_price_2026_11": 9.69,      # 2026年11月商品肥猪销售均价（元/kg）
        "avg_price_2026_10": 10.65,     # 2026年10月商品肥猪销售均价（元/kg）
        "monthly_prices_2026": {
            "2026-01": 12.84, "2026-02": 11.41, "2026-03": 10.12, "2026-04": 8.79,
            "2026-05": 9.82, "2026-06": 10.09, "2026-07": 11.93, "2026-08": 11.50,
            "2026-09": 11.06, "2026-10": 10.65, "2026-11": 9.69,
        },
        "avg_price_label": "商品肥猪销售均价（广东徐闻/高州+海南文昌+广西贺州，大湾区溢价显著）",
        "cost_mid_cny_kg": 12.50,       # 25Q1育肥完全成本约13.0元/kg，2026年目标向12.0元/kg迈进，现状中枢参考12.5元/kg
        "cost_ref": "约12.5元/kg（2026目标向12.0迈进，25Q1约13.0）",
        "real_cost_cny_kg": 14.23,      # 26Q3单季剔除资产减值0.44亿后归母倒推（含减值15.03；四费2.02元/kg，含地产/总部费用）
        "real_cost_period": "26Q3",
        "real_cost_note": "26Q3单季归母-1.94亿，剔除资产减值0.44亿后亏损1.50亿 ÷ 肥猪总重5,454万kg + 均价11.48 = 14.23元/kg（含减值15.03；四费2.02元/kg，含存量地产/酒店及总部费用分摊）",
        "cash_cost_cny_kg": 11.89,      # 26Q3财报现金成本 = 14.23 - 单kg折旧摊销2.34（26H1折旧摊销2.83亿→季均1.42亿×90%÷5,454万kg）
        "dep_amort_cny_kg": 2.34,
        "cash_cost_note": "26H1折旧与摊销2.83亿（季均1.42亿×90%猪业楼房权重÷26Q3总重5,454万kg = 2.34元/kg），重资产楼房折旧高，扣减后26Q3现金成本11.89元/kg显著低于账面完全成本",
        "cost_2027_cons": 12.50,        # 保守情景：维持2026现状约12.50元/kg
        "cost_2027_cons_note": "保守情景：不给额外降本假设，维持2026年约12.50元/kg完全成本现状",
        "cost_2027_est": 12.10,         # 中性情景：随四大基地满产与智能化育肥向12.10元/kg优化
        "cost_2027_est_note": "依托广东/海南/广西四大立体楼房基地满负荷运行与精准营养优化，中性情景2027年向12.10元/kg靠拢",
        "cost_2027_design": 11.80,      # 上限情景：满产+轻资产代养摊薄折旧压降至11.80元/kg
        "cost_2027_design_note": "260万头满产叠加轻资产“公司+农户”放量摊薄固定折旧，上限情景下探至11.80元/kg",
        "cap_2027_design": 260.0,       # 四大基地满产+轻资产代养扩张上限约260万头
        "cap_2027_design_note": "徐闻/高州/文昌/贺州四大楼房养殖基地+轻资产“公司+农户”模式，2027满产上限按260万头测算",
        "cap_2027_est": 230.0,          # 2026年化商品肥猪约210万头，结合11月放量至18.96万头中性按230万头测算
        "cap_2027_est_note": "2026年化商品肥猪约210万头（11月提速至18.96万头），中性情景预计2027年稳健增至230万头",
        "non_hog_val_yi": 12.0,         # 饲料(25年营收6.84亿/毛利0.67亿)+租赁(毛利0.52亿)+存量商品房(25年毛利0.33亿)+酒店(毛利0.19亿)，保守SOTP扣减12.0亿
        "hog_rev_ratio_pct": 77.29,     # 2025年报猪业营收37.66亿÷总营收48.73亿=77.29%（26H1为71.73%）
        "non_hog_note": "饲料业务（2025营收6.84亿/毛利0.67亿）+房屋土地租赁（毛利0.52亿）+存量地产去化（2025毛利0.33亿）+酒店（毛利0.19亿）；保守按SOTP扣减12.0亿元（占总市值约20.7%）",
        "purity_note": "大湾区+海南楼房养殖标的（年均价差+0.40元/kg仅次于东瑞，26Q3负债率64.9%，存量地产持续收缩）",
        "sales_source": "京基智农《2025年12月/2026年1-11月生猪销售情况简报》及《2026年三季报》（巨潮资讯网/深交所公告，2026采用商品肥猪口径）",
        "weight_samples_3m": [
            {"month": "2026-09", "vol_wan": 15.82, "rev_yi": 2.16, "price": 11.06},
            {"month": "2026-10", "vol_wan": 17.48, "rev_yi": 2.37, "price": 10.65},
            {"month": "2026-11", "vol_wan": 18.96, "rev_yi": 2.29, "price": 9.69},
        ],
        "weight_ref_kg": 125.2,
        "weight_note": "商品肥猪纯口径，9–11月反推均重 123.5 / 127.3 / 124.6 kg，近3月销量加权平滑值 125.2 kg",
    },
    "JINXINNONG": {
        "vol_2025_full": 147.51,        # 2025年全年总销量147.51万头（含商品猪78.39万+仔猪68.49万占46.4%+种猪0.62万）
        "vol_2025_12": 22.58,           # 2025年12月总销量22.58万头（商品猪11.86万+仔猪10.72万）
        "vol_2026_1_11": 141.56,        # 2026年1-11月累计总销量141.56万头（9月10.82/10月7.58/11月11.24万，其中9-11月仔猪占77.3%！）
        "avg_price_2026_11": 9.78,      # 2026年11月商品猪销售均价（元/kg）
        "avg_price_2026_10": 10.84,     # 2026年10月商品猪销售均价（元/kg）
        "monthly_prices_2026": {
            "2026-01": 12.38, "2026-02": 11.63, "2026-03": 10.21, "2026-04": 9.36,
            "2026-05": 9.86, "2026-06": 9.96, "2026-07": 11.94, "2026-08": 11.64,
            "2026-09": 11.87, "2026-10": 10.84, "2026-11": 9.78,
        },
        "avg_price_label": "商品猪销售均价（⚠️9-11月总销量中仔猪占77.3%，商品猪仅占22.6%）",
        "cost_mid_cny_kg": 12.80,       # 2026年目标约12.5元/kg，当前压降育肥、现状参考12.5-13.0元/kg
        "cost_ref": "约12.5-13.0元/kg（2026目标约12.5）",
        "real_cost_cny_kg": None,       # 饲料营收占近70%且9-11月仔猪占77.3%，无法从合并报表精准倒推纯肥猪成本
        "real_cost_period": None,
        "real_cost_note": "合并报表中饲料营收占比近70%且9–11月出栏中仔猪占比高达77.3%，无法从合并利润表精准倒推纯商品猪财报完全成本",
        "cash_cost_cny_kg": None,
        "dep_amort_cny_kg": None,
        "cash_cost_note": "饲料营收近70%且仔猪占比77.3%，无法精准拆出纯商品猪现金成本",
        "cost_2027_cons": 12.80,        # 保守情景：维持2026现状约12.80元/kg
        "cost_2027_cons_note": "保守情景：不给额外降本假设，维持2026年约12.80元/kg完全成本现状",
        "cost_2027_est": 12.40,         # 中性情景：兑现并略优于12.5元/kg降本目标
        "cost_2027_est_note": "关停低效育肥场、聚焦核心种猪与轻资产合作育肥，中性情景向12.40元/kg优化",
        "cost_2027_design": 12.00,      # 上限情景：满产+饲料协同压降至12.00元/kg
        "cost_2027_design_note": "180万头产能释放叠加自有猪料协同，上限情景下探至12.00元/kg",
        "cap_2027_design": 180.0,       # 严控资本开支、聚焦存量与轻资产代养，上限按180万头测算
        "cap_2027_design_note": "公司严控资本开支并关停低效场线，结合种猪产能与轻资产代养上限按180万头测算",
        "cap_2027_est": 150.0,          # 2026年化154万头（以仔猪为主），中性按150万头稳健测算
        "cap_2027_est_note": "2026年化总销量154万头（主动压降育肥、侧重仔猪），中性情景按150万头测算",
        "non_hog_val_yi": 15.0,         # 猪用/禽用/反刍饲料为主业(25年营收超31亿、猪料毛利2.27亿；26H1猪料毛利1.15亿)，保守SOTP扣减15.0亿
        "hog_rev_ratio_pct": 32.22,     # 2025年报生猪营收15.29亿÷总营收47.45亿=32.22%（26H1为28.85%）
        "non_hog_note": "饲料主业占总营收近70%（2025猪用饲料营收28.54亿/毛利2.27亿，26H1毛利1.15亿）；结合高负债环境保守SOTP扣减15.0亿元（占总市值约49.5%）",
        "purity_note": "⚠️高负债+超高仔猪占比饲料猪企（26Q3负债率83.7%、9-11月仔猪占77.3%，低头均市值需结合净债25.8亿与出栏结构评估）",
        "sales_source": "金新农《2025年12月/2026年1-11月生猪销售简报》及《2026年三季报》（巨潮资讯网/深交所公告，全生猪口径含高比例仔猪）",
        "weight_samples_3m": [],
        "weight_ref_kg": 120.0,
        "weight_note": "⚠️9–11月总销量中仔猪占比高达77.3%（综合头均收入仅387元/头），无法反推肥猪均重；2027默认按纯肥猪参考 120.0 kg，若延续以仔猪为主策略请开「表内自定」大幅下调",
    },
    "COFCO": {
        "vol_2025_full": 603.30,        # 2025年全年累计生猪出栏量
        "vol_2025_12": 56.70,           # 2025年12月生猪出栏量
        # 2026年1-6月314.0 + 7月51.7 + 8月54.6 + 9月52.4 + 10月49.5 + 11月43.9 = 566.10万头
        "vol_2026_1_11": 566.10,
        "avg_price_2026_11": 8.91,      # 2026年11月商品标猪销售均价（元/kg）
        "avg_price_2026_10": 9.56,      # 2026年10月商品标猪销售均价（元/kg）
        "monthly_prices_2026": {
            "2026-01": 12.02, "2026-02": 12.02,  # 1-2月合并披露商品大猪均价12.02元/kg
            "2026-03": 9.57, "2026-04": 9.37, "2026-05": 9.60, "2026-06": 9.46,
            "2026-07": 10.59, "2026-08": 10.55, "2026-09": 10.53, "2026-10": 9.56, "2026-11": 8.91,
        },
        "avg_price_label": "商品标猪销售均价",
        "cost_mid_cny_kg": 12.75,       # 未按月披露精确值；此前季度及券商测算约12.5-13.0元/kg区间中枢
        "cost_ref": "约12.5-13.0元/kg（季度区间，未按月披露精确值）",
        "real_cost_cny_kg": 13.17,      # 26H1生物资产公允价值调整前归母亏损10.89亿倒推（314万头×120kg，均价10.28）
        "real_cost_period": "26H1",
        "real_cost_note": "26H1生物资产公允价值调整前归母亏损10.89亿 ÷ 估算总重3.77亿kg（314万头×120kg）+ 均价10.28 = 13.17元/kg（生鲜肉与进口业务合计微利）",
        "cash_cost_cny_kg": 11.67,      # 港股中报未单列折旧，按重资产自养约1.50元/kg估算扣减（26H1估）
        "dep_amort_cny_kg": 1.50,
        "cash_cost_note": "港股F10现金流未单列折旧明细，结合自繁自养重资产模式按约1.50元/kg折旧摊销估算，26H1现金成本约11.67元/kg",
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
        "monthly_prices_2026": {
            "2026-01": 13.33, "2026-02": 12.31, "2026-03": 10.94, "2026-04": 9.75,
            "2026-05": 10.55, "2026-06": 10.82, "2026-07": 12.81, "2026-08": 12.16,
            "2026-09": 11.94, "2026-10": 11.67, "2026-11": 10.96,
        },
        "avg_price_label": "商品猪销售均价",
        "cost_mid_cny_kg": 13.40,       # 2026年11月完全成本13.4元/kg（深交所互动易披露；过半场线<13元、最优场线12.4元）
        "cost_ref": "约13.4元/kg（2026年11月互动易披露；过半场线<13元，最优12.4元）",
        "real_cost_cny_kg": 14.07,      # 26Q3单季剔除资产减值0.49亿后归母倒推（含减值15.27；正向校验营业成本+四费=14.04）
        "real_cost_period": "26Q3",
        "real_cost_note": "26Q3单季归母-1.22亿，剔除资产减值0.49亿后经营亏损0.73亿 ÷ 总重4,080万kg + 均价12.28 = 14.07元/kg（含减值15.27；四费高达2.57元/kg，11月放量后摊薄至13.4）",
        "cash_cost_cny_kg": 11.62,      # 26Q3财报现金成本 = 14.07 - 单kg折旧摊销2.45（26H1折旧摊销2.04亿→季均1.02亿×98%÷4,080万kg）
        "dep_amort_cny_kg": 2.45,
        "cash_cost_note": "26H1折旧与摊销2.04亿（季均1.02亿×98%猪业权重÷26Q3总重4,080万kg = 2.45元/kg），重资产楼房折旧全行业最高，扣减后26Q3现金成本仅11.62元/kg（叠加+1.25溢价抗磨底能力强于账面）",
        "cost_2027_cons": 13.40,        # 预计2027完全成本（保守情景：维持2026年11月现状，元/kg）
        "cost_2027_cons_note": "保守情景：不给额外降本假设，维持2026年11月约13.40元/kg完全成本现状（深交所互动易披露）",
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
        "real_cost_cny_kg": None,       # 月报未披露公斤均价且饲料营收占比近70%、仔猪占比超34%，无法从合并报表精准倒推单公斤肥猪成本
        "real_cost_period": None,
        "real_cost_note": "月报未披露公斤销售均价，且合并报表中饲料营收占比近70%、出栏含34%+仔猪，无法精准倒推纯肥猪财报完全成本",
        "cash_cost_cny_kg": None,
        "dep_amort_cny_kg": None,
        "cash_cost_note": "月报未披露公斤均价且饲料营收占比近70%，无法精准拆出纯肥猪现金成本",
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
        "monthly_prices_2026": {
            "2026-01": 12.48, "2026-02": 11.45, "2026-03": 9.74, "2026-04": 9.15,
            "2026-05": 9.48, "2026-06": 9.35, "2026-07": 10.42, "2026-08": 10.46,
            "2026-09": 10.34, "2026-10": 9.54, "2026-11": 8.89,
        },
        "avg_price_label": "商品猪销售均价",
        "cost_mid_cny_kg": 11.60,       # 2026年10月运营场线出栏肥猪完全成本降至11.6元/kg（9月11.7、Q3为12.0、10月现金成本10.6，来源：2026-12-01投资者关系活动记录表）
        "cost_ref": "约11.6元/kg（2026年10月运营场线，现金成本10.6；西部纵队11.4）",
        "real_cost_cny_kg": 12.49,      # 26Q3官方披露养猪业务亏损8.8亿直接倒推（含闲置场线折旧、总部/财务费用与减值；剔Q3减值3.14亿为11.75）
        "real_cost_period": "26Q3",
        "real_cost_note": "依据2026-12-01调研记录表披露的Q3养猪业务亏损8.8亿 ÷ Q3商品猪总重4.22亿kg + 均价10.41 = 12.49元/kg（含闲置折旧与减值；剔Q3合并减值3.14亿为11.75，1-9月含减值12.68）",
        "cash_cost_cny_kg": 10.98,      # 26Q3财报现金成本 = 12.49 - 单kg折旧摊销1.51（26H1折旧摊销19.61亿→季均9.80亿×65%猪业权重÷4.22亿kg；公司10月运营场线现金成本10.6）
        "dep_amort_cny_kg": 1.51,
        "cash_cost_note": "26H1合并折旧摊销19.61亿（季均9.80亿×65%猪业权重÷26Q3总重4.22亿kg = 1.51元/kg，含闲置折旧），扣减后26Q3财报现金成本10.98元/kg（公司披露10月正常运营场线现金成本10.6元/kg）",
        "cost_2027_cons": 11.60,        # 保守情景：维持2026年10月运营场线完全成本约11.60元/kg
        "cost_2027_cons_note": "保守情景：不给额外降本假设，维持2026年10月运营场线约11.60元/kg完全成本现状（2026-12-01调研记录表披露）",
        "cost_2027_est": 11.40,         # 中性情景：向2026Q3/10月西部纵队11.4元/kg靠拢
        "cost_2027_est_note": "2026年10月运营场线已降至11.6元/kg（西部纵队11.4元/kg、陕西等优秀区域11.1元/kg），考虑控产负荷影响与降本边际收窄，中性情景按全线向11.40元/kg靠拢测算",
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
        "sales_source": "新希望《2025年年报》《2025年12月/2026年9-11月生猪销售情况简报》《2026年三季报》及2026-12-01《投资者关系活动记录表》（巨潮资讯网/深交所公告，2026年采用商品猪口径）",
        "weight_samples_3m": [
            {"month": "2026-09", "vol_wan": 113.97, "rev_yi": 13.82, "price": 10.34},
            {"month": "2026-10", "vol_wan": 128.69, "rev_yi": 14.81, "price": 9.54},
            {"month": "2026-11", "vol_wan": 119.40, "rev_yi": 12.88, "price": 8.89},
        ],
        "weight_ref_kg": 119.8,
        "weight_note": "纯商品猪口径（不含另售仔猪与种猪），9–11月反推均重 117.3 / 120.6 / 121.3 kg，近3月销量加权均值 119.8 kg（高度贴近 120 kg 标猪）",
    },
    "WENS": {
        "vol_2025_full": 3544.67,       # 2025全年毛猪和鲜品销量3544.67万头（另售仔猪503.02万头，合计4047.69万头；为与2026口径一致采用毛猪和鲜品）
        "vol_2025_12": 354.74,          # 2025年12月毛猪和鲜品销量354.74万头（另售仔猪101.55万头，合计456.29万头）
        "vol_2026_1_11": 3335.71,       # 2026年1-11月累计销售肉猪（毛猪和鲜品）3335.71万头（11月358.82万头）
        "avg_price_2026_11": 9.18,      # 2026年11月毛猪销售均价（元/kg）
        "avg_price_2026_10": 9.78,      # 2026年10月毛猪销售均价（元/kg）
        "monthly_prices_2026": {
            "2026-01": 12.75, "2026-02": 11.62, "2026-03": 10.11, "2026-04": 9.27,
            "2026-05": 9.70, "2026-06": 9.62, "2026-07": 10.80, "2026-08": 10.86,
            "2026-09": 10.75, "2026-10": 9.78, "2026-11": 9.18,
        },
        "avg_price_label": "毛猪销售均价（销量为毛猪+鲜品纯商品猪口径）",
        "cost_mid_cny_kg": 11.60,       # 2026年末肉猪综合成本降至约5.8元/斤（11.6元/kg，投资者调研/互动交流口径）
        "cost_ref": "约11.6元/kg（约5.8元/斤，2026年末调研口径）",
        "real_cost_cny_kg": 12.20,      # 26Q3剔除减值转回+3.66亿及黄羽肉鸡Q3涨价盈利估算（合并口径未剔肉鸡为11.69元/kg）
        "real_cost_period": "26Q3估",
        "real_cost_note": "26Q3合并归母-5.95亿含存货减值转回+3.66亿及8-9月黄羽肉鸡大涨盈利贡献（约6-8亿）；剔除转回与肉鸡盈利后，肉猪板块财报真实全成本估算约12.20元/kg（合并口径11.69）",
        "cash_cost_cny_kg": 11.22,      # 26Q3财报现金成本 = 12.20 - 单kg折旧摊销0.98（26H1折旧摊销29.59亿→季均14.79亿×72%猪业权重÷10.86亿kg）
        "dep_amort_cny_kg": 0.98,
        "cash_cost_note": "26H1合并折旧摊销29.59亿（季均14.79亿×72%猪业权重÷26Q3总重10.86亿kg = 0.98元/kg），紧密型公司+农户模式折旧轻，26Q3现金成本约11.22元/kg",
        "cost_2027_cons": 11.60,
        "cost_2027_cons_note": "保守情景：维持2026年末约11.60元/kg（5.8元/斤）肉猪综合成本现状",
        "cost_2027_est": 11.40,
        "cost_2027_est_note": "随母猪PSY由27向30+提升与精益降本，中性情景2027年肉猪综合成本稳步下探至11.40元/kg（5.7元/斤）",
        "cost_2027_design": 11.00,
        "cost_2027_design_note": "4,200万头高产能利用率摊薄折旧与代养费优化，上限情景看齐11.00元/kg（5.5元/斤）",
        "cap_2027_design": 4200.0,
        "cap_2027_design_note": "紧密型“公司+现代养殖小区/农户”轻资产体系，结合现有猪场产能与PSY提升，2027满产上限按4,200万头测算",
        "cap_2027_est": 3850.0,
        "cap_2027_est_note": "2026年化毛猪鲜品约3,639万头，靠内生PSY提升稳步增产，中性情景预计2027年出栏约3,850万头",
        "non_hog_val_yi": 280.0,        # 全国第一大黄羽肉鸡龙头(25年肉鸡营收348.5亿/毛利17.66亿；26H1营收174.3亿/毛利9.61亿逆周期盈利)+兽药+肉制品+设备
        "hog_rev_ratio_pct": 62.16,     # 2025年报肉猪类营收645.34亿÷总营收1038.15亿=62.16%（26H1为57.00%）
        "non_hog_note": "国内第一大黄羽肉鸡龙头（2025肉鸡营收348.50亿、毛利17.66亿；26H1营收174.32亿、毛利9.61亿稳健盈利）+兽药（25年毛利2.33亿）+肉制品+设备；保守按SOTP扣减非猪业务估值280.0亿元（占总市值约24.2%）",
        "purity_note": "猪鸡双主业巨头（国内第2大猪企 + 第1大黄羽肉鸡龙头，26Q3负债率59.2%稳健）",
        "sales_source": "温氏股份《2025年12月/2026年9-11月主产品销售情况简报》及《2026年三季报》（巨潮资讯网/深交所公告，口径为毛猪及鲜品）",
        "weight_samples_3m": [
            {"month": "2026-09", "vol_wan": 298.83, "rev_yi": 40.56, "price": 10.75},
            {"month": "2026-10", "vol_wan": 325.72, "rev_yi": 41.02, "price": 9.78},
            {"month": "2026-11", "vol_wan": 358.82, "rev_yi": 42.81, "price": 9.18},
        ],
        "weight_ref_kg": 128.4,
        "weight_note": "毛猪和鲜品纯口径，9–11月反推均重 126.3 / 128.8 / 130.0 kg，近3月销量加权平滑均值 128.4 kg",
    },
    "DEKON": {
        "vol_2025_full": 1022.44,       # 2025全年商品肉猪销量1022.44万头（总生猪含种猪仔猪1082.80万头）
        "vol_2025_12": 102.87,          # 2025年12月商品肉猪销量102.87万头（总生猪110.96万头）
        "vol_2026_1_11": 776.29,        # 官方月报最新披露至2026年8月：2026年1-8月累计商品肉猪776.29万头（7762.93千头）
        "vol_ytd_months": 8,            # 1-8月累计（用于精确年化：776.29 ÷ 8 × 12 = 1164.44万头）
        "vol_ttm_override": 1161.69,    # 2025.9-12月(1022.44 - 637.04 = 385.40) + 2026.1-8月(776.29) = 1161.69万头（官方滚动12月）
        "avg_price_2026_11": None,      # 9-11月未发港交所月度快报；最新披露为2026年8月10.94元/kg（不与11月混列）
        "avg_price_2026_10": None,
        "monthly_prices_2026": {
            "2026-01": 12.74, "2026-02": 11.51, "2026-03": 10.06, "2026-04": 9.22,
            "2026-05": 9.42, "2026-06": 9.63, "2026-07": 10.44, "2026-08": 10.94,
        },
        "avg_price_label": "最新月报披露至2026年8月（商品肉猪均价10.94元/kg、销量93.50万头/收入13.25亿，9-11月未发月报）",
        "cost_mid_cny_kg": 11.50,       # 2026H1完全成本11.89 → 9月约11.6 → 10月降至约11.5元/kg，稳居行业第一梯队
        "cost_ref": "约11.5元/kg（2026年10月调研，仅次于牧原）",
        "real_cost_cny_kg": 11.99,      # 26H1财报归母亏损13.05亿倒推（对比26H1宣传11.89仅差+0.10元/kg，口径扎实）
        "real_cost_period": "26H1",
        "real_cost_note": "26H1归母亏损13.05亿 ÷ 1-6月商品肉猪总重7.93亿kg + 均价10.34 = 11.99元/kg（对比中报披露26H1完全成本11.89仅差+0.10元/kg，口径与牧原同样扎实）",
        "cash_cost_cny_kg": 11.14,      # 港股中报未单列折旧，结合二号家庭农场轻资产模式按约0.85元/kg折旧摊销估算（26H1估）
        "dep_amort_cny_kg": 0.85,
        "cash_cost_note": "港股F10未单列折旧明细，结合轻资产“公司+家庭农场”模式（年折旧摊销十余亿元÷约15亿kg）按0.85元/kg估算，26H1现金成本约11.14元/kg",
        "cost_2027_cons": 11.50,
        "cost_2027_cons_note": "保守情景：维持2026年10月约11.50元/kg完全成本现状",
        "cost_2027_est": 11.20,
        "cost_2027_est_note": "依托自主华系种猪体系与“二号家庭农场”轻资产模式，中性情景2027年完全成本进一步优化至11.20元/kg",
        "cost_2027_design": 10.80,
        "cost_2027_design_note": "1,350万头满产叠加疫病双阴净化红利，上限情景向10.80元/kg迈进",
        "cap_2027_design": 1350.0,
        "cap_2027_design_note": "轻资产“公司+家庭农场”平台模式扩张弹性大，2026年化已达1,164万头，上限按1,350万头测算",
        "cap_2027_est": 1200.0,
        "cap_2027_est_note": "2026年1-8月商品肉猪年化1,164万头，结合多家券商研报预测（1,150-1,200万头）取1,200万头作中性基准",
        "non_hog_val_yi": 18.0,         # 黄羽肉鸡(25年销量8814万只/营收28.57亿；26H1营收12.75亿稳健盈利)+屠宰生鲜(26H1营收9.85亿转正)
        "hog_rev_ratio_pct": 77.60,     # 26H1生猪板块营收78.29亿÷总营收100.89亿=77.60%
        "non_hog_note": "黄羽肉鸡业务（2025营收28.57亿、26H1营收12.75亿且稳健盈利）+屠宰生鲜（26H1营收9.85亿、毛利转正）；结合港股估值环境保守SOTP扣减18.0亿元（占总市值约9.8%）",
        "purity_note": "西南高成长低成本生猪+黄羽肉鸡平台（完全成本约11.5元/kg行业第一梯队，月报更新至2026年8月）",
        "sales_source": "德康农牧《2025年8月/12月、2026年6-8月运营快报》《2026年中期业绩》及券商调研（港交所披露易，口径为商品肉猪）",
        "weight_samples_3m": [
            {"month": "2026-06", "vol_wan": 102.99, "rev_yi": 13.02, "price": 9.63},
            {"month": "2026-07", "vol_wan": 91.87, "rev_yi": 12.38, "price": 10.44},
            {"month": "2026-08", "vol_wan": 93.50, "rev_yi": 13.25, "price": 10.94},
        ],
        "weight_ref_kg": 130.0,
        "weight_note": "按最新已披露的2026年6–8月商品肉猪官方月报反推，均重分别为 131.3 / 129.1 / 129.5 kg，近3月销量加权平滑值 130.0 kg（川渝大猪特征明显）",
    },
    "TECHBANK": {
        "vol_2025_full": 666.35,        # 2025全年商品猪销量666.35万头（其中仔猪239.36万头，占35.9%）
        "vol_2025_12": 66.23,           # 2025年12月销量66.23万头（其中仔猪23.80万头）
        "vol_2026_1_11": 683.15,        # 2026年1-11月累计销售商品猪683.15万头（其中仔猪223.32万头，占32.7%）
        "avg_price_2026_11": 8.00,      # 2026年11月综合销售均价8.00元/kg（其中商品肥猪均价8.22元/kg）
        "avg_price_2026_10": 8.84,      # 2026年10月综合销售均价8.84元/kg（商品肥猪9.03元/kg）
        "ytd_avg_price_2026_override": 9.89,  # 2026年1-11月官方累计商品肥猪均价9.89元/kg（不含仔猪，与同业商品猪同口径；含仔猪综合均价10.30元/kg）
        "ytd_price_months": 11,
        "ytd_price_note": "采用官方披露的2026年1–11月商品肥猪累计均价 9.89 元/kg（剔除仔猪溢价以对齐同业；含仔猪综合均价 10.30 元/kg）",
        "avg_price_label": "综合销售均价（11月肥猪8.22元/kg，销量含仔猪10.36万头占18.2%）",
        "cost_mid_cny_kg": 12.40,       # 2026年10月育肥完全成本12.4元/kg（含空栏费用影响0.53元/kg，来源：2026-11-18深交所互动易）
        "cost_ref": "约12.4元/kg（2026年10月育肥，含空栏费0.53）",
        "real_cost_cny_kg": 14.47,      # 26年1-9月归母亏损16.58亿直接倒推（含11.5亿减值与重整期高额财务/空栏费，四费高达1.90元/kg）
        "real_cost_period": "26前三季",
        "real_cost_note": "26年1-9月归母亏损16.58亿（含11.50亿资产减值及预重整期1.90元/kg高四费）÷ 总重4.46亿kg + 均价10.75 = 14.47元/kg（H1大额减值在Q3转销故取1-9月全口径更真实）",
        "cash_cost_cny_kg": 12.83,      # 26前三季财报现金成本 = 14.47 - 单kg折旧摊销1.64（26H1折旧摊销5.43亿→季均2.71亿×90%÷1.49亿kg）
        "dep_amort_cny_kg": 1.64,
        "cash_cost_note": "26H1折旧与摊销5.43亿（季均2.71亿×90%猪业权重÷季均总重1.49亿kg = 1.64元/kg），扣减后26前三季现金成本12.83元/kg（仍含预重整期高额财务与空栏压力）",
        "cost_2027_cons": 12.40,
        "cost_2027_cons_note": "保守情景：维持2026年10月约12.40元/kg育肥完全成本现状（含空栏费0.53元/kg，2026-11-18互动易披露）",
        "cost_2027_est": 12.20,
        "cost_2027_est_note": "重整落地化解债务包袱并清退低效场线，中性情景2027年完全成本压降至12.20元/kg",
        "cost_2027_design": 11.80,
        "cost_2027_design_note": "通威集团入主协同饲料供应链+满产摊薄空栏折旧，上限情景下探至11.80元/kg",
        "cap_2027_design": 750.0,
        "cap_2027_design_note": "2026年化出栏已达745万头（含仔猪），重整聚焦高效场线后上限按750万头测算",
        "cap_2027_est": 650.0,
        "cap_2027_est_note": "清退低效产能、转向稳健育肥与合伙人模式，结合市场预期2027年中性出栏约650万头（含仔猪）",
        "non_hog_val_yi": 3.0,          # 拾分味道食品25年营收27.81亿但毛利0.00亿(盈亏平衡)+饲料2.47亿/毛利0.25亿；保守扣减3.0亿
        "hog_rev_ratio_pct": 65.07,     # 2025年报养殖营收56.54亿÷总营收86.89亿=65.07%
        "non_hog_note": "食品深加工（拾分味道，2025营收27.81亿但毛利接近0）+少量对外饲料（毛利0.25亿），保守SOTP扣减3.0亿元；⚠️特别提示：26Q3负债率高达91.84%，通威集团领投约30亿预重整协议已签，当前市值尚未计入重整转增股本摊薄！",
        "purity_note": "⚠️高负债预重整标的（26Q3负债率91.8%、通威拟入主重整；1-11月仔猪占32.7%，当前总股本未计重整转增摊薄）",
        "sales_source": "天邦食品《2025年12月/2026年9-11月商品猪销售情况简报》《2026年三季报》、预重整进展公告及2026-11-18深交所互动易（巨潮资讯网/深交所）",
        "weight_samples_3m": [
            {"month": "2026-09", "vol_wan": 50.34, "rev_yi": 4.62, "price": 9.97},
            {"month": "2026-10", "vol_wan": 54.34, "rev_yi": 4.74, "price": 8.84},
            {"month": "2026-11", "vol_wan": 56.85, "rev_yi": 4.20, "price": 8.00},
        ],
        "weight_ref_kg": 94.3,
        "weight_note": "总销量含约16%–18%仔猪（1-11月仔猪占32.7%），9–11月综合反推均重 92.1 / 98.6 / 92.3 kg，近3月销量加权综合均重 94.3 kg（已自然折算仔猪权重，避免按120kg虚增利润）",
    },
    "WHGROUP": {
        "vol_2025_full": 1250.0,        # 全球自有生猪出栏估算：美国史密斯菲尔德官方2025内部出栏1,110万头 + 欧洲/中国自养约140万头
        "vol_2025_12": 100.0,           # 非月报披露企业，采用年度/中期口径估算
        "vol_2026_1_11": 1180.0,        # 2026年化自有出栏估算约1,180万头（2026年10月美国再出售4万头母猪缩减约90万头年产能）
        "vol_ytd_months": 12,           # 直接按年化口径计（1180 ÷ 12 × 12 = 1180万头）
        "vol_ttm_override": 1215.0,     # 2025(1250)与2026年化(1180)平滑估算约1,215万头（全球业务不发中国月报）
        "avg_price_2026_11": None,      # 全球猪肉食品巨头，不发布中国月度公斤猪价简报
        "avg_price_2026_10": None,
        "avg_price_label": "全球业务不按月披露中国公斤猪价（生猪养殖主在北美史密斯菲尔德 SFD 及欧洲）",
        "cost_mid_cny_kg": 11.50,       # 美国玉米豆粕体系养殖成本折合人民币约11.5元/kg（受美元汇率与北美粮价影响）
        "cost_ref": "约11.5元/kg（北美史密斯菲尔德体系估算）",
        "real_cost_cny_kg": None,       # 全球肉制品占经营利润82%+，上游北美自养不发国内月报，不适用国内财报倒推
        "real_cost_period": None,
        "real_cost_note": "全球肉制品（双汇+史密斯菲尔德）占经营利润82%+，自养生猪主在北美且不发国内月报，不适用财报倒推",
        "cash_cost_cny_kg": None,
        "dep_amort_cny_kg": None,
        "cash_cost_note": "北美/全球肉制品为主，不适用国内生猪现金成本倒推",
        "cost_2027_cons": 11.80,
        "cost_2027_cons_note": "保守情景：考虑欧美人力与饲料波动，按11.80元/kg折人民币估算",
        "cost_2027_est": 11.50,
        "cost_2027_est_note": "剥离北美高成本低效猪场后，中性情景按11.50元/kg折人民币测算（注：售价锚定北美/全球而非国内猪价）",
        "cost_2027_design": 11.00,
        "cost_2027_design_note": "北美低粮价与轻资产合同养殖优化情景按11.00元/kg测算",
        "cap_2027_design": 1200.0,
        "cap_2027_design_note": "集团奉行收缩上游自养战略，上限按现有美欧中保留产能约1,200万头测算",
        "cap_2027_est": 1050.0,
        "cap_2027_est_note": "史密斯菲尔德明确将美国自养向1,000万头以下收缩（2026年10月再减90万头），中性按全球约1,050万头测算",
        "non_hog_val_yi": 630.0,        # ⚠️总市值约745亿人民币，肉制品(双汇+史密斯菲尔德)贡献82%+经营利润(仅持70.3%双汇发展市值即超550亿)+庞大屠宰业务，默认SOTP扣减630亿(约85%)
        "hog_rev_ratio_pct": 15.00,     # 2025肉制品占营收50.6%/经营利润82%+，猪肉分部含大量外购屠宰，纯自养生猪占比极低（约15%资产/估值参考权重）
        "non_hog_note": "⚠️非纯猪企提示：全球最大猪肉食品巨头，肉制品（中国双汇+美国史密斯菲尔德）贡献集团82%+经营利润（仅控股70.3%的A股双汇发展股权市值已超550亿元），外加全球年屠宰超4,000万头生鲜业务；默认SOTP扣减非猪业务630亿元（占总市值约85%），保留约115亿对应上游自养生猪，建议在顶部SOTP面板按个人估值微调",
        "purity_note": "⚠️全球肉制品+屠宰龙头（双汇+史密斯菲尔德 SFD，肉制品占利润82%+，自养生猪正主动收缩且主在北美，不与国内猪价同步）",
        "sales_source": "万洲国际《2025年报》《2026年中期业绩》及史密斯菲尔德(NASDAQ:SFD)财报（港交所披露易，自养出栏为美欧中合计估算）",
        "weight_samples_3m": [],
        "weight_ref_kg": 125.0,
        "weight_note": "全球业务不发中国月报，美国史密斯菲尔德及欧洲商品猪出栏均重常规偏大，参考 125.0 kg/头（可在表内自定微调）",
    },
}


def compute_weight_metrics(sales: dict) -> dict:
    """根据官方月度销售简报反推各月头均销售重量与近3月销量加权平滑均重"""
    samples = sales.get("weight_samples_3m") or []
    detail = []
    tot_kg_wan = 0.0
    tot_vol_wan = 0.0
    w_nov = None
    latest_m = None
    latest_w = None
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
        latest_m = s["month"]
        latest_w = round(w_kg, 1)
        if s["month"] == "2026-11":
            w_nov = round(w_kg, 1)
    w_3m = round(tot_kg_wan / tot_vol_wan, 1) if tot_vol_wan > 0 else None
    w_default = w_3m if w_3m is not None else float(sales.get("weight_ref_kg", 120.0))
    return {
        "weight_samples_detail": detail,
        "weight_2026_11_kg": w_nov,
        "weight_latest_month": latest_m,
        "weight_latest_kg": latest_w,
        "weight_3m_avg_kg": w_3m,
        "weight_2027_default_kg": round(w_default, 1),
        "weight_inferred": w_3m is not None,
    }


def compute_ytd_price_spread(sales: dict) -> dict:
    """计算企业2026年至今销售均价与国家统计局同期全国外三元生猪均价的差值（元/kg）"""
    nat_monthly = NATIONAL_HOG_PRICE_2026["monthly_cny_kg"]
    override_avg = sales.get("ytd_avg_price_2026_override")
    monthly = sales.get("monthly_prices_2026") or {}

    if override_avg is not None:
        m_cnt = int(sales.get("ytd_price_months", 11))
        months = sorted(nat_monthly.keys())[:m_cnt]
        comp_avg = float(override_avg)
        nat_avg = sum(nat_monthly[m] for m in months) / len(months)
        period = f"2026年1-{m_cnt}月"
        note = sales.get("ytd_price_note") or f"{period}累计均价 {comp_avg:.2f} 元/kg 对比国家统计局同期全国外三元均价 {nat_avg:.2f} 元/kg"
        return {
            "ytd_avg_price_cny_kg": round(comp_avg, 2),
            "national_avg_price_cny_kg": round(nat_avg, 2),
            "ytd_price_vs_national_cny_kg": round(comp_avg - nat_avg, 2),
            "ytd_price_period": period,
            "ytd_price_note": note,
        }

    common_months = sorted(m for m in monthly.keys() if m in nat_monthly and monthly[m] is not None)
    if not common_months:
        return {
            "ytd_avg_price_cny_kg": None,
            "national_avg_price_cny_kg": None,
            "ytd_price_vs_national_cny_kg": None,
            "ytd_price_period": None,
            "ytd_price_note": sales.get("avg_price_label") or "月报未披露中国市场公斤均价",
        }

    comp_avg = sum(float(monthly[m]) for m in common_months) / len(common_months)
    nat_avg = sum(float(nat_monthly[m]) for m in common_months) / len(common_months)
    first_m = int(common_months[0].split("-")[1])
    last_m = int(common_months[-1].split("-")[1])
    period = f"2026年{first_m}-{last_m}月"
    diff = comp_avg - nat_avg
    note = (
        f"{period}各月均价算术均值 {comp_avg:.2f} 元/kg 减 国家统计局同期全国外三元均价 {nat_avg:.2f} 元/kg"
        f" = {diff:+.2f} 元/kg"
    )
    return {
        "ytd_avg_price_cny_kg": round(comp_avg, 2),
        "national_avg_price_cny_kg": round(nat_avg, 2),
        "ytd_price_vs_national_cny_kg": round(diff, 2) + 0.0,
        "ytd_price_period": period,
        "ytd_price_note": note,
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
            "WENS": safe_fetch(get_a_balance_sheet, "SZ300498", "balance_sheets", "WENS"),
            "DEKON": safe_fetch(lambda c: get_hk_balance_sheet(c, "CNY(德康农牧财报记账本位币为人民币)"), "02419.HK", "balance_sheets", "DEKON"),
            "JUXING": safe_fetch(get_a_balance_sheet, "SH603477", "balance_sheets", "JUXING"),
            "SHENNONG": safe_fetch(get_a_balance_sheet, "SH605296", "balance_sheets", "SHENNONG"),
            "KINGKEY": safe_fetch(get_a_balance_sheet, "SZ000048", "balance_sheets", "KINGKEY"),
            "JINXINNONG": safe_fetch(get_a_balance_sheet, "SZ002548", "balance_sheets", "JINXINNONG"),
            "COFCO": safe_fetch(lambda c: get_hk_balance_sheet(c, "CNY(中粮家佳康财报记账本位币为人民币)"), "01610.HK", "balance_sheets", "COFCO"),
            "DONGRUI": safe_fetch(get_a_balance_sheet, "SZ001201", "balance_sheets", "DONGRUI"),
            "TANGRENSHEN": safe_fetch(get_a_balance_sheet, "SZ002567", "balance_sheets", "TANGRENSHEN"),
            "NEWHOPE": safe_fetch(get_a_balance_sheet, "SZ000876", "balance_sheets", "NEWHOPE"),
            "TECHBANK": safe_fetch(get_a_balance_sheet, "SZ002124", "balance_sheets", "TECHBANK"),
            "WHGROUP": safe_fetch(lambda c: get_hk_balance_sheet(c, "CNY(万洲国际原币美元，东方财富港股财报已折算人民币)"), "00288.HK", "balance_sheets", "WHGROUP"),
        }

        seg_map = {
            "MUYUAN": safe_fetch(get_a_segments, "SZ002714", "segments", "MUYUAN"),
            "WENS": safe_fetch(get_a_segments, "SZ300498", "segments", "WENS"),
            "DEKON": get_dekon_segments(),
            "JUXING": safe_fetch(get_a_segments, "SH603477", "segments", "JUXING"),
            "SHENNONG": safe_fetch(get_a_segments, "SH605296", "segments", "SHENNONG"),
            "KINGKEY": safe_fetch(get_a_segments, "SZ000048", "segments", "KINGKEY"),
            "JINXINNONG": safe_fetch(get_a_segments, "SZ002548", "segments", "JINXINNONG"),
            "COFCO": get_cofco_segments(),
            "DONGRUI": safe_fetch(get_a_segments, "SZ001201", "segments", "DONGRUI"),
            "TANGRENSHEN": safe_fetch(get_a_segments, "SZ002567", "segments", "TANGRENSHEN"),
            "NEWHOPE": safe_fetch(get_a_segments, "SZ000876", "segments", "NEWHOPE"),
            "TECHBANK": safe_fetch(get_a_segments, "SZ002124", "segments", "TECHBANK"),
            "WHGROUP": get_whgroup_segments(),
        }

    hkd_to_cny = fx["rate_used"]
    muyuan_a_cap_yi = quotes["002714.SZ"]["mkt_cap_orig"] / 1e8

    # 构建计算列表：A/H 分别计算，并附牧原 A+H 合并真实总市值参考行（按头部梯队与清晰对比顺序排列）
    entities = [
        ("002714.SZ", "牧原股份(A股)", "MUYUAN", "A股单市场口径(A股价×总股本)"),
        ("02714.HK", "牧原股份(H股)", "MUYUAN", "H股单市场口径(H股价×汇率×总股本)"),
        ("MUYUAN_AH", "牧原股份(A+H合并参考)", "MUYUAN", "真实合并市值(A股股本×A股价+H股股本×H股价×汇率)"),
        ("300498.SZ", "温氏股份(A股)", "WENS", "A股单市场口径"),
        ("02419.HK", "德康农牧(H股)", "DEKON", "H股单市场口径(港币折人民币)"),
        ("603477.SH", "巨星农牧(A股)", "JUXING", "A股单市场口径"),
        ("605296.SH", "神农集团(A股)", "SHENNONG", "A股单市场口径"),
        ("000876.SZ", "新希望(A股)", "NEWHOPE", "A股单市场口径"),
        ("01610.HK", "中粮家佳康(H股)", "COFCO", "H股单市场口径(港币折人民币)"),
        ("002567.SZ", "唐人神(A股)", "TANGRENSHEN", "A股单市场口径"),
        ("002124.SZ", "天邦食品(A股)", "TECHBANK", "A股单市场口径(未计预重整转增摊薄)"),
        ("001201.SZ", "东瑞股份(A股)", "DONGRUI", "A股单市场口径"),
        ("000048.SZ", "京基智农(A股)", "KINGKEY", "A股单市场口径"),
        ("002548.SZ", "金新农(A股)", "JINXINNONG", "A股单市场口径(含高比例仔猪)"),
        ("00288.HK", "万洲国际(H股)", "WHGROUP", "H股单市场口径(港币折人民币，非猪肉制品占比极高)"),
    ]

    results = []
    for key, label, comp_key, basis_note in entities:
        sales = SALES_DATA[comp_key]
        wt_info = compute_weight_metrics(sales)
        ytd_p_info = compute_ytd_price_spread(sales)
        bs = bs_map[comp_key]
        vol_2025 = sales["vol_2025_full"]
        ytd_months = int(sales.get("vol_ytd_months", 11))
        vol_ttm = round(sales["vol_ttm_override"], 2) if sales.get("vol_ttm_override") else round(sales["vol_2025_12"] + sales["vol_2026_1_11"], 2)
        vol_2026_ann = round(sales["vol_2026_1_11"] / float(ytd_months) * 12.0, 2)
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
            "2026年均价(元/kg)": ytd_p_info["ytd_avg_price_cny_kg"],
            "全国同期均价(元/kg)": ytd_p_info["national_avg_price_cny_kg"],
            "年均价差_较全国(元/kg)": ytd_p_info["ytd_price_vs_national_cny_kg"],
            "年均价统计周期": ytd_p_info["ytd_price_period"],
            "年均价差说明": ytd_p_info["ytd_price_note"],
            "均价口径": sales["avg_price_label"],
            "11月公斤价差_均价减成本(元/kg)": spread_11,
            "11月推算均重(kg/头)": wt_info["weight_2026_11_kg"],
            "最新月报均重月份": wt_info["weight_latest_month"],
            "最新月报推算均重(kg/头)": wt_info["weight_latest_kg"],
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
            "财报真实完全成本(元/kg)": sales.get("real_cost_cny_kg"),
            "财报成本口径周期": sales.get("real_cost_period"),
            "财报成本还原说明": sales.get("real_cost_note"),
            "财报现金成本(元/kg)": sales.get("cash_cost_cny_kg"),
            "单公斤折旧摊销(元/kg)": sales.get("dep_amort_cny_kg"),
            "财报现金成本说明": sales.get("cash_cost_note"),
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

    # 默认按折合人民币总市值倒序排列（看板默认视图、CSV及每周周报图片均保持市值从高到低）
    results.sort(key=lambda r: float(r.get("折合人民币总市值(亿元)") or 0.0), reverse=True)

    # 为 sales_data 补充动态计算的 2026年化出栏 与 近3月反推均重明细
    sales_data_out = {}
    for ck, sv in SALES_DATA.items():
        s_copy = dict(sv)
        ym = int(sv.get("vol_ytd_months", 11))
        s_copy["cap_2027_cons"] = round(sv["vol_2026_1_11"] / float(ym) * 12.0, 2)
        if ym == 12:
            s_copy["cap_2027_cons_note"] = f"保守情景直接采用 2026年化自有出栏估算（{s_copy['cap_2027_cons']} 万头），不给额外扩产假设"
        else:
            s_copy["cap_2027_cons_note"] = f"保守情景直接采用 2026年化出栏（{s_copy['cap_2027_cons']} 万头，即 2026年1-{ym}月 ÷ {ym} × 12），不给额外扩产假设"
        s_copy.update(compute_weight_metrics(sv))
        s_copy.update(compute_ytd_price_spread(sv))
        sales_data_out[ck] = s_copy

    snapshot_payload = {
        "run_time": run_time,
        "fx": fx,
        "national_hog_price_2026": NATIONAL_HOG_PRICE_2026,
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
