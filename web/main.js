const CITY_ALIAS = {
  黔西南布依族苗族自治州: "黔西南州",
  黔东南苗族侗族自治州: "黔东南州",
  黔南布依族苗族自治州: "黔南州",
};

const chartRefs = {};
const state = {
  city: "全部城市",
  range: "全年",
};

let bundle = null;

const dom = {
  cityFilter: document.getElementById("cityFilter"),
  timeRangeButtons: document.getElementById("timeRangeButtons"),
  statusBanner: document.getElementById("statusBanner"),
  updatedAt: document.getElementById("updatedAt"),
  kpiGrid: document.getElementById("kpiGrid"),
  cityRankList: document.getElementById("cityRankList"),
  scenicPreview: document.getElementById("scenicPreview"),
  holidaySummary: document.getElementById("holidaySummary"),
  topicList: document.getElementById("topicList"),
  profileCards: document.getElementById("profileCards"),
  impactList: document.getElementById("impactList"),
  recommendationCards: document.getElementById("recommendationCards"),
};

document.addEventListener("DOMContentLoaded", init);

async function init() {
  if (window.location.protocol === "file:") {
    showStatus("检测到当前页面通过 file:// 打开。建议使用 `python -m http.server 8000 --directory web` 方式预览，避免 JSON 读取失败。");
  }

  try {
    const [overview, flow, reviews, consumption, recommendations, profiles, geojson] = await Promise.all([
      fetchJson("./data/overview.json"),
      fetchJson("./data/flow.json"),
      fetchJson("./data/reviews.json"),
      fetchJson("./data/consumption.json"),
      fetchJson("./data/recommendations.json"),
      fetchJson("./data/profiles.json"),
      fetchJson("./assets/guizhou_cities.geojson"),
    ]);

    bundle = { overview, flow, reviews, consumption, recommendations, profiles, geojson };
    echarts.registerMap("guizhou-cities", geojson);
    buildCityFilter();
    buildRangeButtons();
    initCharts();
    bindEvents();
    renderDashboard();
  } catch (error) {
    console.error(error);
    showStatus("页面数据加载失败，请先运行 `python scripts/scrape_ctrip_reviews.py` 和 `python scripts/build_dashboard_data.py`，再通过本地静态服务打开页面。");
  }
}

async function fetchJson(url) {
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(`Failed to fetch ${url}`);
  }
  return response.json();
}

function showStatus(message) {
  dom.statusBanner.textContent = message;
  dom.statusBanner.classList.remove("hidden");
}

function buildCityFilter() {
  const options = ["全部城市", ...bundle.overview.city_rank.map((item) => item.city)];
  dom.cityFilter.innerHTML = options.map((city) => `<option value="${city}">${city}</option>`).join("");
  dom.cityFilter.value = state.city;
}

function buildRangeButtons() {
  const ranges = Object.keys(bundle.flow.time_buckets);
  dom.timeRangeButtons.innerHTML = ranges
    .map(
      (range) => `<button class="range-button ${range === state.range ? "active" : ""}" type="button" data-range="${range}">${range}</button>`,
    )
    .join("");
}

function initCharts() {
  chartRefs.map = echarts.init(document.getElementById("mapChart"));
  chartRefs.trend = echarts.init(document.getElementById("trendChart"));
  chartRefs.sentiment = echarts.init(document.getElementById("sentimentChart"));
  chartRefs.keyword = echarts.init(document.getElementById("keywordChart"));
  chartRefs.profile = echarts.init(document.getElementById("profileChart"));
  chartRefs.origin = echarts.init(document.getElementById("originChart"));
  chartRefs.category = echarts.init(document.getElementById("categoryChart"));
  chartRefs.cityCompare = echarts.init(document.getElementById("cityCompareChart"));
  chartRefs.impact = echarts.init(document.getElementById("impactChart"));

  chartRefs.map.on("click", (params) => {
    if (params.componentType === "markPoint") {
      state.city = params.data.city;
      dom.cityFilter.value = state.city;
      renderDashboard();
      return;
    }
    const shortName = CITY_ALIAS[params.name] || params.name;
    if (bundle.overview.city_rank.some((item) => item.city === shortName)) {
      state.city = shortName;
      dom.cityFilter.value = state.city;
      renderDashboard();
    }
  });
}

