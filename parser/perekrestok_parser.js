(() => {
  const X5 = "https://x5m.x5.ru/tcx/api";
  const API = `${X5}/catalog`;
  const SITE = "https://www.perekrestok.ru";
  const PAGE = 100;
  const API_CAP = 1e3;
  const COLLECTION_RE = /новый год|фестивал|от перекр[е\u0451]стка|акци|скидк|новинк|сезон/i;
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const isBlockResponse = (status, ctype, body) => status === 401 || status === 403 || /text\/html/i.test(ctype) || /^\s*</.test(body);
  function retryDelay(value, attempt) {
    if (/^\d+$/.test(value)) return Math.max(1000, Number(value) * 1000);
    const date = Date.parse(value);
    return Number.isFinite(date) ? Math.max(1000, date - Date.now()) : 60000 * 2 ** attempt;
  }

  async function getJson(url, okStatuses = []) {
    for (let attempt = 0; ; attempt++) {
      let response, body;
      try {
        response = await fetch(url, {signal: AbortSignal.timeout(10000)});
        body = await response.text();
      } catch (error) {
        if (error.name !== "TimeoutError" || attempt >= 2) throw error;
        await sleep(3000 * 2 ** attempt);
        continue;
      }
      const {status, headers} = response;
      if (status === 429) {
        const delay = retryDelay(headers.get("Retry-After"), attempt);
        if (attempt >= 3 || delay >= 1800000) throw new Error("SOURCE_BLOCKED: HTTP 429");
        await sleep(delay);
        continue;
      }
      if (okStatuses.includes(status)) return null;
      if (isBlockResponse(status, headers.get("content-type") || "", body)) {
        throw new Error(`SOURCE_BLOCKED: HTTP ${status} на API источника`);
      }
      if (response.ok) return JSON.parse(body);
      if (status < 500 || attempt >= 2) throw new Error(`HTTP ${status}`);
      await sleep(3000 * 2 ** attempt);
    }
  }

  async function resolveStore([lat, lon]) {
    if (location.origin !== SITE) throw new Error("Не удалось открыть сайт магазина");
    const j = await getJson(`${X5}/orders/v1/orders/stores/?lon=${lon}&lat=${lat}`, [400, 404]);
    if (!j || !j.sap_code) return null;
    return {
      storeId: String(j.sap_code),
      address: j.shop_address
    };
  }
  async function categories(store, q) {
    const tree = await getJson(`${API}/v4/stores/${store}/categories?${q}&include_subcategories=1`);
    return tree.filter(t => t.type === "category_list")
      .sort((a, b) => COLLECTION_RE.test(a.name) - COLLECTION_RE.test(b.name))
      .flatMap(top => (top.categories || [])
        .filter(c => c.category_type === "default")
        .map(c => ({ id: c.id, name: c.name, top: top.name })));
  }

  async function categoryProducts(store, q, cat, delayMs, report) {
    const products = new Map();
    const visited = new Set();
    const base = `${API}/v2/stores/${store}/categories`;
    const name = `${cat.top} / ${cat.name}`;

    async function read(id, path) {
      try {
        return await getJson(`${base}/${id}/${path}`);
      } catch (e) {
        if (/SOURCE_BLOCKED/.test(e.message)) throw e;
        // Пропускаем только недоступную страницу, сохраняя остальные товары.
        report.failed.push({id, name, error: String(e.message || e)});
        return null;
      }
    }

    async function pages(id, order, seen) {
      for (let off = 0; off < API_CAP; off += PAGE) {
        const data = await read(id, `products?${q}&order_by=${order}&offset=${off}&limit=${PAGE}`);
        if (!data) return off === 0;
        const page = data.products || [];
        for (const p of page) {
          seen.add(p.plu);
          if (!products.has(p.plu) || pos(p.prices?.regular) || shelfDiscount(p.prices)) {
            products.set(p.plu, p);
          }
        }
        if (page.length < PAGE) return true;
        await sleep(delayMs);
      }
      return false;
    }

    async function visit(id) {
      if (visited.has(id)) return;
      visited.add(id);
      const seen = new Set();
      if (await pages(id, "price_asc", seen)) return;
      // На больших разделах API ограничивает выдачу с каждой стороны.
      await pages(id, "price_desc", seen);
      const info = await read(id, `extended?${q}`);
      const children = (info?.categories_tags || []).filter(t => !visited.has(t.id));
      if (!children.length && seen.size >= 2 * API_CAP) report.truncated.push({id, name});
      for (const child of children) {
        await sleep(delayMs);
        await visit(child.id);
      }
    }

    await visit(cat.id);
    return [...products.values()];
  }
  const pos = v => {
    const n = Number(v);
    return Number.isFinite(n) && n > 0 ? n : null;
  };

  function promoText(p) {
    const parts = [];
    const units = p.promo?.rebate?.units_to_activate;
    if (units) parts.push(`скидка от ${units} шт`);
    else if (p.promo) parts.push(JSON.stringify(p.promo));
    (p.promo_progressive_labels || []).forEach(l => parts.push(l.label || l.text || JSON.stringify(l)));
    return parts.join("; ");
  }

  function shelfDiscount(prices) {
    const vals = [prices?.discount, prices?.cpd_promo_price, prices?.markdown].map(pos).filter(v => v != null);
    return vals.length ? Math.min(...vals) : null;
  }

  function toRow(p, cat, storeId) {
    const regular = pos(p.prices?.regular);
    const discount = shelfDiscount(p.prices || {});
    if (regular == null && discount == null) return null;
    const imgs = p.image_links || p.media?.image_links || {};
    return {
      store_id: storeId,
      category_top: cat.top,
      category: cat.name,
      plu: p.plu,
      name: (p.name || "").replace(/\s+/g, " ").trim(),
      price: discount ?? regular,
      price_regular: regular,
      price_discount: discount,
      price_cart_condition: pos(p.prices?.cpd_promo_price_from_sum_cart),
      promo: promoText(p),
      uom: p.uom || "",
      package: p.package_quantity || p.property_clarification || "",
      is_available: Boolean(p.is_available),
      photo_url: imgs.normal?.[0] || imgs.small?.[0] || "",
      product_url: `${SITE}/product/p--${p.plu}`
    };
  }

  async function run({city, store, delayMs = 400}) {
    const q = "mode=store&include_restrict=true&available_status=all";
    const cats = await categories(store.storeId, q);
    const byPlu = new Map;
    const report = {truncated: [], failed: [], perCategory: []};
    for (const cat of cats) {
      const items = await categoryProducts(store.storeId, q, cat, delayMs, report);
      let added = 0, noPrice = 0;
      for (const p of items) {
        if (byPlu.has(p.plu)) continue;
        const row = toRow(p, cat, store.storeId);
        if (!row) {
          noPrice++;
          continue;
        }
        byPlu.set(p.plu, row);
        added++;
      }
      report.perCategory.push({
        id: cat.id,
        name: `${cat.top} / ${cat.name}`,
        fetched: items.length,
        added,
        no_price: noPrice
      });
      await sleep(delayMs);
    }
    const rows = [...byPlu.values()];
    const meta = {
      ...store,
      city,
      params: { mode: "store" },
      sections: [...new Set(cats.map(c => c.top))],
      products_total: rows.length,
      ...report
    };
    return { rows, meta };
  }
  window.PerekrestokParser = { resolveStore, run };
})();
