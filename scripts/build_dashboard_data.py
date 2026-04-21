from __future__ import annotations

import argparse
import json
import math
import os
import re
from collections import Counter
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("LOKY_MAX_CPU_COUNT", "1")

import jieba
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVR

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"
EXPORT_DIR = ROOT / "data" / "export"
WEB_DATA_DIR = ROOT / "web" / "data"
CTRIP_SCENIC_META_PATH = RAW_DIR / "ctrip_scenic_meta.csv"
SCENIC_CATALOG_PATH = RAW_DIR / "scenic_catalog.csv"

REQUIRED_REVIEW_COLUMNS = ["review_id", "scenic_name", "city", "publish_date", "rating", "content", "source_url", "source"]
OPTIONAL_REVIEW_COLUMNS = ["user_nick", "district_name", "ip_located_name", "useful_count", "comment_url", "tourist_type_display"]
STOPWORDS = {"景区","风景","感觉","整体","真的","比较","还是","非常","就是","有点","一个","这里","可以","时候","适合","不错","值得","我们","家人","孩子","很多","一下","但是","而且","因为","体验","游玩","贵州"}
POSITIVE_WORDS = {"震撼","漂亮","惊艳","舒服","方便","顺畅","推荐","满意","治愈","热情","丰富","干净","合理","有序","绝美","清凉","特色","烟火气","出片","很好","喜欢","壮观"}
NEGATIVE_WORDS = {"排队","拥堵","拥挤","紧张","忙不过来","商业化","一般","贵","偏高","闷热","不太方便","等车","回程车少","停车","折扣","人挤人","湿度","风大","打折扣"}
TOPIC_KEYWORDS = {
    "自然风光": ["瀑布","花海","风景","云海","峰林","峡谷","古城","草原","山顶","宝石"],
    "交通组织": ["接驳","交通","排队","停车","等车","回程","索道","自驾","高铁","缆车"],
    "住宿餐饮": ["民宿","餐饮","小吃","咖啡馆","价格","卤猪脚","冰粉","住宿","酒店"],
    "文化体验": ["苗族","表演","吊脚楼","古镇","夜景","讲解","氛围","民俗"],
    "亲子休闲": ["孩子","拍照","骑行","漂流","散步","半日游","慢慢逛","亲子"],
}
THEME_DISPLAY = {"自然风光":"山水观光","交通组织":"交通组织","住宿餐饮":"食宿消费","文化体验":"文化体验","亲子休闲":"休闲亲子","综合体验":"综合体验"}
PROVINCES = ["北京","天津","上海","重庆","河北","山西","辽宁","吉林","黑龙江","江苏","浙江","安徽","福建","江西","山东","河南","湖北","湖南","广东","海南","四川","贵州","云南","陕西","甘肃","青海","台湾","内蒙古","广西","西藏","宁夏","新疆","香港","澳门"]
NEARBY_PROVINCES = {"四川","重庆","云南","广西","湖南"}
FOCUS_SOURCE_PROVINCES = {"广东","上海","江苏","浙江","北京","福建"}
TIME_BUCKETS = {"全年": set(range(1, 13)), "旺季": {5,6,7,8,9,10}, "淡季": {1,2,3,11,12}}
MODEL_ORDER = ["LinearRegression", "Ridge", "RandomForest", "SVR"]


def ensure_dirs():
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    WEB_DATA_DIR.mkdir(parents=True, exist_ok=True)


def read_csv(name):
    return pd.read_csv(RAW_DIR / name, encoding="utf-8")


def load_scenic_spots():
    scenic_df = read_csv("scenic_spots.csv")
    if CTRIP_SCENIC_META_PATH.exists():
        scenic_meta = pd.read_csv(CTRIP_SCENIC_META_PATH, encoding="utf-8")
        scenic_df = scenic_df.merge(scenic_meta, on=["scenic_name", "city"], how="left")
        if "heat_score" in scenic_df.columns:
            scenic_df["heat_index"] = scenic_df.apply(lambda row: round(float(row["heat_score"]) * 10) if pd.notna(row["heat_score"]) else row["heat_index"], axis=1)
    return scenic_df