function bindEvents() {
  dom.cityFilter.addEventListener("change", (event) => {
    state.city = event.target.value;
    renderDashboard();
  });

  dom.timeRangeButtons.addEventListener("click", (event) => {
    const target = event.target.closest(".range-button");
    if (!target) {
      return;
    }
    state.range = target.dataset.range;
    buildRangeButtons();
    renderDashboard();
  });

  window.addEventListener("resize", () => {
    Object.values(chartRefs).forEach((chart) => chart && chart.resize());
  });
}

function renderDashboard() {
  renderKpis();
  renderCityRank();
  renderScenicPreview();
  renderMap();
  renderTrend();
  renderReviews();
  renderProfiles();
  renderConsumption();
  renderRecommendations();
  dom.updatedAt.textContent = `数据更新时间：${bundle.overview.updated_at}`;
}

function renderKpis() {
  const selectedCity = getSelectedCity();
  const scenicCatalog = bundle.overview.scenic_catalog || bundle.overview.scenic_points || [];
  const scenicCount = selectedCity
    ? scenicCatalog.filter((item) => item.city === selectedCity.city).length
    : scenicCatalog.length;
  const reviewCount = selectedCity
    ? getSelectedReviewCount(selectedCity.city)
    : bundle.reviews.scenic_sentiment_rank.reduce((sum, item) => sum + item.review_count, 0);

  const cards = selectedCity
    ? [
        { label: "游客规模", value: `${formatNumber(selectedCity.visitors_10k)} 万人次`, unit: selectedCity.city },
        { label: "旅游收入", value: `${formatNumber(selectedCity.revenue_100m)} 亿元`, unit: "年度估算" },
        { label: "热点景区", value: `${scenicCount} 个`, unit: "景区样例" },
        { label: "评论总量", value: `${reviewCount} 条`, unit: "携程评论" },
      ]
    : bundle.overview.kpis.map((item) => ({ label: item.label, value: item.display, unit: item.unit }));

  dom.kpiGrid.innerHTML = cards
    .map(
      (item) => `
        <article class="kpi-card">
          <p class="kpi-label">${item.label}</p>
          <p class="kpi-value">${item.value}</p>
          <p class="kpi-unit">${item.unit}</p>
        </article>
      `,
    )
    .join("");
}

function renderCityRank() {
  dom.cityRankList.innerHTML = bundle.overview.city_rank
    .map(
      (item, index) => `
        <li class="rank-item ${state.city === item.city ? "active" : ""}" data-city="${item.city}">
          <span class="rank-index">${index + 1}</span>
          <div class="rank-meta">
            <strong>${item.city}</strong>
            <span>${formatNumber(item.visitors_10k)} 万人次 · ${formatNumber(item.revenue_100m)} 亿元</span>
          </div>
          <span>${item.hot_scenic_count} 个热点景区</span>
        </li>
      `,
    )
    .join("");

  dom.cityRankList.querySelectorAll(".rank-item").forEach((item) => {
    item.addEventListener("click", () => {
      state.city = item.dataset.city;
      dom.cityFilter.value = state.city;
      renderDashboard();
    });
  });
}

