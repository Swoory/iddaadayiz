/**
 * iddaadayiz — Zero-Cost Instant Telegram Command & Interactive Button Webhook (Cloudflare Workers)
 *
 * Features:
 * - Instant < 0.5s commands: /kasa, /kupon, /bulten, /gununmaclari, /karne, /yardim
 * - Interactive Live Bulletin Filter Buttons (callback_query: Üst Ligler, Yüksek Güven, 2.5 Üst / KG, MBS 1)
 * - 1-Tap Native Clipboard Copy Buttons (copy_text <= 255 chars) for K1..K5 coupons & filtered bulletin lists
 *
 * REQUIRED CLOUDFLARE WORKER SECRETS (Settings -> Variables and Secrets):
 *   - TELEGRAM_BOT_TOKEN : Your BotFather token (Secret)
 *   - TELEGRAM_CHAT_ID   : Your personal numeric Telegram chat_id (Secret)
 *   - WEBHOOK_SECRET     : Any random string to secure webhook setup/requests (Secret)
 * OPTIONAL (for zero-delay Cloudflare Cron Trigger -> GitHub workflow_dispatch):
 *   - GITHUB_PAT         : Fine-grained GitHub PAT scoped ONLY to Swoory/iddaadayiz Actions:write
 */

const REPO_RAW = "https://raw.githubusercontent.com/Swoory/iddaadayiz/main/data/public";
const GH_WORKFLOW_API = "https://api.github.com/repos/Swoory/iddaadayiz/actions/workflows/update.yml";
const SITE_COUPONS_URL = "https://swoory.github.io/iddaadayiz/#/kuponlar";
const SITE_BULLETIN_URL = "https://swoory.github.io/iddaadayiz/#/";
const PUBLIC_CHANNEL_URL = "https://t.me/iddaadayiz_tr";
const PUBLIC_BOT_URL = "https://t.me/swoory_iddaadayiz_bot";
const MAX_COPY_TEXT_LEN = 255;

// Lightweight per-user anti-spam cooldown (750ms) for public bot usage
const RATE_MAP = new Map();
function isRateLimited(userKey) {
  const now = Date.now();
  const prev = RATE_MAP.get(userKey) || 0;
  if (now - prev < 750) return true;
  if (RATE_MAP.size > 2000) RATE_MAP.clear();
  RATE_MAP.set(userKey, now);
  return false;
}

const SLOT_NAMES = {
  1: "Güvenli Çekirdek",
  2: "Dengeli Model",
  3: "Değer Fırsatı",
  4: "Gol ve Tempo",
  5: "Yüksek Güven 10+",
};

const FILTER_TITLES = {
  mbs1: "MBS 1 Tekliler",
  tier1: "Üst Ligler (Tier 1)",
  conf: "Yüksek Güven",
  goals: "2.5 Üst & KG Var",
};

const BOT_COMMANDS = [
  { command: "kasa", description: "Güncel kasa, nakit ve ROI özeti" },
  { command: "kupon", description: "Aktif kupon turu ve tek tık kopyalama" },
  { command: "bulten", description: "Canlı bülten filtreleri (Üst Ligler, Güven, Gol)" },
  { command: "gununmaclari", description: "Günün en sağlam MBS=1 tekli seçkisi" },
  { command: "karne", description: "Strateji bazlı kâr/zarar karnesi" },
];

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function truncateCopy(str) {
  const s = String(str || "").trim();
  return s.length <= MAX_COPY_TEXT_LEN ? s : `${s.slice(0, MAX_COPY_TEXT_LEN - 1).trimEnd()}…`;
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
  return `${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}`;
}