def load_scenic_catalog(scenic_df):
    if not SCENIC_CATALOG_PATH.exists():
        return scenic_df.sort_values(by="annual_visitors_10k", ascending=False).to_dict(orient="records")

    city_map = {
        "zhenning2356": "安顺市",
        "anshun518": "安顺市",
        "guanling1446303": "安顺市",
        "leishan2345": "黔东南州",
        "zhenyuancounty1840": "黔东南州",
        "shibing2352": "黔东南州",
        "jiangkou2334": "铜仁市",
        "libo659": "黔南州",
        "guiyang33": "贵阳市",
        "xingyi519": "黔西南州",
        "chishui549": "遵义市",
        "zunyi204": "遵义市",
        "bijie889": "毕节市",
        "zhijin2083": "毕节市",
        "liupanshui2371": "六盘水市",
    }
    scenic_name_map = {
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
    }

    catalog = pd.read_csv(SCENIC_CATALOG_PATH, encoding="utf-8-sig")
    catalog = catalog.copy()
    catalog["jump_url"] = catalog["jump_url"].astype(str).str.strip()
    catalog["scenic_name"] = catalog["scenic_name"].astype(str).str.strip()
    catalog["city"] = catalog["jump_url"].apply(
        lambda url: next((city for token, city in city_map.items() if token in url), str(url))
    )
    catalog = catalog[catalog["city"].isin(city_map.values())]
    catalog = catalog[catalog["jump_url"].str.contains("/sight/")]
    catalog["comment_count"] = pd.to_numeric(catalog["comment_count"], errors="coerce").fillna(0).astype(int)
    catalog["comment_score"] = pd.to_numeric(catalog["comment_score"], errors="coerce")
    catalog["display_name"] = catalog["scenic_name"].map(lambda name: scenic_name_map.get(name, name))

    scenic_merge = scenic_df[
        ["scenic_name", "city", "annual_visitors_10k", "heat_index", "comment_count", "comment_score", "source_url"]
    ].copy()
    scenic_merge["display_name"] = scenic_merge["scenic_name"].map(lambda name: scenic_name_map.get(name, name))
    catalog = catalog.merge(
        scenic_merge,
        on=["display_name", "city"],
        how="left",
        suffixes=("", "_known"),
    )
    catalog["scenic_name"] = catalog["display_name"]
    catalog["annual_visitors_10k"] = catalog["annual_visitors_10k"].fillna(0)
    catalog["heat_index"] = catalog["heat_index"].fillna(0)
    catalog["source_url"] = catalog["source_url"].fillna(catalog["jump_url"])
    catalog = catalog.drop(columns=["display_name"])
    catalog = catalog.drop_duplicates(subset=["city", "scenic_name"]).sort_values(
        by=["comment_count", "comment_score"],
        ascending=[False, False],
    )
    return catalog.to_dict(orient="records")


def format_people(value_10k):
    return f"{value_10k / 10000:.2f} 亿人次" if value_10k >= 10000 else f"{value_10k:.0f} 万人次"


def format_money(value_100m):
    return f"{value_100m:.0f} 亿元"


def counts_to_records(values, top_n=8):
    series = values.fillna("未知").astype(str).str.strip()
    series = series[series.ne("")]
    counts = series.value_counts().head(top_n)
    return [{"name": key, "value": int(value)} for key, value in counts.items()]


def normalize_origin(value):
    raw = str(value or "").strip()
    if not raw or raw.lower() == "nan":
        return "未知"
    cleaned = raw.replace("IP属地：", "").replace("IP属地:", "").strip()
    for province in PROVINCES:
        if province in cleaned:
            return province
    cleaned = re.sub(r"(省|市|壮族自治区|回族自治区|维吾尔自治区|自治区|特别行政区)$", "", cleaned)
    return cleaned[:8] if cleaned else "未知"


def classify_origin_group(province):
    if province == "贵州":
        return "贵州本地"
    if province in NEARBY_PROVINCES:
        return "西南周边"
    if province in FOCUS_SOURCE_PROVINCES:
        return "重点远程"
    if province == "未知":
        return "未知客源"
    return "其他跨省"


def tokenize(text):
    raw_tokens = [token.strip() for token in jieba.lcut(str(text or "")) if token.strip()]
    return [token for token in raw_tokens if len(token) > 1 and token not in STOPWORDS and not re.fullmatch(r"[\W_]+", token)]


def infer_theme(tokens, content):
    content_text = str(content or "")
    scores = {}
    for theme, keywords in TOPIC_KEYWORDS.items():
        scores[theme] = sum(token in keywords for token in tokens) + sum(keyword in content_text for keyword in keywords)
    best_theme, best_score = max(scores.items(), key=lambda item: item[1])
    return best_theme if best_score > 0 else "综合体验"