function renderScenicPreview() {
  const scenicList = (bundle.overview.scenic_catalog || bundle.overview.scenic_points)
    .filter((item) => state.city === "全部城市" || item.city === state.city)
    .slice(0, 30);
  dom.scenicPreview.innerHTML = scenicList
    .map((item) => {
      const reviewMeta = item.comment_score && item.comment_count
        ? ` · 携程 ${item.comment_score} 分 · ${formatCompactCount(item.comment_count)}条点评`
        : "";
      const visitorMeta = Number(item.annual_visitors_10k || 0) > 0
        ? ` · 年客流 ${formatNumber(item.annual_visitors_10k)} 万人次`
        : "";
      const heatMeta = Number(item.heat_index || 0) > 0
        ? ` · 热度 ${item.heat_index}`
        : "";
      const featureMeta = item.features ? `<div class="scenic-feature">${item.features}</div>` : "";
      const scenicName = normalizeScenicName(item.scenic_name);
      return `
        <article class="scenic-item">
          <strong>${scenicName}</strong>
          <span>${item.city}${visitorMeta}${heatMeta}${reviewMeta}</span>
          ${featureMeta}
        </article>
      `;
    })
    .join("");
}

function renderMap() {
  const cityHeat = bundle.flow.city_heat.map((item) => ({
    name: item.map_name,
    value: item.value,
    city: item.name,
  }));

  const scenicHeat = bundle.flow.scenic_heat
    .filter((item) => state.city === "全部城市" || item.city === state.city)
    .map((item) => ({
      name: item.scenic_name,
      value: item.value,
      coord: [item.lon, item.lat],
      city: item.city,
      heat_index: item.heat_index,
      comment_score: item.comment_score,
      comment_count: item.comment_count,
      district_name: item.district_name,
    }));

  chartRefs.map.setOption({
    backgroundColor: "transparent",
    tooltip: {
      trigger: "item",
      formatter(params) {
        if (params.componentType === "markPoint") {
          return `
            <strong>${params.data.name}</strong><br />
            所在城市：${params.data.city}<br />
            ${params.data.district_name ? `所属区县：${params.data.district_name}<br />` : ""}
            景区热度：${params.data.heat_index}<br />
            年客流：${formatNumber(params.data.value)} 万人次<br />
            ${params.data.comment_score ? `携程评分：${params.data.comment_score} 分<br />` : ""}
            ${params.data.comment_count ? `携程点评：${formatCompactCount(params.data.comment_count)} 条` : ""}
          `;
        }
        return `<strong>${CITY_ALIAS[params.name] || params.name}</strong><br />游客规模：${formatNumber(params.value || 0)} 万人次`;
      },
    },
    visualMap: {
      min: 1500,
      max: 6000,
      show: false,
      inRange: { color: ["#16323d", "#2f7e89", "#efb14d"] },
    },
    series: [
      {
        type: "map",
        map: "guizhou-cities",
        roam: true,
        zoom: 1.05,
        label: {
          show: true,
          color: "#d8eced",
          fontSize: 11,
          formatter: ({ name }) => CITY_ALIAS[name] || name,
        },
        emphasis: {
          label: { color: "#08141a" },
          itemStyle: { areaColor: "#ffd484" },
        },
        itemStyle: {
          borderColor: "rgba(255,255,255,0.15)",
          borderWidth: 1,
        },
        selectedMode: "single",
        data: cityHeat,
        markPoint: {
          symbol: "circle",
          symbolSize(value) {
            return Math.max(12, value / 25);
          },
          itemStyle: {
            color: "#ff7551",
            shadowBlur: 18,
            shadowColor: "rgba(255,117,81,0.45)",
          },
          label: { show: false },
          data: scenicHeat,
        },
      },
    ],
  });
}