function fmtTrDate(iso) {
  const d = new Date(new Date(iso).getTime() + 3 * 3600 * 1000);
  return `${String(d.getUTCDate()).padStart(2, "0")}.${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
}

function normDc(p) {
  return String(p || "").trim().replace(/\s+ve\s+/gi, "-").replace(/\s+/g, "");
}

function shortPick(marketName, line, pick) {
  const mn = String(marketName || "").toLowerCase();
  const p = String(pick || "").trim();
  const lnMatch = line ? String(line).replace(",", ".") : (String(marketName || "").match(/([+-]?\d+(?:[.,]\d+)?|\d+:\d+)/)?.[1] || "").replace(",", ".");
  const ln = lnMatch;
  if (mn === "maç sonucu") return `MS ${p}`;
  if (mn === "çifte şans") return `ÇŞ ${normDc(p)}`;
  if (mn.includes("beraberlikte iade")) return `Ber. İade ${p}`;
  if (mn === "karşılıklı gol") return `KG ${p}`;
  if (mn.includes("1. yarı/maç sonucu")) return `İY/MS ${p.replace(/\s+/g, "")}`;
  if (mn.includes("1. yarı sonucu")) return `İY ${p}`;
  if (mn.includes("1. yarı çifte şans")) return `İY ÇŞ ${normDc(p)}`;
  if (mn.includes("1. yarı karşılıklı gol")) return `İY KG ${p}`;
  if (mn.includes("2. yarı sonucu")) return `2Y ${p}`;
  if (mn.includes("2. yarı karşılıklı gol")) return `2Y KG ${p}`;
  if (mn.includes("2. yarı") && mn.includes("alt")) return `2Y ${ln} ${p}`.trim();
  if (mn.includes("ev sahibi") && mn.includes("alt")) return `Ev ${ln} ${p}`.trim();
  if (mn.includes("deplasman") && mn.includes("alt")) return `Dep ${ln} ${p}`.trim();
  if (mn.includes("1. yarı") && mn.includes("alt")) return `İY ${ln} ${p}`.trim();
  if (mn.includes("handikap")) {
    const pref = mn.includes("asya") ? "Asya Hnd" : "Hnd";
    return ln ? `${pref} (${ln}) ${p}` : `${pref} ${p}`;
  }
  const veParts = p.split(/\s+ve\s+/i);
  if (veParts.length === 2) {
    const [a, b] = [veParts[0].trim(), veParts[1].trim()];
    if (mn.includes("maç sonucu") && mn.includes("alt")) return `MS ${a} & ${ln} ${b}`.trim();
    if (mn.includes("maç sonucu") && mn.includes("karşılıklı gol")) return `MS ${a} & KG ${b}`;
    if (mn.includes("çifte şans") && mn.includes("alt")) return `ÇŞ ${normDc(a)} & ${ln} ${b}`.trim();
    if (mn.includes("çifte şans") && mn.includes("karşılıklı gol")) return `ÇŞ ${normDc(a)} & KG ${b}`;
    if (mn.includes("karşılıklı gol")) return `${ln} ${a} & KG ${b}`.trim();
  }
  if (mn.startsWith("alt/üst") || mn.startsWith("altı/üstü")) {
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

function defaultReplyMarkup() {
  return {
    inline_keyboard: [
      [
        { text: "🏆 Üst Ligler", callback_data: "bf_new:tier1" },
        { text: "🔥 Yüksek Güven", callback_data: "bf_new:conf" },
        { text: "⚽ 2.5 Üst / KG", callback_data: "bf_new:goals" },
      ],
      [
        { text: "📢 Telegram Kanalı", url: PUBLIC_CHANNEL_URL },
        { text: "Kuponları Sitede Aç", url: SITE_COUPONS_URL },
      ],
    ],
  };
}

function buildCouponCopyText(c) {
  const name = SLOT_NAMES[c.slot] || `Kupon ${c.slot}`;
  const odds = Number(c.effective_total_odds).toFixed(2);
  const stake = fmtTL(c.stake_tl);
  const legs = c.legs || [];

  const t1 = [
    `K${c.slot} ${name} (Oran ${odds} | ${stake})`,
    ...legs.map((l) => `• ${fmtTrTime(l.kickoff_utc)} ${l.home_team}-${l.away_team}: ${shortPick(l.market_name, l.line, l.pick)} (${Number(l.odds_iddaa).toFixed(2)})`),
  ].join("\n");
  if (t1.length <= MAX_COPY_TEXT_LEN) return t1;

  const t2 = [
    `K${c.slot} ${name} (${odds} | ${stake})`,
    ...legs.map((l) => `${fmtTrTime(l.kickoff_utc)} ${String(l.home_team || "").slice(0, 12).trim()}-${String(l.away_team || "").slice(0, 12).trim()} ${shortPick(l.market_name, l.line, l.pick)} ${Number(l.odds_iddaa).toFixed(2)}`),
  ].join("\n");
  if (t2.length <= MAX_COPY_TEXT_LEN) return t2;

  const t3 = [
    `K${c.slot} (${odds}|${stake})`,
    ...legs.map((l) => `${String(l.home_team || "").slice(0, 9).trim()}-${String(l.away_team || "").slice(0, 9).trim()} ${shortPick(l.market_name, l.line, l.pick)} ${Number(l.odds_iddaa).toFixed(2)}`),
  ].join("\n");
  return truncateCopy(t3);
}

function couponReplyMarkup(coupons) {
  const rows = [];
  const sorted = [...(coupons || [])].sort((a, b) => (a.slot || 0) - (b.slot || 0));
  const copyBtns = sorted.map((c) => ({
    text: `📋 K${c.slot} Kopyala`,
    copy_text: { text: buildCouponCopyText(c) },
  }));
  for (let i = 0; i < copyBtns.length; i += 3) {
    rows.push(copyBtns.slice(i, i + 3));
  }
  rows.push([
    { text: "🏆 Üst Ligler", callback_data: "bf_new:tier1" },
    { text: "🔥 Yüksek Güven", callback_data: "bf_new:conf" },
    { text: "⚽ 2.5 Üst / KG", callback_data: "bf_new:goals" },
  ]);
  rows.push([{ text: "Kuponları Sitede Aç", url: SITE_COUPONS_URL }]);
  return { inline_keyboard: rows };
}

function buildBulletinCopyText(picks, filterKey) {
  const title = FILTER_TITLES[filterKey] || "Bülten";
  const lines = [`iddaadayiz · ${title}`];
  for (const p of picks) {
    lines.push(`• ${fmtTrTime(p.kickoff_utc)} ${p.home_team}-${p.away_team}: ${p.short_pick} (${Number(p.odds_iddaa).toFixed(2)})`);
  }
  return truncateCopy(lines.join("\n"));
}

function bulletinReplyMarkup(picks, activeFilter) {
  const lbl = (key, text) => (key === activeFilter ? `• ${text}` : text);
  const rows = [
    [
      { text: lbl("mbs1", "🎯 MBS 1"), callback_data: "bf_edit:mbs1" },
      { text: lbl("tier1", "🏆 Üst Ligler"), callback_data: "bf_edit:tier1" },
    ],
    [
      { text: lbl("conf", "🔥 Yüksek Güven"), callback_data: "bf_edit:conf" },
      { text: lbl("goals", "⚽ 2.5 Üst / KG"), callback_data: "bf_edit:goals" },
    ],
  ];
  const bottom = [];
  if (picks.length > 0) {
    bottom.push({
      text: "📋 Listeyi Kopyala",
      copy_text: { text: buildBulletinCopyText(picks, activeFilter) },
    });
  }
  bottom.push({ text: "Bülteni Sitede Aç", url: SITE_BULLETIN_URL });
  rows.push(bottom);
  return { inline_keyboard: rows };
}

function stripCopyButtons(markup) {
  return {
    inline_keyboard: (markup?.inline_keyboard || [])
      .map((row) => row.filter((b) => !b.copy_text))
      .filter((row) => row.length > 0),
  };
}

async function sendHtml(token, chatId, text, replyMarkup = defaultReplyMarkup()) {
  const payload = {
    chat_id: chatId,
    text,
    parse_mode: "HTML",
    disable_web_page_preview: true,
    reply_markup: replyMarkup,
  };
  let resp = await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (resp.status === 400) {
    const errText = await resp.text();
    if (errText.toLowerCase().includes("copy_text")) {
      payload.reply_markup = stripCopyButtons(replyMarkup);
      resp = await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
    }
  }
  return resp;
}

async function editHtml(token, chatId, messageId, text, replyMarkup) {
  const payload = {
    chat_id: chatId,
    message_id: messageId,
    text,
    parse_mode: "HTML",
    disable_web_page_preview: true,
    reply_markup: replyMarkup,
  };
  let resp = await fetch(`https://api.telegram.org/bot${token}/editMessageText`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (resp.status === 400) {
    const errText = await resp.text();
    if (errText.toLowerCase().includes("copy_text")) {
      payload.reply_markup = stripCopyButtons(replyMarkup);
      resp = await fetch(`https://api.telegram.org/bot${token}/editMessageText`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
    }
  }
  return resp;
}