def score_sentiment(row):
    content = str(row["content"])
    rating = float(row["rating"])
    tokens = row["tokens"]
    pos_hits = sum(token in POSITIVE_WORDS for token in tokens)
    neg_hits = sum(token in NEGATIVE_WORDS for token in tokens)
    score = (rating - 3.0) * 0.7 + pos_hits * 0.9 - neg_hits * 1.0
    if re.search(r"推荐|值得|惊艳|舒服|满意|震撼|方便|壮观", content):
        score += 0.4
    if re.search(r"排队|拥堵|人挤人|偏高|一般|紧张|忙不过来", content):
        score -= 0.5
    if score >= 1.2:
        return round(score, 3), "积极"
    if score <= -0.6:
        return round(score, 3), "消极"
    return round(score, 3), "中性"


def normalize_reviews(reviews):
    missing = [column for column in REQUIRED_REVIEW_COLUMNS if column not in reviews.columns]
    if missing:
        raise ValueError(f"评论文件缺少字段: {missing}")
    data = reviews.copy()
    for column in OPTIONAL_REVIEW_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    for column in REQUIRED_REVIEW_COLUMNS + OPTIONAL_REVIEW_COLUMNS:
        if column in data.columns and column not in {"rating", "useful_count"}:
            data[column] = data[column].astype(str).str.strip()
    data["source"] = "ctrip"
    data["rating"] = pd.to_numeric(data["rating"], errors="coerce").fillna(3.0).clip(1, 5)
    data["useful_count"] = pd.to_numeric(data["useful_count"], errors="coerce").fillna(0).clip(lower=0)
    data["publish_date"] = pd.to_datetime(data["publish_date"], errors="coerce")
    data = data.dropna(subset=["publish_date"])
    data = data[data["content"].ne("")]
    data = data.drop_duplicates(subset=["review_id"]).reset_index(drop=True)
    data["publish_date"] = data["publish_date"].dt.strftime("%Y-%m-%d")
    data["tokens"] = data["content"].apply(tokenize)
    data["dominant_theme"] = data.apply(lambda row: infer_theme(row["tokens"], row["content"]), axis=1)
    sentiment = data.apply(score_sentiment, axis=1, result_type="expand")
    sentiment.columns = ["sentiment_score", "sentiment_label"]
    data = pd.concat([data, sentiment], axis=1)
    data["token_text"] = data["tokens"].apply(lambda items: "/".join(items))
    data["text_length"] = data["content"].str.len()
    data["origin_province"] = data["ip_located_name"].apply(normalize_origin)
    data["origin_group"] = data["origin_province"].apply(classify_origin_group)
    return data

def build_keyword_cloud(reviews, top_n=24):
    counter = Counter()
    for tokens in reviews["tokens"]:
        counter.update(tokens)
    return [{"name": token, "value": count} for token, count in counter.most_common(top_n)]


def build_sentiment_distribution(reviews):
    counts = reviews["sentiment_label"].value_counts().reindex(["积极", "中性", "消极"], fill_value=0)
    return [{"name": label, "value": int(value)} for label, value in counts.items()]


def build_topic_summary(reviews):
    summary = []
    for topic, keywords in TOPIC_KEYWORDS.items():
        matched = reviews[reviews["dominant_theme"].eq(topic)].copy()
        if matched.empty:
            matched = reviews[reviews["content"].apply(lambda text: any(keyword in str(text) for keyword in keywords))]
        if matched.empty:
            continue
        token_counter = Counter()
        for tokens in matched["tokens"]:
            token_counter.update(token for token in tokens if token in keywords)
        summary.append({
            "topic": topic,
            "mentions": int(len(matched)),
            "avg_sentiment": round(float(matched["sentiment_score"].mean()), 3),
            "keywords": [token for token, _ in token_counter.most_common(3)],
            "insight": f"{topic}在评论中出现 {len(matched)} 次，是游客关注度较高的体验维度。",
        })
    summary.sort(key=lambda item: item["mentions"], reverse=True)
    return summary[:5]


def build_scenic_sentiment_rank(reviews):
    grouped = reviews.groupby(["scenic_name", "city"], as_index=False).agg(
        review_count=("review_id", "count"),
        avg_rating=("rating", "mean"),
        avg_sentiment=("sentiment_score", "mean"),
        positive_ratio=("sentiment_label", lambda labels: (labels == "积极").mean()),
    ).sort_values(by=["avg_sentiment", "review_count"], ascending=[False, False])
    grouped["avg_rating"] = grouped["avg_rating"].round(2)
    grouped["avg_sentiment"] = grouped["avg_sentiment"].round(3)
    grouped["positive_ratio"] = grouped["positive_ratio"].round(3)
    return grouped.to_dict(orient="records")