function renderTrend() {
  const trendData = getTrendData();
  const months = trendData.map((item) => item.month);
  const visitors = trendData.map((item) => item.visitors_10k);
  const revenue = trendData.map((item) => item.revenue_100m);
  const forecastScope = getForecastScope();
  const forecastMonths = state.range === "全年" ? forecastScope.months : [];
  const allMonths = [...months, ...forecastMonths];
  const visitorForecastSeries = state.range === "全年"
    ? [...new Array(months.length).fill(null), ...forecastScope.visitors]
    : [];
  const revenueForecastSeries = state.range === "全年"
    ? [...new Array(months.length).fill(null), ...forecastScope.revenue]
    : [];

  chartRefs.trend.setOption({
    color: ["#5ec2b8", "#efb14d", "#79aefc", "#ffd484"],
    tooltip: { trigger: "axis", axisPointer: { type: "cross" } },
    legend: {
      top: 8,
      textStyle: { color: "#d7e9ea" },
      data: ["游客规模", "旅游收入", "游客预测", "收入预测"],
    },
    grid: { left: 42, right: 42, top: 56, bottom: 30 },
    xAxis: {
      type: "category",
      data: allMonths,
      axisLine: { lineStyle: { color: "rgba(255,255,255,0.18)" } },
      axisLabel: { color: "#b6d0d2" },
    },
    yAxis: [
      { type: "value", name: "万人次", axisLabel: { color: "#b6d0d2" }, splitLine: { lineStyle: { color: "rgba(255,255,255,0.08)" } } },
      { type: "value", name: "亿元", axisLabel: { color: "#b6d0d2" }, splitLine: { show: false } },
    ],
    series: [
      { name: "游客规模", type: "line", smooth: true, data: [...visitors, ...new Array(forecastMonths.length).fill(null)], symbolSize: 8, lineStyle: { width: 3 }, areaStyle: { color: "rgba(94,194,184,0.15)" } },
      { name: "旅游收入", type: "bar", yAxisIndex: 1, barWidth: 20, data: [...revenue, ...new Array(forecastMonths.length).fill(null)] },
      { name: "游客预测", type: "line", smooth: true, data: visitorForecastSeries, symbolSize: 8, lineStyle: { width: 2, type: "dashed" }, connectNulls: false },
      { name: "收入预测", type: "line", yAxisIndex: 1, smooth: true, data: revenueForecastSeries, symbolSize: 8, lineStyle: { width: 2, type: "dashed" }, connectNulls: false },
    ],
  });

  const holidayList = buildHolidaySummary();
  const forecastBadge = state.range === "全年"
    ? `
      <div class="holiday-pill">
        <strong>预测模型</strong>
        <span>游客：${forecastScope.visitorModel} · 收入：${forecastScope.revenueModel}</span>
      </div>
    `
    : "";
  dom.holidaySummary.innerHTML = holidayList
    .map((item) => `<div class="holiday-pill"><strong>${item.holiday}</strong><span>${item.month} · ${formatNumber(item.visitors_10k)} 万人次 · ${formatNumber(item.revenue_100m)} 亿元</span></div>`)
    .join("") + forecastBadge;
}

function renderReviews() {
  const reviewScope = getReviewScope();
  const sentimentData = reviewScope.sentiment_distribution;
  const keywords = (reviewScope.keyword_cloud || []).slice(0, 10);

  chartRefs.sentiment.setOption({
    tooltip: { trigger: "item" },
    legend: { bottom: 0, textStyle: { color: "#cce1e2" } },
    color: ["#5ec2b8", "#efb14d", "#ff7551"],
    title: { text: state.city === "全部城市" ? "全省评论情感" : `${state.city}评论情感`, left: "center", top: 8, textStyle: { color: "#f2f3ee", fontSize: 16, fontWeight: 600 } },
    series: [{ type: "pie", radius: ["45%", "72%"], center: ["50%", "46%"], label: { color: "#edf4f4", formatter: "{b}\n{d}%" }, data: sentimentData }],
  });

  chartRefs.keyword.setOption({
    tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
    grid: { left: 60, right: 18, top: 52, bottom: 22 },
    xAxis: { type: "value", axisLabel: { color: "#b6d0d2" }, splitLine: { lineStyle: { color: "rgba(255,255,255,0.08)" } } },
    yAxis: { type: "category", axisLabel: { color: "#dbeaea" }, data: keywords.map((item) => item.name).reverse() },
    title: { text: "高频关键词", left: "center", top: 8, textStyle: { color: "#f2f3ee", fontSize: 16, fontWeight: 600 } },
    series: [{ type: "bar", data: keywords.map((item) => item.value).reverse(), itemStyle: { color: new echarts.graphic.LinearGradient(1, 0, 0, 0, [{ offset: 0, color: "#efb14d" }, { offset: 1, color: "#ff7551" }]), borderRadius: [8, 8, 8, 8] } }],
  });

  const topics = reviewScope.topic_summary || bundle.reviews.topic_summary;
  dom.topicList.innerHTML = topics
    .map(
      (item) => `
        <article class="topic-item">
          <strong>${item.topic}</strong>
          <p>${item.insight || `该主题在评论中出现 ${item.mentions} 次。`}</p>
          <div class="topic-tags">${(item.keywords || []).map((tag) => `<span class="topic-tag">${tag}</span>`).join("")}</div>
        </article>
      `,
    )
    .join("");
}