async function answerCallback(token, callbackQueryId, text = "", url = "") {
  const payload = { callback_query_id: callbackQueryId };
  if (text) payload.text = text;
  if (url) payload.url = url;
  let resp = await fetch(`https://api.telegram.org/bot${token}/answerCallbackQuery`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (url && resp.status === 400) {
    await fetch(`https://api.telegram.org/bot${token}/answerCallbackQuery`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        callback_query_id: callbackQueryId,
        text: text || "Canlı filtreler için bota geçin: @swoory_iddaadayiz_bot",
      }),
    });
  }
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

function matchFavProfile(m) {
  const ms = (m.markets || []).find((mk) => mk.market_key === "1_1" && mk.status === "PREDICTED");
  if (!ms) return { fav: null, heavy: null, strong: false };
  let o1 = null, o0 = null, o2 = null, p1 = 0, p2 = 0;
  for (const o of ms.outcomes || []) {
    const n = String(o.name || "").toLowerCase();
    if (n === "1") { p1 = Number(o.p_model || 0); if (o.is_tradable && o.odds_iddaa > 1) o1 = Number(o.odds_iddaa); }
    else if (n === "0" || n === "x") { if (o.is_tradable && o.odds_iddaa > 1) o0 = Number(o.odds_iddaa); }
    else if (n === "2") { p2 = Number(o.p_model || 0); if (o.is_tradable && o.odds_iddaa > 1) o2 = Number(o.odds_iddaa); }
  }
  let heavy = null;
  if ((o1 && o1 <= 1.35) || p1 >= 0.70 || (!o1 && o2 && o2 >= 6.50) || (o2 && o2 >= 8.50 && o0 && o0 >= 5.0)) heavy = "1";
  else if ((o2 && o2 <= 1.35) || p2 >= 0.70 || (!o2 && o1 && o1 >= 6.50) || (o1 && o1 >= 8.50 && o0 && o0 >= 5.0)) heavy = "2";
  let fav = heavy;
  if (!fav) {
    if ((p1 >= 0.47 && p1 >= p2 + 0.11) || (o1 && o1 <= 1.85) || (!o1 && o2 && o2 >= 4.0)) fav = "1";
    else if ((p2 >= 0.47 && p2 >= p1 + 0.11) || (o2 && o2 <= 1.85) || (!o2 && o1 && o1 >= 4.0)) fav = "2";
  }
  const favOdd = fav === "1" ? o1 : fav === "2" ? o2 : null;
  return { fav, heavy, strong: Boolean(heavy || (favOdd && favOdd <= 1.58)) };
}