def build_city_review_breakdown(reviews):
    breakdown = []
    for city, city_df in reviews.groupby("city"):
        breakdown.append({
            "city": city,
            "review_count": int(len(city_df)),
            "sentiment_distribution": build_sentiment_distribution(city_df),
            "keyword_cloud": build_keyword_cloud(city_df, top_n=12),
            "topic_summary": build_topic_summary(city_df),
            "scenic_sentiment_rank": build_scenic_sentiment_rank(city_df)[:5],
        })
    return sorted(breakdown, key=lambda item: item["city"])


def build_segment_profile(origin_group, dominant_theme, avg_rating, avg_sentiment):
    origin_prefix = {"贵州本地": "本地周边", "西南周边": "周边跨城", "重点远程": "重点远程", "其他跨省": "跨省客源", "未知客源": "来源待识别"}.get(origin_group, "综合客源")
    theme_label = THEME_DISPLAY.get(dominant_theme, dominant_theme)
    if avg_sentiment < 1.0 or avg_rating < 4.4:
        mood = "敏感"
        label = f"{origin_prefix}{theme_label}敏感客"
    elif avg_rating >= 4.8 and avg_sentiment >= 1.8:
        mood = "高满意"
        label = f"{origin_prefix}{theme_label}高满意客"
    else:
        mood = "稳健"
        label = f"{origin_prefix}{theme_label}体验客"
    return label, [origin_group, theme_label, mood], f"以{origin_group}为主，重点关注{theme_label}，平均评分 {avg_rating:.1f} 分，平均情感分 {avg_sentiment:.2f}。"


def build_profiles(reviews):
    if reviews.empty:
        return {"generated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"), "segment_summary": [], "scatter_points": [], "source_region_rank": [], "city_breakdown": []}, reviews
    data = reviews.copy()
    numeric = data[["rating", "sentiment_score", "useful_count", "text_length"]].fillna(0.0)
    categorical = pd.get_dummies(data[["origin_group", "dominant_theme"]], prefix=["origin", "theme"])
    scaled = StandardScaler().fit_transform(numeric)
    matrix = scaled if categorical.empty else np.hstack([scaled, categorical.to_numpy(dtype=float)])
    unique_count = len(pd.DataFrame(matrix).round(4).drop_duplicates())
    n_clusters = 3 if len(data) >= 12 and unique_count >= 3 else (2 if len(data) >= 4 and unique_count >= 2 else 1)
    data["segment_raw"] = KMeans(n_clusters=n_clusters, n_init=20, random_state=42).fit_predict(matrix) if n_clusters > 1 else 0

    raw_segments = []
    for raw_id, segment_df in data.groupby("segment_raw"):
        origin_group = segment_df["origin_group"].mode().iloc[0]
        dominant_theme = segment_df["dominant_theme"].mode().iloc[0]
        avg_rating = float(segment_df["rating"].mean())
        avg_sentiment = float(segment_df["sentiment_score"].mean())
        label, tags, insight = build_segment_profile(origin_group, dominant_theme, avg_rating, avg_sentiment)
        sample_rows = segment_df.sort_values(by=["useful_count", "publish_date"], ascending=[False, False]).head(2).copy()
        sample_rows["excerpt"] = sample_rows["content"].str.replace(r"\s+", " ", regex=True).str.slice(0, 72)
        raw_segments.append({
            "segment_raw": int(raw_id),
            "label": label,
            "tags": tags,
            "insight": insight,
            "size": int(len(segment_df)),
            "share": round(len(segment_df) / len(data), 3),
            "avg_rating": round(avg_rating, 2),
            "avg_sentiment": round(avg_sentiment, 3),
            "dominant_origin_group": origin_group,
            "dominant_theme": dominant_theme,
            "dominant_origins": counts_to_records(segment_df["origin_province"], 3),
            "top_scenics": counts_to_records(segment_df["scenic_name"], 3),
            "sample_reviews": sample_rows[["scenic_name", "city", "publish_date", "rating", "ip_located_name", "excerpt"]].to_dict(orient="records"),
        })
    raw_segments.sort(key=lambda item: (item["size"], item["avg_sentiment"]), reverse=True)
    segment_id_map = {item["segment_raw"]: f"SEG-{index + 1:02d}" for index, item in enumerate(raw_segments)}
    data["segment_id"] = data["segment_raw"].map(segment_id_map)
    segment_summary = [{**item, "segment_id": segment_id_map[item["segment_raw"]]} for item in raw_segments]
    scatter_points = [{"segment_id": item["segment_id"], "label": item["label"], "size": item["size"], "share": item["share"], "avg_rating": item["avg_rating"], "avg_sentiment": item["avg_sentiment"], "dominant_origin_group": item["dominant_origin_group"], "dominant_theme": item["dominant_theme"]} for item in segment_summary]
    city_breakdown = []
    for city, city_df in data.groupby("city"):
        segment_distribution = []
        for segment_id, segment_df in city_df.groupby("segment_id"):
            meta = next(item for item in segment_summary if item["segment_id"] == segment_id)
            segment_distribution.append({
                "segment_id": segment_id,
                "label": meta["label"],
                "count": int(len(segment_df)),
                "share": round(len(segment_df) / len(city_df), 3),
                "avg_rating": round(float(segment_df["rating"].mean()), 2),
                "avg_sentiment": round(float(segment_df["sentiment_score"].mean()), 3),
                "dominant_origins": counts_to_records(segment_df["origin_province"], 3),
                "top_scenics": counts_to_records(segment_df["scenic_name"], 3),
                "dominant_theme": segment_df["dominant_theme"].mode().iloc[0],
                "sample_reviews": segment_df.sort_values(by=["useful_count", "publish_date"], ascending=[False, False]).head(1).assign(excerpt=lambda frame: frame["content"].str.replace(r"\s+", " ", regex=True).str.slice(0, 72))[["scenic_name", "publish_date", "rating", "excerpt"]].to_dict(orient="records"),
            })
        segment_distribution.sort(key=lambda item: item["count"], reverse=True)
        city_breakdown.append({"city": city, "review_count": int(len(city_df)), "source_region_rank": counts_to_records(city_df["origin_province"], 8), "segment_distribution": segment_distribution})
    return {"generated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"), "segment_summary": segment_summary, "scatter_points": scatter_points, "source_region_rank": counts_to_records(data["origin_province"], 10), "city_breakdown": sorted(city_breakdown, key=lambda item: item["city"])} , data


