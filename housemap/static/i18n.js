// English or Simplified Chinese, chosen with the 中文 / English button and remembered in this browser.
// The page is written in English; ZH maps English text to Chinese. tr('{n} homes', {n: 5}) translates a string
// that app.js builds; the page's own labels are translated as it loads. Anything missing from ZH stays English.
const LANG = (() => { try { return localStorage.getItem('housemap.lang') === 'zh' ? 'zh' : 'en'; } catch (e) { return 'en'; } })();
const ZH = {
  // header and filters
  'House Map': 'House Map 房价地图',
  'Place, postcode, council, or 28 N4 2WL': '地点、邮编、地方政府，或门牌号加邮编（如 28 N4 2WL）',
  'Show all places': '显示所有地点',
  'Property type': '房屋类型',
  'Flat': '公寓', 'Terrace': '联排', 'Semi': '半独立', 'Detached': '独立屋',
  'Bedrooms: estimated from EPC rooms, or from floor area when the EPC has no room count':
    '卧室数：按 EPC 房间数估算；EPC 没有房间数时按面积估算',
  'Studio': '开间',
  'Value £': '估值 £', 'to': '至', 'min': '最低', 'max': '最高',
  'Gap': '差距', 'any': '不限', 'value above last sale': '估值高于上次成交价', 'value below last sale': '估值低于上次成交价',
  'Sold since': '成交年份起', 'any year': '不限年份',
  'Sort': '排序',
  'Value furthest above last sale': '估值高出上次成交价最多',
  'Value furthest below last sale': '估值低于上次成交价最多',
  'Biggest gap either way': '差距最大（高低均算）',
  'Highest gross yield': '毛收益率最高',
  'Cheapest': '最便宜', 'Dearest': '最贵', 'Sold most recently': '最近成交',
  'Include homes whose last sale looks below market (perhaps a part share, Right to Buy or family sale), and gaps beyond -50% or +100%':
    '包括上次成交价疑似低于市价的房屋（可能是部分产权、Right to Buy 折扣购买或亲属间交易），以及差距超出 -50% 或 +100% 的房屋',
  'odd sales': '异常成交',
  'Map server not responding': '地图服务器无响应',
  'Hide Claude': '隐藏 Claude', 'Show Claude': '显示 Claude', 'Claude has stopped.': 'Claude 已停止。', 'Reopen': '重新打开',
  // side panel
  'In view': '视图内', 'For sale': '在售', "Claude's picks": 'Claude 精选',
  "Cheap for their area (gap vs the district's usual)": '相对本区便宜（差距对比本区常态）',
  'Biggest gap: model above asking, %': '差距最大：模型高于挂牌价（%）',
  'Biggest gap: model above asking, £': '差距最大：模型高于挂牌价（£）',
  'Biggest gap either way, %': '差距最大：高低均算（%）',
  'Biggest gap: model below asking, %': '差距最大：模型低于挂牌价（%）',
  'Leave out listings that give no floor area: their model value is a guess from bedrooms alone':
    '排除未注明面积的房源：其模型估值只能凭卧室数推测',
  'floor area given': '注明面积',
  'Loading…': '加载中…',
  'Could not load: {e}': '加载失败：{e}',
  'List: all of {place}. ': '列表：{place}全部。',
  '{n} homes match in view': '视图内 {n} 套房屋符合条件',
  ' (map shows {n})': '（地图显示 {n} 套）',
  ' · zoom in to see each home': ' · 放大可查看每套房屋',
  ' · list: top {n} by {label}': ' · 列表：按“{label}”排前 {n} 套',
  'No homes match. Try fewer filters or zoom out.': '没有符合条件的房屋。请减少筛选条件或缩小地图。',
  'Value {v}': '估值 {v}',
  " · sold {p} in {y} → {now} at today's prices": ' · {y} 年以 {p} 成交 → 按今日房价 {now}',
  'Rent {r}/mo · yield {y}': '租金 {r}/月 · 收益率 {y}',
  '{n} for sale in view': '视图内在售 {n} 套',
  ' (showing {n})': '（显示 {n} 套）',
  ' · sorted by {label}': ' · 排序：{label}',
  ' · floor area given only': ' · 仅限注明面积',
  ' · left out: short leases, shared ownership, retirement, cash buyers only, auctions, new homes, and gaps beyond −50% or +100% (tick odd sales)':
    ' · 已排除：短租约、共有产权、退休住宅、仅限现金买家、拍卖、新房，以及差距超出 −50% 或 +100% 的房源（勾选“异常成交”可显示）',
  'Nothing for sale matches in view. Try fewer filters or move the map.': '视图内没有符合条件的在售房源。请减少筛选条件或移动地图。',
  // legend and data note
  "Model value vs last sale, at today's local prices": '模型估值对比上次成交价（按当地今日房价）',
  "Model value vs asking price, against the area's usual": '模型估值对比挂牌价（相对本区常态）',
  'Model value vs asking price': '模型估值对比挂牌价',
  'no sale to compare: none since 1995, or an odd last sale': '无可比成交：1995 年以来没有成交，或上次成交异常',
  'Data': '数据',
  'Values: our model (LightGBM blended with a neural network), Sep 2026 prices; last sale moved to Sep 2026 with the local UK HPI. Rent: ONS-anchored rent model. Contains HM Land Registry data © Crown copyright and database right 2026, licensed under the Open Government Licence v3.0. Contains OS data © Crown copyright and database right 2026. EPC data: MHCLG, Open Government Licence. Model estimates, not valuations.':
    '估值：我们的模型（LightGBM 与神经网络混合），2026 年 9 月价格；上次成交价按当地英国房价指数（UK HPI）调整到 2026 年 9 月。租金：以 ONS 数据为基准的租金模型。Contains HM Land Registry data © Crown copyright and database right 2026, licensed under the Open Government Licence v3.0. Contains OS data © Crown copyright and database right 2026. EPC data: MHCLG, Open Government Licence. 以上均为模型估算，并非正式估价。',
  // homes
  'Terraced': '联排屋', 'Semi-detached': '半独立屋',
  'postcode': '邮编', 'postcode district': '邮编区', 'council': '地方政府', 'town': '城镇', 'area': '地区',
  '{n} bed': '{n} 居室', 'built {y}': '{y} 年建', 'EPC {e}': '能效 {e} 级',
  'not sold': '未成交', 'odd sale': '异常成交',
  '{n} homes · median value {v}': '{n} 套 · 估值中位数 {v}',
  'none sold since 1995': '1995 年以来无成交',
  'median gap {g} ({n} sold)': '差距中位数 {g}（{n} 套有成交）',
  ' · yield {y}%': ' · 收益率 {y}%',
  '{n} homes here · click for the list': '此处 {n} 套 · 点击查看列表',
  '{n} homes here': '此处 {n} 套',
  '{n} postcodes': '{n} 个邮编',
  'Flat or number': '公寓号或门牌号',
  'By number': '按编号', 'Biggest gap': '差距最大',
  ' (no flat number)': '（无公寓号）',
  'None match.': '无匹配。',
  'Placed at the centre of its postcode (no exact OS point).': '位于所在邮编的中心点（没有精确的 OS 坐标）。',
  "Last sale looks below market: perhaps a part share (shared ownership), a discounted sale such as Right to Buy, a sale between relatives, or a home bought in poor condition. The value leaves out this home's own sales.":
    '上次成交价疑似低于市价：可能是部分产权（共有产权）、Right to Buy 等折扣购买、亲属间交易，或购入时房况很差。估值没有使用这套房自身的成交记录。',
  "The sale before, in {y}, was {p} at today's local prices.": '此前一次成交（{y} 年）按当地今日房价为 {p}。',
  'Last sale was long ago: the gap may reflect work done since.': '上次成交年代久远：差距可能反映此后的装修改造。',
  "Sold far below the model's value: check for a part share (shared ownership), a short lease, a sale between relatives, or work done since.":
    '成交价远低于模型估值：请核实是否为部分产权（共有产权）、短租约、亲属间交易，或此后做过装修改造。',
  "Bought new: new-build prices often include a premium that resales don't get.": '新房购入：新房价格常含溢价，转售时往往拿不回来。',
  'flats': '公寓', 'terraced houses': '联排屋', 'semi-detached houses': '半独立屋', 'detached houses': '独立屋', 'homes': '房屋',
  'Last sale': '上次成交', ' · new build': ' · 新房',
  'Moved to Sep 2026 with the local UK House Price Index for {kind}': '按当地{kind}的英国房价指数（UK HPI）调整到 2026 年 9 月',
  "At today's local prices": '按当地今日房价',
  'Moved to Sep 2026 with consumer prices (ONS CPIH) instead': '改按消费者物价（ONS CPIH）调整到 2026 年 9 月',
  'Plus inflation (CPIH)': '加上通胀（CPIH）',
  'Gap (value vs local prices)': '差距（估值对比当地房价）',
  'no standard sale since 1995': '1995 年以来无标准成交',
  '← all {n} homes here': '← 此处全部 {n} 套',
  ' · bedrooms from floor area': ' · 卧室数按面积估算',
  ' · floor {f}': ' · 楼层 {f}（0 为地面层）',
  ' · leasehold': ' · 租赁产权', ' · freehold': ' · 永久产权',
  'Model value, Sep 2026': '模型估值（2026 年 9 月）',
  'Likely range (80%)': '可能区间（80%）',
  '{lo} to {hi}': '{lo} 至 {hi}',
  'Rent (model)': '租金（模型）',
  '{r}/month · {y}% gross': '{r}/月 · 毛收益率 {y}%',
  'for sale nearby': '附近在售', 'sold prices': '成交价', 'map': '地图', 'Street View': '街景',
  '{kind} · {n} homes': '{kind} · {n} 套房屋',
  '{title} · {n} homes': '{title} · {n} 套',
  // homes for sale
  'House': '房屋',
  'short lease': '短租约', 'shared ownership': '共有产权', 'retirement': '退休住宅', 'cash buyers only': '仅限现金买家',
  'auction': '拍卖', 'new home': '新房',
  'no comparison': '无可比',
  'Asking {p} · model {m}': '挂牌价 {p} · 模型 {m}',
  ' vs area': '（对比本区）',
  'Valued as {home}: same spot, type, bedrooms and size, so probably this home.':
    '按 {home} 估值：位置、类型、卧室数和面积都相同，很可能就是这套房。',
  "Valued with this listing's size, bedrooms and tenure, and the location and building details of {home} (nearest similar home, {d} m away).":
    '按该房源的面积、卧室数和产权，结合 {home} 的位置和建筑信息估值（最近的相似房屋，距离 {d} 米）。',
  'Asking price': '挂牌价',
  'Model vs asking': '模型对比挂牌价',
  'Usual for listings in {d}': '{d} 区房源的常态',
  'Model minus asking': '模型减挂牌价',
  "Against the area's usual": '相对本区常态',
  'Flagged: {f}': '标记：{f}',
  'Lease length, condition and outlook are not in the model.': '模型没有考虑租约年限、房屋状况和景观。',
  'Listing': '房源页面',
  'Leasehold': '租赁产权', 'Freehold': '永久产权', 'Share Of Freehold': '共享永久产权', 'Commonhold': '共同永久产权',
  'Apartment': '公寓', 'Semi-Detached': '半独立屋', 'End of Terrace': '联排端屋', 'Maisonette': '复式公寓',
  'Ground Flat': '底层公寓', 'Penthouse': '顶层公寓', 'Bungalow': '平房', 'Retirement Property': '退休住宅',
  'Town House': '联排别墅', 'Duplex': '复式', 'Detached Bungalow': '独立平房', 'Semi-Detached Bungalow': '半独立平房',
  'Mews': '马厩改建屋', 'Link Detached House': '连体独立屋', 'Ground Maisonette': '底层复式公寓', 'Cottage': '乡村小屋',
  'Character Property': '特色房屋', 'Terraced Bungalow': '联排平房', 'Serviced Apartments': '酒店式公寓', 'Triplex': '三层复式',
  'Offers in Region of': '报价约', 'From': '起价', 'Guide Price': '指导价', 'Part buy, part rent': '部分购买、部分租赁',
  'Offers in Excess of': '报价高于', 'Offers Over': '报价高于', 'Shared Equity': '共享产权', 'Fixed Price': '固定价格',
  'Shared ownership': '共有产权',
  'Added today': '今天上架', 'Added yesterday': '昨天上架', 'Reduced today': '今天降价', 'Reduced yesterday': '昨天降价',
};
const ZH_PATTERNS = [[/^Added on (.+)$/, '$1 上架'], [/^Reduced on (.+)$/, '$1 降价']];

