/**
 * iddaadayiz — Zero-Cost Instant Telegram Command Webhook (Cloudflare Workers)
 *
 * Responds in < 0.5s 24/7 to /kasa, /kupon, /gununmaclari, /karne, /yardim
 * by reading live public JSON artifacts from GitHub (Swoory/iddaadayiz).
 *
 * REQUIRED CLOUDFLARE WORKER SECRETS (Settings -> Variables and Secrets):
 *   - TELEGRAM_BOT_TOKEN : Your BotFather token (Secret)
 *   - TELEGRAM_CHAT_ID   : Your personal numeric Telegram chat_id (Secret)
 *   - WEBHOOK_SECRET     : Any random string to secure webhook setup/requests (Secret)
 *
 * Zero secrets are ever stored in source code.
 */

const REPO_RAW = "https://raw.githubusercontent.com/Swoory/iddaadayiz/main/data/public";
const SITE_URL = "https://swoory.github.io/iddaadayiz/#/kuponlar";

const SLOT_NAMES = {
  1: "Güvenli Çekirdek",
  2: "Dengeli Model",
  3: "Değer Fırsatı",
  4: "Gol ve Tempo",
  5: "Yüksek Oran",
};

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function fmtTL(amount, signed = false) {
  const val = Number(amount || 0);
  const abs = Math.abs(val);
  const isWhole = Math.abs(abs - Math.round(abs)) < 1e-6;
  const formatted = isWhole
    ? Math.round(abs).toLocaleString("tr-TR")
    : abs.toLocaleString("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (val < -1e-9) return `-${formatted} TL`;
  if (signed && val > 1e-9) return `+${formatted} TL`;
  return `${formatted} TL`;
}

function fmtTrTime(iso) {
  const d = new Date(new Date(iso).getTime() + 3 * 3600 * 1000);
  const hh = String(d.getUTCHours()).padStart(2, "0");
  const mm = String(d.getUTCMinutes()).padStart(2, "0");
  return `${hh}:${mm}`;
}

function fmtTrDate(iso) {
  const d = new Date(new Date(iso).getTime() + 3 * 3600 * 1000);
  const dd = String(d.getUTCDate()).padStart(2, "0");
  const mm = String(d.getUTCMonth() + 1).padStart(2, "0");
  return `${dd}.${mm}`;
}

function shortPick(marketName, line, pick) {
  const mn = String(marketName || "").toLowerCase();
  const p = String(pick || "").trim();
  const ln = line ? String(line).replace(",", ".") : "";
  if (mn === "maç sonucu") return `MS ${p}`;
  if (mn === "çifte şans") return `ÇŞ ${p.replace(/\s+ve\s+/gi, "-")}`;
  if (mn === "karşılıklı gol") return `KG ${p}`;
  if (mn.includes("ev sahibi") && mn.includes("alt")) return `Ev ${ln} ${p}`.trim();
  if (mn.includes("deplasman") && mn.includes("alt")) return `Dep ${ln} ${p}`.trim();
  if (mn.includes("1. yarı") && mn.includes("alt")) return `İY ${ln} ${p}`.trim();
  if (mn.startsWith("alt/üst") || mn.startsWith("altı/üstü")) {
    if (mn.includes("karşılıklı gol") && /\sve\s/i.test(p)) {
      const [a, b] = p.split(/\s+ve\s+/i);
      return `${ln} ${a.trim()} & KG ${b.trim()}`.trim();
    }
    return `${ln} ${p}`.trim();
  }
  return `${marketName}: ${p}`;
}

async function fetchJson(filename) {
  const resp = await fetch(`${REPO_RAW}/${filename}`, {
    cf: { cacheTtl: 60, cacheEverything: true },
  });
  if (!resp.ok) throw new Error(`GitHub fetch failed (${filename}): ${resp.status}`);
  return resp.json();
}

async function sendHtml(token, chatId, text) {
  await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      chat_id: chatId,
      text,
      parse_mode: "HTML",
      disable_web_page_preview: true,
      reply_markup: {
        inline_keyboard: [[{ text: "Kuponları Sitede Aç ↗", url: SITE_URL }]],
      },
    }),
  });
}

function renderKasa(b) {
  const rec = `${b.won_coupons_count}G ${b.lost_coupons_count}M${b.void_coupons_count > 0 ? ` ${b.void_coupons_count}İ` : ""}`;
  const pot = (b.active_coupons || []).reduce((s, c) => s + Number(c.potential_payout_tl || 0), 0);
  return (
    `<b>iddaadayiz · Kasa Özeti</b>\n\n` +
    `<blockquote>Toplam Kasa: <b>${fmtTL(b.total_equity_tl)}</b>\n` +
    `Nakit: <b>${fmtTL(b.available_balance_tl)}</b> · Oyunda: <b>${fmtTL(b.reserved_in_open_coupons_tl)}</b>\n` +
    `Net Kâr/Zarar: <b>${fmtTL(b.realized_pnl_tl, true)}</b> <i>(${Number(b.roi_pct) >= 0 ? "+" : ""}${Number(b.roi_pct).toFixed(1)}%)</i>\n` +
    `Skor: <b>${rec}</b> · Aktif Tur: <b>#${b.current_round_id}</b> (${b.open_coupons_count} kupon)\n` +
    `Açık Olası Dönüş: <b>${fmtTL(pot)}</b></blockquote>`
  );
}