def make_time_features(periods):
    index = np.arange(1, len(periods) + 1)
    month_no = periods.dt.month if hasattr(periods, "dt") else periods.month
    return pd.DataFrame({"t": index, "t2": index ** 2, "month_no": month_no, "sin12": np.sin(2 * np.pi * month_no / 12), "cos12": np.cos(2 * np.pi * month_no / 12)})


def create_regression_models():
    return {
        "LinearRegression": LinearRegression(),
        "Ridge": Ridge(alpha=1.0),
        "RandomForest": RandomForestRegressor(n_estimators=300, max_depth=4, random_state=42),
        "SVR": Pipeline([("scaler", StandardScaler()), ("model", SVR(C=10.0, epsilon=0.1, kernel="rbf"))]),
    }


def metrics_dict(y_true, y_pred):
    return {"mae": round(float(mean_absolute_error(y_true, y_pred)), 4), "rmse": round(float(math.sqrt(mean_squared_error(y_true, y_pred))), 4), "r2": round(float(r2_score(y_true, y_pred)), 4) if len(y_true) > 1 else 0.0}


def run_forecast_models(monthly_df, horizon=3):
    df = monthly_df.copy()
    df["month"] = pd.to_datetime(df["month"])
    df = df.sort_values("month").reset_index(drop=True)
    periods = df["month"].dt.to_period("M")
    features = make_time_features(periods)
    test_size = 3 if len(df) >= 9 else max(1, len(df) // 4)
    split_index = max(3, len(df) - test_size)
    X_train, X_test = features.iloc[:split_index], features.iloc[split_index:]
    future_periods = pd.period_range(periods.iloc[-1] + 1, periods.iloc[-1] + horizon, freq="M")
    future_features = make_time_features(future_periods)
    future_months = [str(period) for period in future_periods]
    results = {"visitors": [], "revenue": []}
    best_models = {}
    future_by_model = {name: {} for name in MODEL_ORDER}
    for target_key, column in {"visitors": "visitors_10k", "revenue": "revenue_100m"}.items():
        y_train = df[column].iloc[:split_index].to_numpy(dtype=float)
        y_test = df[column].iloc[split_index:].to_numpy(dtype=float)
        best = None
        for name, model in create_regression_models().items():
            model.fit(X_train, y_train)
            test_pred = model.predict(X_test)
            future_pred = model.predict(future_features)
            record = {
                "model": name,
                "target": target_key,
                **metrics_dict(y_test, test_pred),
                "validation_months": [str(period) for period in periods.iloc[split_index:]],
                "validation_actual": [round(float(value), 2) for value in y_test],
                "validation_pred": [round(float(value), 2) for value in test_pred],
                "future_months": future_months,
                "future_pred": [round(float(value), 2) for value in future_pred],
            }
            results[target_key].append(record)
            future_by_model[name][target_key] = record["future_pred"]
            if best is None or record["mae"] < best["mae"]:
                best = record
        best_models[target_key] = best
    future_forecast = []
    for i, month in enumerate(future_months):
        future_forecast.append({
            "month": month,
            "visitors_10k": best_models["visitors"]["future_pred"][i],
            "revenue_100m": best_models["revenue"]["future_pred"][i],
            "visitor_model": best_models["visitors"]["model"],
            "revenue_model": best_models["revenue"]["model"],
        })
    return {"models": results, "best_models": best_models, "future_forecast": future_forecast, "future_by_model": future_by_model}

def build_overview(city_df, scenic_df, reviews_df, scenic_catalog):
    total_visitors = float(city_df["visitors_10k"].sum())
    total_revenue = float(city_df["revenue_100m"].sum())
    scenic_count = int(len(scenic_catalog))
    review_count = int(reviews_df["review_id"].nunique())
    return {
        "updated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
        "kpis": [
            {"id": "visitors", "label": "游客总量", "value": round(total_visitors, 2), "unit": "万人次", "display": format_people(total_visitors)},
            {"id": "revenue", "label": "旅游收入", "value": round(total_revenue, 2), "unit": "亿元", "display": format_money(total_revenue)},
            {"id": "scenic", "label": "热点景区", "value": scenic_count, "unit": "个", "display": f"{scenic_count} 个"},
            {"id": "reviews", "label": "评论总量", "value": review_count, "unit": "条", "display": f"{review_count} 条"},
        ],
        "city_rank": city_df.sort_values(by="visitors_10k", ascending=False).to_dict(orient="records"),
        "scenic_points": scenic_df.sort_values(by="annual_visitors_10k", ascending=False).to_dict(orient="records"),
        "scenic_catalog": scenic_catalog,
    }


def build_flow(city_df, monthly_df, holiday_df, scenic_df):
    monthly_df = monthly_df.copy()
    monthly_df["month_no"] = pd.to_datetime(monthly_df["month"]).dt.month
    city_heat = city_df[["city", "map_name", "visitors_10k", "revenue_100m", "lon", "lat"]].rename(columns={"city": "name", "visitors_10k": "value"}).to_dict(orient="records")
    scenic_columns = ["scenic_name", "city", "annual_visitors_10k", "heat_index", "lon", "lat"]
    for optional_column in ["comment_count", "comment_score", "source_url", "district_name"]:
        if optional_column in scenic_df.columns:
            scenic_columns.append(optional_column)
    scenic_heat = scenic_df[scenic_columns].rename(columns={"annual_visitors_10k": "value"}).to_dict(orient="records")
    visitor_weights = monthly_df["visitors_10k"] / monthly_df["visitors_10k"].sum()
    revenue_weights = monthly_df["revenue_100m"] / monthly_df["revenue_100m"].sum()
    city_monthly_estimate = []
    for _, row in city_df.iterrows():
        for index, month_row in monthly_df.iterrows():
            city_monthly_estimate.append({
                "city": row["city"], "map_name": row["map_name"], "month": month_row["month"], "month_no": int(month_row["month_no"]),
                "visitors_10k": round(float(row["visitors_10k"] * visitor_weights.iloc[index]), 2),
                "revenue_100m": round(float(row["revenue_100m"] * revenue_weights.iloc[index]), 2),
            })
    return {
        "monthly_trend": monthly_df[["month", "visitors_10k", "revenue_100m"]].to_dict(orient="records"),
        "holiday_trend": holiday_df.to_dict(orient="records"),
        "city_heat": city_heat,
        "scenic_heat": scenic_heat,
        "city_monthly_estimate": city_monthly_estimate,
        "time_buckets": {key: sorted(list(value)) for key, value in TIME_BUCKETS.items()},
        "forecast": run_forecast_models(monthly_df[["month", "visitors_10k", "revenue_100m"]]),
    }


def build_reviews(reviews_df):
    return {
        "source": "ctrip",
        "sentiment_distribution": build_sentiment_distribution(reviews_df),
        "keyword_cloud": build_keyword_cloud(reviews_df),
        "topic_summary": build_topic_summary(reviews_df),
        "scenic_sentiment_rank": build_scenic_sentiment_rank(reviews_df),
        "city_breakdown": build_city_review_breakdown(reviews_df),
    }


def build_consumption(consumption_df, city_df, monthly_df, impact_df):
    category_share = consumption_df.groupby("category", as_index=False)["amount_100m"].sum().rename(columns={"category": "name", "amount_100m": "value"}).sort_values(by="value", ascending=False).to_dict(orient="records")
    city_compare = consumption_df.groupby("city", as_index=False)["amount_100m"].sum().rename(columns={"amount_100m": "value"}).sort_values(by="value", ascending=False).to_dict(orient="records")
    monthly_df = monthly_df.copy()
    monthly_df["avg_spend_yuan"] = (monthly_df["revenue_100m"] * 10000 / monthly_df["visitors_10k"]).round(2)
    impact_df = impact_df.copy()
    impact_df["impact_score"] = (impact_df["lodging_index"] * 0.35 + impact_df["catering_index"] * 0.35 + impact_df["retail_index"] * 0.20 + impact_df["jobs_index"] * 0.10).round(2)
    return {
        "category_share": category_share,
        "city_compare": city_compare,
        "price_trend": monthly_df[["month", "avg_spend_yuan"]].to_dict(orient="records"),
        "scenic_impact": impact_df.sort_values(by="impact_score", ascending=False).to_dict(orient="records"),
        "city_category_detail": consumption_df.to_dict(orient="records"),
        "city_reference": city_df[["city", "revenue_100m", "visitors_10k"]].to_dict(orient="records"),
    }


def build_recommendations(overview, flow, reviews, consumption, profiles):
    top_city = overview["city_rank"][0]
    total_visitors = sum(item["visitors_10k"] for item in overview["city_rank"])
    top_city_share = top_city["visitors_10k"] / total_visitors if total_visitors else 0
    monthly_trend = pd.DataFrame(flow["monthly_trend"])
    off_season = monthly_trend.nsmallest(2, "visitors_10k")["month"].tolist()
    peak_season = monthly_trend.nlargest(2, "visitors_10k")["month"].tolist()
    lowest_scenic = sorted(reviews["scenic_sentiment_rank"], key=lambda item: item["avg_sentiment"])[0]
    top_topic = sorted(reviews["topic_summary"], key=lambda item: item["mentions"], reverse=True)[0]
    top_category = sorted(consumption["category_share"], key=lambda item: item["value"], reverse=True)[0]
    top_impact = consumption["scenic_impact"][0]
    top_source = profiles["source_region_rank"][0] if profiles["source_region_rank"] else {"name": "未知", "value": 0}
    top_segment = profiles["segment_summary"][0] if profiles["segment_summary"] else None
    visitor_best = flow["forecast"]["best_models"]["visitors"]
    revenue_best = flow["forecast"]["best_models"]["revenue"]
    cards = [
        {"title": "优化核心城市引流协同", "evidence": f"{top_city['city']}游客规模占全省约 {top_city_share:.1%}，市场热度集中。", "insight": "综合交通节点具备强吸附能力，外围州市场仍有联动提升空间。", "action": "围绕高铁和机场客流，设计向安顺、黔东南、黔南的联票线路和分流营销活动。"},
        {"title": "针对淡季做主题化产品补位", "evidence": f"淡季月份主要集中在 {off_season[0]}、{off_season[1]}，旺季高峰出现在 {peak_season[0]}、{peak_season[1]}。", "insight": "贵州旅游季节波动明显，淡季更依赖活动策划、住宿联动和短途休闲产品来维持客流。", "action": "淡季重点推出温泉康养、古镇夜游、周末自驾等低门槛产品，并叠加住宿优惠券提升转化。"},
        {"title": "优先修复评论中的交通与排队痛点", "evidence": f"评论中最集中的主题是“{top_topic['topic']}”，当前口碑相对偏弱的景区为 {lowest_scenic['scenic_name']}。", "insight": "游客对接驳、停车、排队的感知最直接，尤其在节假日高峰期容易拉低整体评价。", "action": "在热门景区增加分时预约、停车诱导、接驳班次和高峰期现场引导，优先改善高频负面触点。"},
        {"title": "围绕高占比消费链条做配套升级", "evidence": f"游客消费中占比最高的是{top_category['name']}，{top_impact['scenic_name']}对周边业态带动最强。", "insight": "住宿与餐饮仍是最稳的消费抓手，核心景区停留时长越高，越能带动周边二次消费。", "action": "围绕高热景区布局特色民宿、夜间餐饮和伴手礼组合包，提高景区周边留宿率与客单价。"},
        {"title": "引入多模型客流预测辅助排班", "evidence": f"当前已并行训练 4 个预测模型，游客规模最佳模型为 {visitor_best.get('model')}，旅游收入最佳模型为 {revenue_best.get('model')}。", "insight": "多模型对比可以降低单模型偏差，适合用于月度排班、营销节奏和景区承载预判。", "action": "在论文或答辩中展示 4 个模型的 MAE、RMSE 和未来 3 个月预测结果，将预测模块作为决策支持增强项。"},
    ]
    if top_segment:
        cards.append({"title": "按客源地与画像做精准触达", "evidence": f"评论客源地中 {top_source['name']} 出现频次最高，主力客群为“{top_segment['label']}”。", "insight": "重点客源地和高满意客群已经形成稳定口碑，适合进一步强化分层营销和内容投放。", "action": f"针对 {top_source['name']} 等重点客源地，围绕“{top_segment['label']}”偏好的内容做短视频投放、周末线路推荐和景区联动促销。"})
    return {"generated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"), "cards": cards}