function renderProfiles() {
  const scope = getProfileScope();
  const scatterItems = scope.scatter_points || [];
  const sourceItems = (scope.source_region_rank || []).slice(0, 8);

  chartRefs.profile.setOption({
    tooltip: {
      formatter(params) {
        const data = params.data.raw;
        return `
          <strong>${data.label}</strong><br />
          样本量：${data.count || data.size}<br />
          占比：${formatPercent(data.share)}<br />
          平均评分：${formatNumber(data.avg_rating)}<br />
          平均情感：${formatNumber(data.avg_sentiment)}
        `;
      },
    },
    grid: { left: 45, right: 24, top: 52, bottom: 36 },
    xAxis: {
      type: "value",
      name: "平均评分",
      min: 3.8,
      max: 5.1,
      axisLabel: { color: "#cfe3e4" },
      splitLine: { lineStyle: { color: "rgba(255,255,255,0.08)" } },
    },
    yAxis: {
      type: "value",
      name: "平均情感得分",
      min: 0,
      axisLabel: { color: "#cfe3e4" },
      splitLine: { lineStyle: { color: "rgba(255,255,255,0.08)" } },
    },
    title: { text: state.city === "全部城市" ? "客群聚类分布" : `${state.city}客群分布`, left: "center", top: 8, textStyle: { color: "#f2f3ee", fontSize: 16, fontWeight: 600 } },
    series: [
      {
        type: "scatter",
        data: scatterItems.map((item) => ({ value: [item.avg_rating, item.avg_sentiment, item.count || item.size], raw: item })),
        symbolSize(value) {
          return Math.max(18, Math.sqrt(value[2] || 1) * 8);
        },
        itemStyle: {
          color: function (params) {
            const palette = ["#5ec2b8", "#efb14d", "#ff7551", "#79aefc"];
            return palette[params.dataIndex % palette.length];
          },
          shadowBlur: 14,
          shadowColor: "rgba(0,0,0,0.28)",
        },
        label: {
          show: true,
          color: "#eef4f4",
          formatter(params) {
            return params.data.raw.label;
          },
        },
      },
    ],
  });

  chartRefs.origin.setOption({
    tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
    grid: { left: 72, right: 18, top: 52, bottom: 22 },
    xAxis: { type: "value", axisLabel: { color: "#b6d0d2" }, splitLine: { lineStyle: { color: "rgba(255,255,255,0.08)" } } },
    yAxis: { type: "category", axisLabel: { color: "#dbeaea" }, data: sourceItems.map((item) => item.name).reverse() },
    title: { text: state.city === "全部城市" ? "客源地分布" : `${state.city}客源地分布`, left: "center", top: 8, textStyle: { color: "#f2f3ee", fontSize: 16, fontWeight: 600 } },
    series: [{ type: "bar", barWidth: 18, data: sourceItems.map((item) => item.value).reverse(), itemStyle: { color: "#5ec2b8", borderRadius: [8, 8, 8, 8] } }],
  });

  dom.profileCards.innerHTML = scope.cards
    .map(
      (item) => `
        <article class="profile-card">
          <div class="profile-card-top">
            <strong>${item.label}</strong>
            <span>${item.count || item.size} 条 · 占比 ${formatPercent(item.share)}</span>
          </div>
          <p class="profile-insight">${item.insight || `${item.label} 是当前评论样本中的重要客群。`}</p>
          <div class="profile-tags">${(item.tags || []).map((tag) => `<span class="profile-tag">${tag}</span>`).join("")}</div>
          <div class="profile-meta">
            <span>评分 ${formatNumber(item.avg_rating)}</span>
            <span>情感 ${formatNumber(item.avg_sentiment)}</span>
            <span>主题 ${displayTheme(item.dominant_theme)}</span>
          </div>
          <div class="profile-subline">客源地：${(item.dominant_origins || []).map((origin) => `${origin.name}(${origin.value})`).join("、") || "暂无"}</div>
          <div class="profile-subline">热门景区：${(item.top_scenics || []).map((spot) => `${spot.name}(${spot.value})`).join("、") || "暂无"}</div>
        </article>
      `,
    )
    .join("");
}