function renderKupon(b) {
  const active = b.active_coupons || [];
  if (!active.length) {
    return "<b>iddaadayiz</b>\nŞu an açık kupon bulunmuyor; yeni bülten bekleniyor.";
  }
  const pot = active.reduce((s, c) => s + Number(c.potential_payout_tl || 0), 0);
  const header =
    `<b>iddaadayiz · Tur #${b.current_round_id}</b>\n` +
    `Kasa <b>${fmtTL(b.total_equity_tl)}</b> · Kupon <b>${fmtTL(b.reserved_in_open_coupons_tl)}</b> · Olası <b>${fmtTL(pot)}</b>`;

  const blocks = active.map((c) => {
    const anyLost = c.status === "LOST" || (c.legs || []).some((l) => l.status === "LOST");
    const badge = c.status === "WON" ? "✅ " : c.status === "VOID" ? "⚪ " : anyLost ? "❌ " : "";
    const title = `${c.slot} · ${SLOT_NAMES[c.slot] || c.title}`;
    const legs = (c.legs || []).map((l) => {
      const sp = esc(shortPick(l.market_name, l.line, l.pick));
      if (l.status === "PENDING") {
        return `<code>${fmtTrDate(l.kickoff_utc)} ${fmtTrTime(l.kickoff_utc)}</code>  ${esc(l.home_team)} – ${esc(l.away_team)}\n<b>${sp}</b> · ${Number(l.odds_iddaa).toFixed(2)} <i>(%${Math.round(l.p_model * 100)})</i>`;
      }
      const ic = l.status === "WON" ? "✅" : l.status === "LOST" ? "❌" : "⚪";
      const sc = l.ft_score ? ` <code>${esc(l.ft_score)}</code>` : "";
      return `${ic} ${esc(l.home_team)} – ${esc(l.away_team)}${sc}\n<b>${sp}</b> · ${Number(l.odds_iddaa).toFixed(2)}`;
    });
    return `<blockquote>${badge}<b>${esc(title)}</b>\nOran <b>${Number(c.effective_total_odds).toFixed(2)}</b> · ${fmtTL(c.stake_tl)} → <b>${fmtTL(c.potential_payout_tl)}</b>\n\n${legs.join("\n\n")}</blockquote>`;
  });
  return `${header}\n\n${blocks.join("\n\n")}`;
}

function renderGununMaclari(snap) {
  const now = Date.now();
  const minKo = now + 10 * 60 * 1000;
  const maxKo = now + 28 * 3600 * 1000;
  const picks = [];

  for (const m of snap.matches || []) {
    if (m.status !== "READY" && m.status !== "PARTIAL") continue;
    const ko = new Date(m.kickoff_utc).getTime();
    if (ko <= minKo || ko > maxKo) continue;
    let best = null;
    for (const mk of m.markets || []) {
      if (mk.status !== "PREDICTED" || mk.mbc !== 1 || mk.divergence_note) continue;
      if (!["1_1", "2_92", "2_101", "2_89"].includes(mk.market_key)) continue;
      for (const o of mk.outcomes || []) {
        if (!o.is_tradable || !o.odds_iddaa || !o.p_model || o.name !== mk.primary_pick) continue;
        if (o.p_model < 0.57 || o.odds_iddaa < 1.32 || o.odds_iddaa > 2.25) continue;
        const ev = o.p_model * o.odds_iddaa - 1;
        if (ev < -0.075) continue;
        const score = o.p_model * 1.2 + ev + (m.tier === 1 ? 0.05 : 0);
        if (!best || score > best.score) {
          best = { score, m, mk, o };
        }
      }
    }
    if (best) picks.push(best);
  }
  picks.sort((a, b) => b.score - a.score);
  const top = picks.slice(0, 3);
  if (!top.length) {
    return "<b>iddaadayiz · Günün Teklileri (MBS 1)</b>\nÖnümüzdeki 28 saatte yüksek değerli MBS=1 tekli fırsatı bulunmuyor.";
  }
  const blocks = top.map(({ m, mk, o }, idx) => {
    const sp = esc(shortPick(mk.market_name, mk.line, o.name));
    return `<blockquote><b>${idx + 1} · ${esc(m.home_team)} – ${esc(m.away_team)}</b>  <code>${fmtTrTime(m.kickoff_utc)}</code>\n<b>${sp}</b> · ${Number(o.odds_iddaa).toFixed(2)} · Model <b>%${Math.round(o.p_model * 100)}</b>\n<i>${esc(m.league_name)}</i></blockquote>`;
  });
  return `<b>iddaadayiz · Günün Teklileri (MBS 1)</b>\n\n${blocks.join("\n\n")}`;
}