function selectFilteredBulletin(snap, filterKey, maxItems = null) {
  const fk = FILTER_TITLES[filterKey] ? filterKey : "tier1";
  const limit = maxItems ?? (fk === "conf" ? 10 : 5);
  const now = Date.now();
  const minKo = now + 5 * 60 * 1000;

  const collect = (hours) => {
    const maxKo = now + hours * 3600 * 1000;
    const picks = [];

    for (const m of snap.matches || []) {
      if (m.status !== "READY" && m.status !== "PARTIAL") continue;
      const ko = new Date(m.kickoff_utc).getTime();
      if (ko <= minKo || ko > maxKo) continue;
      if (fk === "tier1" && m.tier !== 1) continue;

      const fp = matchFavProfile(m);
      let best = null;

      for (const mk of m.markets || []) {
        if (mk.status !== "PREDICTED" || mk.confidence_score == null || mk.divergence_note) continue;
        if (fk === "mbs1" && mk.mbc !== 1) continue;

        const key = mk.market_key;
        if (fk === "goals" && !["2_101", "2_89", "2_700"].includes(key)) continue;
        if (fk === "conf" && !["1_1", "2_92", "2_101", "2_89"].includes(key)) continue;
        if ((fk === "mbs1" || fk === "tier1") && !["1_1", "2_92", "2_101", "2_89", "2_603", "2_604", "2_7"].includes(key)) continue;

        const tradable = (mk.outcomes || []).filter((o) => o.is_tradable && o.odds_iddaa > 1 && o.p_model != null);
        if (tradable.length < 2) continue;
        const rawSum = tradable.reduce((s, o) => s + 1 / Number(o.odds_iddaa), 0);
        const pSum = tradable.reduce((s, o) => s + Number(o.p_model), 0);
        if (rawSum <= 0 || pSum <= 0.15) continue;
        if (fk === "mbs1" && rawSum > 1.195) continue;

        for (const o of tradable) {
          if (o.name !== mk.primary_pick) continue;
          const odd = Number(o.odds_iddaa);
          const p = Number(o.p_model);
          const ev = p * odd - 1;
          const pMkt = ((1 / odd) / rawSum) * pSum;
          const devigEdge = p - pMkt;
          const lowName = String(o.name || "").toLowerCase();
          const isUnder = lowName.includes("alt");
          const lineNum = mk.line ? Number(String(mk.line).replace(",", ".")) : null;

          if (fk === "goals") {
            if (isUnder || lowName.includes("yok")) continue;
            if (key === "2_101" && lineNum !== 2.5) continue;
            if (odd < 1.32 || odd > 2.35 || p < 0.54 || ev < -0.095) continue;
          } else if (fk === "conf") {
            if (odd < 1.18 || odd > 2.35 || p < 0.54 || devigEdge < -0.06 || ev < -0.16) continue;
          } else if (fk === "tier1") {
            if (odd < 1.28 || odd > 2.45 || p < 0.50 || ev < -0.105) continue;
          } else {
            if (odd < 1.30 || odd > 2.30 || p < 0.56 || ev < -0.085) continue;
          }

          if (key === "2_101" && isUnder && lineNum != null && lineNum >= 3.5) continue;
          if ((fp.heavy || fp.strong) && isUnder) continue;
          if (key === "2_603" && (isUnder || fp.fav === "2")) continue;
          if (key === "2_604" && (isUnder || fp.fav === "1")) continue;
          if (fp.strong && (key === "2_89" || key === "2_700") && lowName.includes("var")) continue;

          let score;
          if (fk === "conf") score = Number(mk.confidence_score) * 2 + p * 100;
          else if (fk === "goals") score = p * 1.25 + Math.min(0.10, devigEdge) * 1.4 + (m.tier === 1 ? 0.04 : 0);
          else score = (Number(mk.confidence_score) / 100) * 0.6 + p * 1.15 + Math.min(0.10, devigEdge) * 1.4 + (m.tier === 1 ? 0.04 : 0);

          if (!best || score > best.score) {
            const statParts = [];
            if (m.home_power?.elo_overall && m.away_power?.elo_overall) {
              statParts.push(`Elo ${Math.round(m.home_power.elo_overall)}–${Math.round(m.away_power.elo_overall)}`);
            }
            if (m.home_last5_all?.avg_goals_for != null && m.away_last5_all?.avg_goals_for != null) {
              statParts.push(`Son 5 gol ${Number(m.home_last5_all.avg_goals_for).toFixed(1)}–${Number(m.away_last5_all.avg_goals_for).toFixed(1)}`);
            }
            best = {
              score,
              kickoff_utc: m.kickoff_utc,
              league_name: m.league_name,
              home_team: m.home_team,
              away_team: m.away_team,
              short_pick: shortPick(mk.market_name, mk.line, o.name),
              odds_iddaa: odd,
              p_model: p,
              confidence_score: Number(mk.confidence_score),
              stat_note: statParts.join(" · "),
            };
          }
        }
      }
      if (best) picks.push(best);
    }
    picks.sort((a, b) => b.score - a.score);
    return picks.slice(0, limit);
  };

  let res = collect(fk === "mbs1" ? 28 : 48);
  if (res.length < limit) res = collect(72);
  return res;
}