function renderConsumption() {
  const categoryData = getCategoryScope();
  const cityCompare = bundle.consumption.city_compare;
  const impactItems = bundle.consumption.scenic_impact
    .filter((item) => state.city === "全部城市" || item.city === state.city)
    .slice(0, 6);

  chartRefs.category.setOption({
    tooltip: { trigger: "item" },
    legend: { bottom: 0, textStyle: { color: "#cce1e2" } },
    color: ["#5ec2b8", "#77d1a5", "#efb14d", "#ff9d5b", "#ff7551"],
    title: { text: state.city === "全部城市" ? "全省消费结构" : `${state.city}消费结构`, left: "center", top: 8, textStyle: { color: "#f2f3ee", fontSize: 16, fontWeight: 600 } },
    series: [{ type: "pie", radius: ["38%", "70%"], center: ["50%", "44%"], label: { color: "#eef4f4" }, data: categoryData }],
  });

  chartRefs.cityCompare.setOption({
    tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
    grid: { left: 66, right: 18, top: 52, bottom: 22 },
    xAxis: { type: "value", axisLabel: { color: "#b6d0d2" }, splitLine: { lineStyle: { color: "rgba(255,255,255,0.08)" } } },
    yAxis: { type: "category", axisLabel: { color: "#dbeaea" }, data: cityCompare.map((item) => item.city).reverse() },
    title: { text: "城市消费总量对比", left: "center", top: 8, textStyle: { color: "#f2f3ee", fontSize: 16, fontWeight: 600 } },
    series: [{ type: "bar", barWidth: 18, data: cityCompare.map((item) => ({ value: item.value, itemStyle: { color: item.city === state.city ? "#efb14d" : "#5ec2b8" } })).reverse() }],
  });

  chartRefs.impact.setOption({
    tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
    legend: { top: 8, textStyle: { color: "#d7e9ea" }, data: ["住宿", "餐饮", "零售", "就业"] },
    grid: { left: 42, right: 24, top: 56, bottom: 36 },
    xAxis: { type: "category", axisLabel: { color: "#dbeaea", interval: 0, rotate: 18 }, data: impactItems.map((item) => item.scenic_name) },
    yAxis: { type: "value", axisLabel: { color: "#b6d0d2" }, splitLine: { lineStyle: { color: "rgba(255,255,255,0.08)" } } },
    title: { text: state.city === "全部城市" ? "景区经济带动效应" : `${state.city}景区经济带动效应`, left: "center", top: 8, textStyle: { color: "#f2f3ee", fontSize: 16, fontWeight: 600 } },
    series: [
      { name: "住宿", type: "bar", data: impactItems.map((item) => item.lodging_index) },
      { name: "餐饮", type: "bar", data: impactItems.map((item) => item.catering_index) },
      { name: "零售", type: "bar", data: impactItems.map((item) => item.retail_index) },
      { name: "就业", type: "bar", data: impactItems.map((item) => item.jobs_index) },
    ],
  });

  dom.impactList.innerHTML = impactItems
    .map(
      (item) => `
        <article class="impact-item">
          <strong>${item.scenic_name}</strong>
          <span>${item.city} · 住宿${item.lodging_index} / 餐饮${item.catering_index} / 零售${item.retail_index} / 就业${item.jobs_index}</span>
          <div class="impact-score">${formatNumber(item.impact_score)}</div>
        </article>
      `,
    )
    .join("");
}