function renderKarne(b) {
  const settled = b.settled_coupons || [];
  const header =
    `<b>iddaadayiz · Strateji & Kasa Karnesi</b>\n` +
    `Kasa <b>${fmtTL(b.initial_bankroll_tl)} → ${fmtTL(b.total_equity_tl)}</b>\n` +
    `Net <b>${fmtTL(b.realized_pnl_tl, true)}</b> <i>(${Number(b.roi_pct) >= 0 ? "+" : ""}${Number(b.roi_pct).toFixed(1)}%)</i> · <b>${b.won_coupons_count}G ${b.lost_coupons_count}M</b>`;

  const lines = ["<b>Strateji Performansı</b>"];
  for (let slot = 1; slot <= 5; slot++) {
    const sc = settled.filter((c) => c.slot === slot);
    if (!sc.length) continue;
    const staked = sc.reduce((s, c) => s + Number(c.stake_tl || 0), 0);
    const ret = sc.reduce((s, c) => s + Number(c.payout_tl || 0), 0);
    const net = ret - staked;
    const roi = staked > 0 ? (net / staked) * 100 : 0;
    const won = sc.filter((c) => c.status === "WON").length;
    const badge = net > 0 ? "✅" : Math.abs(net) < 1e-6 ? "⚪" : "❌";
    lines.push(`${badge} <b>${slot} · ${SLOT_NAMES[slot]}</b>\n   ${won}/${sc.length} tuttu · <b>${fmtTL(net, true)}</b> <i>(${roi >= 0 ? "+" : ""}${roi.toFixed(1)}%)</i>`);
  }
  if (lines.length === 1) lines.push("<i>Henüz sonuçlanan kupon bulunmuyor.</i>");
  return `${header}\n\n<blockquote>${lines.join("\n")}</blockquote>`;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    // Optional 1-click webhook setup route: GET /setup-webhook?secret=YOUR_WEBHOOK_SECRET
    if (request.method === "GET" && url.pathname === "/setup-webhook") {
      if (!env.WEBHOOK_SECRET || url.searchParams.get("secret") !== env.WEBHOOK_SECRET) {
        return new Response("Unauthorized", { status: 401 });
      }
      const webhookUrl = `${url.origin}/webhook`;
      const tgResp = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/setWebhook`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: webhookUrl,
          secret_token: env.WEBHOOK_SECRET,
          allowed_updates: ["message"],
        }),
      });
      return new Response(await tgResp.text(), { headers: { "Content-Type": "application/json" } });
    }

    if (request.method !== "POST" || url.pathname !== "/webhook") {
      return new Response("iddaadayiz Telegram Worker OK", { status: 200 });
    }

    if (env.WEBHOOK_SECRET) {
      const hdr = request.headers.get("X-Telegram-Bot-Api-Secret-Token");
      if (hdr !== env.WEBHOOK_SECRET) {
        return new Response("Forbidden", { status: 403 });
      }
    }

    const update = await request.json();
    const msg = update?.message;
    const chatId = String(msg?.chat?.id ?? "");
    if (!chatId || chatId !== String(env.TELEGRAM_CHAT_ID)) {
      return new Response("OK", { status: 200 });
    }

    const text = String(msg?.text ?? "").trim();
    if (!text.startsWith("/")) return new Response("OK", { status: 200 });
    const cmd = text.split(/\s+/)[0].split("@")[0].toLowerCase();

    try {
      if (cmd === "/kasa") {
        const b = await fetchJson("bankroll.json");
        await sendHtml(env.TELEGRAM_BOT_TOKEN, chatId, renderKasa(b));
      } else if (cmd === "/kupon") {
        const b = await fetchJson("bankroll.json");
        await sendHtml(env.TELEGRAM_BOT_TOKEN, chatId, renderKupon(b));
      } else if (cmd === "/gununmaclari") {
        const s = await fetchJson("snapshot.json");
        await sendHtml(env.TELEGRAM_BOT_TOKEN, chatId, renderGununMaclari(s));
      } else if (cmd === "/karne") {
        const b = await fetchJson("bankroll.json");
        await sendHtml(env.TELEGRAM_BOT_TOKEN, chatId, renderKarne(b));
      } else if (cmd === "/start" || cmd === "/yardim" || cmd === "/help") {
        await sendHtml(
          env.TELEGRAM_BOT_TOKEN,
          chatId,
          "<b>iddaadayiz Bot Komutları</b>\n\n<blockquote>/kasa — Güncel kasa, nakit ve ROI\n/kupon — Aktif kombine kuponlar\n/gununmaclari — Günün MBS=1 teklileri\n/karne — Strateji kâr/zarar karnesi</blockquote>"
        );
      }
    } catch (err) {
      await sendHtml(env.TELEGRAM_BOT_TOKEN, chatId, `⚠️ Veri okunamadı: ${esc(err?.message || err)}`);
    }

    return new Response("OK", { status: 200 });
  },
};
