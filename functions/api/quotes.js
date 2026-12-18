// Cloudflare Pages Function: GET /api/quotes
// Free serverless proxy for real-time A/H hog stock quotes + HKD/CNY FX rate

const QQ_MAP = [
  ["sz002714", "002714.SZ"],
  ["hk02714", "02714.HK"],
  ["sz300498", "300498.SZ"],
  ["hk02419", "02419.HK"],
  ["sh603477", "603477.SH"],
  ["sh605296", "605296.SH"],
  ["sz000048", "000048.SZ"],
  ["sz002548", "002548.SZ"],
  ["hk01610", "01610.HK"],
  ["sz001201", "001201.SZ"],
  ["sz002567", "002567.SZ"],
  ["sz000876", "000876.SZ"],
  ["sz002124", "002124.SZ"],
  ["hk00288", "00288.HK"],
];

function nowBeijingStr() {
  return new Date(Date.now() + 8 * 3600 * 1000).toISOString().replace("T", " ").slice(0, 19);
}

function formatQqTime(raw) {
  const s = String(raw || "").trim();
  if (/^\d{14}$/.test(s)) {
    return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)} ${s.slice(8, 10)}:${s.slice(10, 12)}:${s.slice(12, 14)}`;
  }
  if (/^\d{4}\/\d{2}\/\d{2}/.test(s)) {
    return s.replace(/\//g, "-");
  }
  return nowBeijingStr();
}

async function fetchFromTencent() {
  const keys = QQ_MAP.map(([qq]) => qq).join(",");
  const url = `https://qt.gtimg.cn/q=${keys}`;
  const resp = await fetch(url, {
    headers: {
      "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
      "Referer": "https://gu.qq.com/",
    },
  });
  if (!resp.ok) throw new Error(`Tencent HTTP ${resp.status}`);
  const buf = await resp.arrayBuffer();
  const text = new TextDecoder("latin1").decode(buf);

  const qqToStd = Object.fromEntries(QQ_MAP);
  const quotes = {};
  for (const line of text.split("\n")) {
    const m = line.match(/v_([a-z0-9]+)="([^"]+)"/i);
    if (!m) continue;
    const stdCode = qqToStd[m[1].toLowerCase()];
    if (!stdCode) continue;
    const parts = m[2].split("~");
    const price = parseFloat(parts[3]);
    const pctChg = parseFloat(parts[32]);
    if (!Number.isFinite(price) || price <= 0) continue;
    quotes[stdCode] = {
      price,
      pct_chg: Number.isFinite(pctChg) ? pctChg : 0,
      quote_time: formatQqTime(parts[30]),
    };
  }
  if (Object.keys(quotes).length < 8) {
    throw new Error("Tencent returned incomplete quotes");
  }
  return { source: "qt.gtimg.cn", quotes };
}

async function fetchFromEastmoney() {
  const secids = "0.002714,116.02714,0.300498,116.02419,1.603477,1.605296,0.000048,0.002548,116.01610,0.001201,0.002567,0.000876,0.002124,116.00288";
  const hosts = ["https://push2delay.eastmoney.com", "https://push2.eastmoney.com"];
  let lastErr = null;
  for (const host of hosts) {
    try {
      const url = `${host}/api/qt/ulist.np/get?fltt=2&fields=f12,f13,f2,f3,f124&secids=${secids}`;
      const resp = await fetch(url, {
        headers: {
          "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
          "Referer": "https://quote.eastmoney.com/",
        },
      });
      if (!resp.ok) throw new Error(`Eastmoney HTTP ${resp.status}`);
      const json = await resp.json();
      const diff = json?.data?.diff || [];
      const quotes = {};
      for (const row of diff) {
        const mkt = row.f13 === 116 ? "HK" : row.f13 === 1 ? "SH" : "SZ";
        const code = `${row.f12}.${mkt}`;
        const price = Number(row.f2);
        const pctChg = Number(row.f3);
        if (!Number.isFinite(price) || price <= 0) continue;
        const ts = row.f124
          ? new Date(Number(row.f124) * 1000 + 8 * 3600 * 1000).toISOString().replace("T", " ").slice(0, 19)
          : nowBeijingStr();
        quotes[code] = {
          price,
          pct_chg: Number.isFinite(pctChg) ? pctChg : 0,
          quote_time: ts,
        };
      }
      if (Object.keys(quotes).length >= 8) {
        return { source: host.replace("https://", ""), quotes };
      }
    } catch (e) {
      lastErr = e;
    }
  }
  throw lastErr || new Error("Eastmoney quote fetch failed");
}

async function fetchFxRate() {
  try {
    const resp = await fetch("https://open.er-api.com/v6/latest/HKD");
    if (resp.ok) {
      const json = await resp.json();
      const rate = Number(json?.rates?.CNY);
      if (Number.isFinite(rate) && rate > 0.5 && rate < 1.5) {
        return Number(rate.toFixed(4));
      }
    }
  } catch (e) {}
  return null;
}

export async function onRequestGet() {
  try {
    const [quoteRes, fxRate] = await Promise.all([
      fetchFromTencent().catch(() => fetchFromEastmoney()),
      fetchFxRate(),
    ]);

    return new Response(
      JSON.stringify({
        ok: true,
        source: quoteRes.source,
        fetched_at: nowBeijingStr(),
        fx_rate: fxRate,
        quotes: quoteRes.quotes,
      }),
      {
        status: 200,
        headers: {
          "Content-Type": "application/json; charset=utf-8",
          "Cache-Control": "no-store, max-age=0",
        },
      }
    );
  } catch (err) {
    return new Response(
      JSON.stringify({
        ok: false,
        error: String(err?.message || err || "Unknown error"),
      }),
      {
        status: 502,
        headers: {
          "Content-Type": "application/json; charset=utf-8",
          "Cache-Control": "no-store, max-age=0",
        },
      }
    );
  }
}