function renderRecommendations() {
  dom.recommendationCards.innerHTML = bundle.recommendations.cards
    .map(
      (card) => `
        <article class="recommendation-card">
          <h3>${card.title}</h3>
          <div class="label">Evidence</div>
          <p>${card.evidence}</p>
          <div class="label">Insight</div>
          <p>${card.insight}</p>
          <div class="label">Action</div>
          <p>${card.action}</p>
        </article>
      `,
    )
    .join("");
}

function getSelectedCity() {
  if (state.city === "全部城市") {
    return null;
  }
  return bundle.overview.city_rank.find((item) => item.city === state.city) || null;
}

function getTrendData() {
  if (state.city === "全部城市") {
    return bundle.flow.monthly_trend.filter((item) => filterByRange(item.month));
  }
  return bundle.flow.city_monthly_estimate.filter((item) => item.city === state.city && filterByRange(item.month));
}

function getForecastScope() {
  const forecast = bundle.flow.forecast || {};
  const future = forecast.future_forecast || [];
  if (state.city === "全部城市") {
    return {
      months: future.map((item) => item.month),
      visitors: future.map((item) => item.visitors_10k),
      revenue: future.map((item) => item.revenue_100m),
      visitorModel: future[0]?.visitor_model || forecast.best_models?.visitors?.model || "-",
      revenueModel: future[0]?.revenue_model || forecast.best_models?.revenue?.model || "-",
    };
  }
  const selectedCity = getSelectedCity();
  const totalVisitors = bundle.overview.city_rank.reduce((sum, item) => sum + item.visitors_10k, 0);
  const totalRevenue = bundle.overview.city_rank.reduce((sum, item) => sum + item.revenue_100m, 0);
  const visitorShare = selectedCity && totalVisitors ? selectedCity.visitors_10k / totalVisitors : 1;
  const revenueShare = selectedCity && totalRevenue ? selectedCity.revenue_100m / totalRevenue : 1;
  return {
    months: future.map((item) => item.month),
    visitors: future.map((item) => Number((item.visitors_10k * visitorShare).toFixed(2))),
    revenue: future.map((item) => Number((item.revenue_100m * revenueShare).toFixed(2))),
    visitorModel: future[0]?.visitor_model || forecast.best_models?.visitors?.model || "-",
    revenueModel: future[0]?.revenue_model || forecast.best_models?.revenue?.model || "-",
  };
}

function getReviewScope() {
  if (state.city === "全部城市") {
    return bundle.reviews;
  }
  return bundle.reviews.city_breakdown.find((item) => item.city === state.city) || bundle.reviews;
}

function getCategoryScope() {
  if (state.city === "全部城市") {
    return bundle.consumption.category_share;
  }
  return bundle.consumption.city_category_detail
    .filter((item) => item.city === state.city)
    .map((item) => ({ name: item.category, value: item.amount_100m }));
}

function getSelectedReviewCount(city) {
  const reviewScope = bundle.reviews.city_breakdown.find((item) => item.city === city);
  if (!reviewScope) {
    return 0;
  }
  return reviewScope.sentiment_distribution.reduce((sum, item) => sum + item.value, 0);
}

function buildHolidaySummary() {
  if (state.city === "全部城市") {
    return bundle.flow.holiday_trend;
  }
  const selectedCity = getSelectedCity();
  const totalVisitors = bundle.overview.city_rank.reduce((sum, item) => sum + item.visitors_10k, 0);
  const share = selectedCity ? selectedCity.visitors_10k / totalVisitors : 1;
  return bundle.flow.holiday_trend.map((item) => ({
    ...item,
    visitors_10k: Number((item.visitors_10k * share).toFixed(2)),
    revenue_100m: Number((item.revenue_100m * share).toFixed(2)),
  }));
}