def clean_for_json(value):
    if isinstance(value, dict):
        return {key: clean_for_json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [clean_for_json(item) for item in value]
    if isinstance(value, tuple):
        return [clean_for_json(item) for item in value]
    if isinstance(value, pd.Timestamp):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return None if math.isnan(float(value)) else float(value)
    if isinstance(value, float):
        return None if math.isnan(value) else value
    return value


def write_json(name, payload):
    cleaned = clean_for_json(payload)
    text = json.dumps(cleaned, ensure_ascii=False, indent=2, allow_nan=False)
    (EXPORT_DIR / name).write_text(text, encoding="utf-8")
    (WEB_DATA_DIR / name).write_text(text, encoding="utf-8")


def export_processed_tables(reviews_df, consumption_df, flow_payload):
    review_export_columns = REQUIRED_REVIEW_COLUMNS + OPTIONAL_REVIEW_COLUMNS + ["sentiment_score", "sentiment_label", "origin_province", "origin_group", "dominant_theme", "segment_id", "token_text"]
    reviews_df[review_export_columns].to_csv(PROCESSED_DIR / "normalized_reviews.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(build_scenic_sentiment_rank(reviews_df)).to_csv(PROCESSED_DIR / "sentiment_by_scenic.csv", index=False, encoding="utf-8-sig")
    reviews_df[["review_id", "scenic_name", "city", "publish_date", "rating", "sentiment_label", "origin_province", "origin_group", "dominant_theme", "segment_id"]].to_csv(PROCESSED_DIR / "market_segments.csv", index=False, encoding="utf-8-sig")
    consumption_df.groupby("category", as_index=False)["amount_100m"].sum().sort_values(by="amount_100m", ascending=False).to_csv(PROCESSED_DIR / "consumption_summary.csv", index=False, encoding="utf-8-sig")
    rows = []
    for target, items in flow_payload["forecast"]["models"].items():
        for item in items:
            rows.append({"target": target, "model": item["model"], "mae": item["mae"], "rmse": item["rmse"], "r2": item["r2"], "future_months": ",".join(item["future_months"]), "future_pred": ",".join(map(str, item["future_pred"]))})
    pd.DataFrame(rows).to_csv(PROCESSED_DIR / "forecast_model_metrics.csv", index=False, encoding="utf-8-sig")


def main():
    argparse.ArgumentParser(description="Build dashboard JSON files for the Guizhou tourism project.").parse_args()
    ensure_dirs()
    city_df = read_csv("tourism_city_stats.csv")
    monthly_df = read_csv("monthly_flow.csv")
    holiday_df = read_csv("holiday_flow.csv")
    consumption_df = read_csv("consumption.csv")
    scenic_df = load_scenic_spots()
    impact_df = read_csv("scenic_impact.csv")
    reviews_df = normalize_reviews(read_csv("ctrip_reviews.csv"))
    profiles_payload, profiled_reviews = build_profiles(reviews_df)
    scenic_catalog = load_scenic_catalog(scenic_df)
    overview = build_overview(city_df, scenic_df, profiled_reviews, scenic_catalog)
    flow = build_flow(city_df, monthly_df, holiday_df, scenic_df)
    reviews = build_reviews(profiled_reviews)
    consumption = build_consumption(consumption_df, city_df, monthly_df, impact_df)
    recommendations = build_recommendations(overview, flow, reviews, consumption, profiles_payload)
    write_json("overview.json", overview)
    write_json("flow.json", flow)
    write_json("reviews.json", reviews)
    write_json("consumption.json", consumption)
    write_json("recommendations.json", recommendations)
    write_json("profiles.json", profiles_payload)
    export_processed_tables(profiled_reviews, consumption_df, flow)
    print("Dashboard data built successfully.")
    print(f"Web JSON output: {WEB_DATA_DIR}")
    print(f"Export JSON output: {EXPORT_DIR}")
    print(f"Processed tables: {PROCESSED_DIR}")


if __name__ == "__main__":
    main()