function renderFilteredBulletin(picks, filterKey) {
  const title = FILTER_TITLES[filterKey] || "Bülten";
  const trDate = fmtTrDate(new Date().toISOString());
  if (!picks.length) {
    return `<b>iddaadayiz · ${esc(title)}</b> · ${trDate}\n\n<i>Bu filtreye uyan yaklaşan maç bulunmuyor. Diğer filtreleri deneyebilirsin.</i>`;
  }
  const sub = filterKey === "mbs1"
    ? `Tek maç oynanabilen en yüksek değerli ${picks.length} seçim`
    : `Filtrelenen en güçlü ${picks.length} maç`;
  const blocks = picks.map((p, idx) => {
    const confTxt = filterKey === "conf" ? ` · Güven <b>${p.confidence_score}</b>` : "";
    const meta = p.stat_note ? `${esc(p.league_name)} · ${esc(p.stat_note)}` : esc(p.league_name);
    return (
      `<blockquote><b>${idx + 1} · ${esc(p.home_team)} – ${esc(p.away_team)}</b>  <code>${fmtTrDate(p.kickoff_utc)} ${fmtTrTime(p.kickoff_utc)}</code>\n` +
      `<b>${esc(p.short_pick)}</b> · ${Number(p.odds_iddaa).toFixed(2)} · Model <b>%${Math.round(p.p_model * 100)}</b>${confTxt}\n` +
      `<i>${meta}</i></blockquote>`
    );
  });
  return `<b>iddaadayiz · ${esc(title)}</b> · ${trDate}\n${sub}\n\n${blocks.join("\n\n")}`;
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

    // 1-click webhook + command menu setup route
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
          allowed_updates: ["message", "callback_query"],
        }),
      });
      await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/setMyCommands`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ commands: BOT_COMMANDS }),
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

    // 1. Handle interactive Live Bulletin Filter button clicks (strictly private DM; NEVER post/edit public channel!)
    if (update?.callback_query) {
      const cb = update.callback_query;
      const fromId = String(cb.from?.id ?? "");
      const chatId = String(cb.message?.chat?.id ?? "");
      const cbChatType = String(cb.message?.chat?.type ?? "");
      if (!chatId) {
        return new Response("OK", { status: 200 });
      }
      const data = String(cb.data ?? "");
      if (cbChatType && cbChatType !== "private" && chatId !== String(env.TELEGRAM_CHAT_ID || "")) {
        const rawFk = data.includes(":") ? data.split(":")[1] : "tier1";
        const fk = FILTER_TITLES[rawFk] ? rawFk : "tier1";
        await answerCallback(env.TELEGRAM_BOT_TOKEN, cb.id, "", `${PUBLIC_BOT_URL}?start=bf_${fk}`);
        return new Response("OK", { status: 200 });
      }
      if (fromId && isRateLimited(`cb:${fromId}`)) {
        await answerCallback(env.TELEGRAM_BOT_TOKEN, cb.id);
        return new Response("OK", { status: 200 });
      }
      if (data.startsWith("bf_new:") || data.startsWith("bf_edit:")) {
        const isEdit = data.startsWith("bf_edit:");
        const filterKey = data.split(":")[1] || "tier1";
        try {
          const snap = await fetchJson("snapshot.json");
          const limit = filterKey === "conf" ? 10 : 5;
          const picks = selectFilteredBulletin(snap, filterKey, limit);
          const htmlText = renderFilteredBulletin(picks, filterKey);
          const markup = bulletinReplyMarkup(picks, filterKey);
          if (isEdit && cb.message?.message_id) {
            await editHtml(env.TELEGRAM_BOT_TOKEN, chatId, cb.message.message_id, htmlText, markup);
          } else {
            await sendHtml(env.TELEGRAM_BOT_TOKEN, chatId, htmlText, markup);
          }
          await answerCallback(env.TELEGRAM_BOT_TOKEN, cb.id);
        } catch (err) {
          await answerCallback(env.TELEGRAM_BOT_TOKEN, cb.id, "Bülten yüklenemedi");
        }
      } else {
        await answerCallback(env.TELEGRAM_BOT_TOKEN, cb.id);
      }
      return new Response("OK", { status: 200 });
    }

    // 2. Ignore channel_post echoes; answer slash commands from any private chat user
    const msg = update?.message;
    const chatId = String(msg?.chat?.id ?? "");
    const chatType = String(msg?.chat?.type ?? "");
    if (!chatId || (chatType && chatType !== "private" && chatId !== String(env.TELEGRAM_CHAT_ID || ""))) {
      return new Response("OK", { status: 200 });
    }
    if (isRateLimited(`msg:${chatId}`)) {
      return new Response("OK", { status: 200 });
    }

    const text = String(msg?.text ?? "").trim();
    if (!text.startsWith("/")) return new Response("OK", { status: 200 });
    const cmd = text.split(/\s+/)[0].split("@")[0].toLowerCase();

    try {
      if (cmd === "/kasa") {
        const b = await fetchJson("bankroll.json");
        await sendHtml(env.TELEGRAM_BOT_TOKEN, chatId, renderKasa(b), defaultReplyMarkup());
      } else if (cmd === "/kupon") {
        const b = await fetchJson("bankroll.json");
        const active = b.active_coupons || [];
        const markup = active.length ? couponReplyMarkup(active) : defaultReplyMarkup();
        await sendHtml(env.TELEGRAM_BOT_TOKEN, chatId, renderKupon(b), markup);
      } else if (cmd === "/bulten" || cmd === "/gununmaclari") {
        const fk = cmd === "/gununmaclari" ? "mbs1" : "tier1";
        const s = await fetchJson("snapshot.json");
        const picks = selectFilteredBulletin(s, fk, 5);
        await sendHtml(env.TELEGRAM_BOT_TOKEN, chatId, renderFilteredBulletin(picks, fk), bulletinReplyMarkup(picks, fk));
      } else if (cmd === "/karne") {
        const b = await fetchJson("bankroll.json");
        await sendHtml(env.TELEGRAM_BOT_TOKEN, chatId, renderKarne(b), defaultReplyMarkup());
      } else if (cmd === "/start" || cmd === "/yardim" || cmd === "/help") {
        const startArg = (text.split(/\s+/)[1] || "").toLowerCase();
        if (cmd === "/start" && startArg.startsWith("bf_")) {
          const rawFk = startArg.slice(3);
          const fk = FILTER_TITLES[rawFk] ? rawFk : "tier1";
          const limit = fk === "conf" ? 10 : 5;
          const s = await fetchJson("snapshot.json");
          const picks = selectFilteredBulletin(s, fk, limit);
          await sendHtml(env.TELEGRAM_BOT_TOKEN, chatId, renderFilteredBulletin(picks, fk), bulletinReplyMarkup(picks, fk));
        } else {
          await sendHtml(
            env.TELEGRAM_BOT_TOKEN,
            chatId,
            "<b>iddaadayiz Bot Komutları</b>\n\n<blockquote>/kasa — Güncel kasa, nakit ve ROI\n/kupon — Aktif kombine kuponlar ve tek tık kopyalama\n/bulten — Canlı bülten filtreleri (Üst Ligler, Güven, Gol)\n/gununmaclari — Günün MBS=1 teklileri\n/karne — Strateji kâr/zarar karnesi</blockquote>\n\nOtomatik kupon yayınları için <b>@iddaadayiz_tr</b> kanalına katılabilirsin.",
            defaultReplyMarkup()
          );
        }
      }
    } catch (err) {
      await sendHtml(env.TELEGRAM_BOT_TOKEN, chatId, `⚠️ Veri okunamadı: ${esc(err?.message || err)}`, defaultReplyMarkup());
    }

    return new Response("OK", { status: 200 });
  },

  async scheduled(event, env, ctx) {
    if (!env.GITHUB_PAT) {
      console.log("GITHUB_PAT not set — skipping workflow_dispatch (native GitHub cron active)");
      return;
    }

    const headers = {
      Authorization: `Bearer ${env.GITHUB_PAT}`,
      Accept: "application/vnd.github+json",
      "Content-Type": "application/json",
      "User-Agent": "iddaadayiz-cloudflare-cron",
      "X-GitHub-Api-Version": "2022-11-28",
    };

    try {
      // Smart de-duplication: skip if update.yml is already queued/running or finished < 40 min ago
      const runsResp = await fetch(`${GH_WORKFLOW_API}/runs?per_page=3`, { headers });
      if (runsResp.ok) {
        const runsData = await runsResp.json();
        const nowMs = Date.now();
        for (const run of runsData.workflow_runs || []) {
          if (run.status === "in_progress" || run.status === "queued") {
            console.log(`Skipping dispatch: run ${run.id} is already ${run.status}`);
            return;
          }
          const updatedMs = new Date(run.updated_at || run.created_at || 0).getTime();
          if (run.conclusion === "success" && nowMs - updatedMs < 40 * 60 * 1000) {
            console.log(`Skipping dispatch: recent successful run ${run.id} completed < 40m ago`);
            return;
          }
        }
      }

      const utcHour = new Date(event?.scheduledTime || Date.now()).getUTCHours();
      const mode = utcHour >= 4 && utcHour < 9 ? "full" : "refresh";

      const dispResp = await fetch(`${GH_WORKFLOW_API}/dispatches`, {
        method: "POST",
        headers,
        body: JSON.stringify({ ref: "main", inputs: { mode } }),
      });
      console.log(`Dispatched update.yml (mode=${mode}) -> HTTP ${dispResp.status}`);
    } catch (err) {
      console.error("Cloudflare cron dispatch error:", err?.message || err);
    }
  },
};