function getProfileScope() {
  if (state.city === "全部城市") {
    return {
      cards: bundle.profiles.segment_summary,
      scatter_points: bundle.profiles.scatter_points,
      source_region_rank: bundle.profiles.source_region_rank,
    };
  }
  const cityProfile = bundle.profiles.city_breakdown.find((item) => item.city === state.city);
  if (!cityProfile) {
    return {
      cards: bundle.profiles.segment_summary,
      scatter_points: bundle.profiles.scatter_points,
      source_region_rank: bundle.profiles.source_region_rank,
    };
  }
  const segmentMeta = new Map(bundle.profiles.segment_summary.map((item) => [item.segment_id, item]));
  const cards = cityProfile.segment_distribution.map((item) => ({
    ...(segmentMeta.get(item.segment_id) || {}),
    ...item,
  }));
  const scatterPoints = cityProfile.segment_distribution.map((item) => ({
    segment_id: item.segment_id,
    label: item.label,
    count: item.count,
    share: item.share,
    avg_rating: item.avg_rating,
    avg_sentiment: item.avg_sentiment,
    dominant_theme: item.dominant_theme,
  }));
  return {
    cards,
    scatter_points: scatterPoints,
    source_region_rank: cityProfile.source_region_rank,
  };
}

function filterByRange(monthLabel) {
  const monthNo = Number(String(monthLabel).split("-")[1]);
  const bucket = bundle.flow.time_buckets[state.range] || [];
  return bucket.includes(monthNo);
}

function displayTheme(theme) {
  const map = {
    "自然风光": "山水观光",
    "交通组织": "交通组织",
    "住宿餐饮": "食宿消费",
    "文化体验": "文化体验",
    "亲子休闲": "休闲亲子",
    "综合体验": "综合体验",
  };
  return map[theme] || theme || "综合体验";
}

function formatNumber(value) {
  return Number(value).toLocaleString("zh-CN", {
    minimumFractionDigits: Number(value) % 1 === 0 ? 0 : 1,
    maximumFractionDigits: 1,
  });
}

function formatCompactCount(value) {
  const numeric = Number(value || 0);
  if (numeric >= 10000) {
    return `${(numeric / 10000).toFixed(1)}万`;
  }
  return numeric.toLocaleString("zh-CN");
}

function formatPercent(value) {
  return `${(Number(value || 0) * 100).toFixed(1)}%`;
}

function normalizeScenicName(name) {
  const map = {
    "黄果树景区": "黄果树瀑布",
    "荔波小七孔景区": "荔波小七孔",
    "万峰林景区": "万峰林",
    "马岭河峡谷景区": "马岭河峡谷",
    "荔波大七孔景区": "荔波大七孔",
    "龙宫景区": "龙宫",
    "天河潭旅游度假区": "天河潭",
    "贵州乌江寨国际旅游度假区": "乌江寨国际旅游度假区",
    "荔波茂兰自然保护区": "茂兰自然保护区",
    "荔波樟江风景名胜区": "樟江风景名胜区",
    "西江千户苗寨景区-观景台": "西江千户苗寨观景台",
    "西江千户苗寨-田园观光区": "西江千户苗寨田园观光区",
    "《美丽西江》大型歌舞演出": "美丽西江歌舞演出",
    "遵义《伟大转折》实景演出": "伟大转折实景演出",
    "黄果树大瀑布夜游": "黄果树夜游",
    "飞越黄果树-360极限飞球": "飞越黄果树",
    "黄果树坝陵河大桥": "坝陵河大桥",
    "西江夜景": "西江夜景观赏区",
    "亚木沟风景区": "亚木沟",
    "云舍景区": "云舍",
    "老金顶": "梵净山老金顶",
    "红云金顶": "梵净山红云金顶",
    "青龙洞": "青龙洞古建筑群",
    "镇远石屏山": "石屏山",
    "高过河漂流": "高过河",
    "贵州高过河风景名胜区": "高过河风景名胜区",
    "郎德苗寨景区": "郎德苗寨",
    "天星桥景区": "天星桥",
  };
  return map[name] || name;
}