function tr(s, vars) {
  let out = s;
  if (LANG === 'zh') {
    if (ZH[s] != null) out = ZH[s];
    else for (const [re, to] of ZH_PATTERNS) if (re.test(s)) { out = s.replace(re, to); break; }
  }
  return vars ? out.replace(/\{(\w+)\}/g, (m, k) => (vars[k] ?? m)) : out;
}

(() => {
  document.documentElement.lang = LANG === 'zh' ? 'zh-Hans' : 'en';
  if (LANG === 'zh') {                              // the page's own labels, tooltips and placeholders
    const key = s => s.trim().replace(/\s+/g, ' ');
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = walk.nextNode());) {
      const k = key(n.nodeValue);
      if (k && ZH[k] != null && !n.parentElement.closest('script, #term')) n.nodeValue = n.nodeValue.replace(n.nodeValue.trim(), ZH[k]);
    }
    for (const el of document.querySelectorAll('[title], [placeholder]'))
      for (const a of ['title', 'placeholder']) {
        const v = el.getAttribute(a);
        if (v && ZH[key(v)] != null) el.setAttribute(a, ZH[key(v)]);
      }
  }
  const b = document.getElementById('lang');
  if (b) {
    b.textContent = LANG === 'zh' ? 'English' : '中文';
    b.onclick = () => {
      try { localStorage.setItem('housemap.lang', LANG === 'zh' ? 'en' : 'zh'); } catch (e) {}
      location.reload();
    };
  }
})();
