from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"

DEFAULT_TARGETS = RAW_DIR / "ctrip_targets.csv"
DEFAULT_REVIEWS_OUTPUT = RAW_DIR / "ctrip_reviews.csv"
DEFAULT_META_OUTPUT = RAW_DIR / "ctrip_scenic_meta.csv"

NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json" crossorigin="anonymous">(.*?)</script>',
    re.S,
)
CTRIP_DATE_RE = re.compile(r"/Date\((\d+)([+-]\d{4})\)/")
BUSINESS_ID_RE = re.compile(r"/(\d+)\.html")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://you.ctrip.com/",
}

API_HEADERS = {
    **HEADERS,
    "Content-Type": "application/json",
}

REQUIRED_TARGET_COLUMNS = ["city", "place_url", "scenic_name", "fallback_url"]
REVIEW_COLUMNS = [
    "review_id",
    "scenic_name",
    "city",
    "publish_date",
    "rating",
    "content",
    "source_url",
    "source",
    "user_nick",
    "district_name",
    "ip_located_name",
    "useful_count",
    "comment_url",
    "tourist_type_display",
]
META_COLUMNS = [
    "scenic_name",
    "city",
    "district_name",
    "comment_count",
    "comment_score",
    "heat_score",
    "address",
    "source_url",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Scrape live Ctrip scenic reviews for the dashboard.")
    parser.add_argument("--targets", default=str(DEFAULT_TARGETS), help="Target CSV path.")
    parser.add_argument("--reviews-output", default=str(DEFAULT_REVIEWS_OUTPUT), help="Review CSV output path.")
    parser.add_argument("--meta-output", default=str(DEFAULT_META_OUTPUT), help="Scenic metadata CSV output path.")
    parser.add_argument("--max-comments-per-spot", type=int, default=2000, help="Maximum comments to keep per scenic.")
    parser.add_argument("--page-size", type=int, default=20, help="Comments fetched per API page.")
    parser.add_argument("--request-interval", type=float, default=0.8, help="Sleep interval between scenic targets in seconds.")
    parser.add_argument("--page-interval", type=float, default=0.08, help="Sleep interval between pagination requests in seconds.")
    parser.add_argument("--retry-count", type=int, default=3, help="Retry count for each request.")
    parser.add_argument("--retry-backoff", type=float, default=1.4, help="Backoff factor between retries.")
    return parser.parse_args()


def fetch_text(url: str, session: requests.Session, retry_count: int, retry_backoff: float, timeout: int = 20) -> str:
    last_error: Exception | None = None
    for attempt in range(1, retry_count + 1):
        try:
            response = session.get(url, timeout=timeout, headers=HEADERS)
            response.raise_for_status()
            return response.text
        except requests.RequestException as exc:
            last_error = exc
            if attempt == retry_count:
                break
            time.sleep(retry_backoff * attempt)
    raise RuntimeError(f"请求失败: {url} -> {last_error}")


def post_json(url: str, payload: dict[str, Any], session: requests.Session, retry_count: int, retry_backoff: float, timeout: int = 20) -> dict[str, Any]:
    last_error: Exception | None = None
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    for attempt in range(1, retry_count + 1):
        try:
            response = session.post(url, data=body, timeout=timeout, headers=API_HEADERS)
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            if attempt == retry_count:
                break
            time.sleep(retry_backoff * attempt)
    raise RuntimeError(f"接口请求失败: {url} -> {last_error}")


def extract_next_data(html: str) -> dict[str, Any]:
    match = NEXT_DATA_RE.search(html)
    if not match:
        raise ValueError("页面中未找到 __NEXT_DATA__。")
    payload = json.loads(match.group(1))
    return payload["props"]["pageProps"]["initialState"]


def normalize_name(value: str) -> str:
    return re.sub(r"\s+", "", value or "").replace("·", "").replace("-", "")


def collect_poi_candidates(obj: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(obj, dict):
        if isinstance(obj.get("poiList"), list):
            for item in obj["poiList"]:
                if isinstance(item, dict):
                    found.append(item)
        for value in obj.values():
            found.extend(collect_poi_candidates(value))
    elif isinstance(obj, list):
        for item in obj:
            found.extend(collect_poi_candidates(item))
    return found


def resolve_scenic_url(target: dict[str, str], session: requests.Session, retry_count: int, retry_backoff: float) -> str:
    place_html = fetch_text(target["place_url"], session, retry_count=retry_count, retry_backoff=retry_backoff)
    place_data = extract_next_data(place_html)
    candidates = collect_poi_candidates(place_data)

    scenic_name = normalize_name(target["scenic_name"])
    exact_match = None
    fuzzy_match = None

    for item in candidates:
        candidate_name = normalize_name(str(item.get("name", "")))
        jump_url = str(item.get("jumpUrl", "")).strip()
        if not jump_url:
            continue
        if candidate_name == scenic_name:
            exact_match = jump_url
            break
        if scenic_name in candidate_name or candidate_name in scenic_name:
            fuzzy_match = jump_url

    if exact_match:
        return exact_match
    if fuzzy_match:
        return fuzzy_match
    if target.get("fallback_url"):
        return target["fallback_url"]
    raise ValueError(f"未能在目的地页中解析到景区链接: {target['scenic_name']}")


def parse_ctrip_date(value: str) -> str:
    if not value:
        return ""
    match = CTRIP_DATE_RE.search(value)
    if not match:
        return ""
    timestamp_ms = int(match.group(1))
    offset_raw = match.group(2)
    sign = 1 if offset_raw.startswith("+") else -1
    hours = int(offset_raw[1:3])
    minutes = int(offset_raw[3:5])
    tz = timezone(sign * timedelta(hours=hours, minutes=minutes))
    return datetime.fromtimestamp(timestamp_ms / 1000, tz=tz).strftime("%Y-%m-%d")


def clean_text(value: str) -> str:
    text = str(value or "").replace("\r", "\n").replace("\u00a0", " ")
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def extract_business_id(url: str) -> int:
    match = BUSINESS_ID_RE.search(url)
    if not match:
        raise ValueError(f"无法从链接解析 businessId: {url}")
    return int(match.group(1))


def normalize_comment_item(item: dict[str, Any], scenic_name: str, city: str, district_name: str, source_url: str) -> dict[str, Any] | None:
    comment_id = item.get("commentId")
    content = clean_text(item.get("content", ""))
    publish_date = parse_ctrip_date(str(item.get("publishTime") or ""))
    if not comment_id or not content or not publish_date:
        return None

    user_info = item.get("userInfo") or {}
    return {
        "review_id": str(comment_id),
        "scenic_name": scenic_name,
        "city": city,
        "publish_date": publish_date,
        "rating": int(item.get("score") or 0),
        "content": content,
        "source_url": source_url,
        "source": "ctrip",
        "user_nick": str(user_info.get("userNick") or "").strip(),
        "district_name": district_name,
        "ip_located_name": str(item.get("ipLocatedName") or "").strip(),
        "useful_count": int(item.get("usefulCount") or 0),
        "comment_url": str(item.get("jumpH5Url") or "").strip(),
        "tourist_type_display": str(item.get("touristTypeDisplay") or "").strip(),
    }


def fetch_comment_pages(
    scenic_url: str,
    scenic_name: str,
    city: str,
    district_name: str,
    session: requests.Session,
    max_comments_per_spot: int,
    page_size: int,
    page_interval: float,
    retry_count: int,
    retry_backoff: float,
) -> list[dict[str, Any]]:
    business_id = extract_business_id(scenic_url)
    api_url = "https://m.ctrip.com/restapi/soa2/13444/json/getCommentCollapseList"
    comments: list[dict[str, Any]] = []
    page_index = 1
    total_count: int | None = None
    empty_page_streak = 0

    while len(comments) < max_comments_per_spot:
        payload = {
            "contentType": "json",
            "arg": {
                "poiId": None,
                "sourceType": 1,
                "resourceId": business_id,
                "resourceType": 11,
                "pageIndex": page_index,
                "pageSize": page_size,
                "sortType": 3,
                "commentTagId": 0,
                "collapseType": 0,
                "channelType": 7,
                "videoImageSize": "700_392",
                "starType": 0,
                "pageType": 1,
            },
        }
        response = post_json(api_url, payload, session, retry_count=retry_count, retry_backoff=retry_backoff)
        result = response.get("result") or {}
        items = result.get("items") or []
        if total_count is None:
            total_count = int(result.get("totalCount") or 0)
        if not items:
            empty_page_streak += 1
            if empty_page_streak >= 3:
                break
            page_index += 1
            time.sleep(max(page_interval, 0))
            continue
        empty_page_streak = 0

        page_comments = []
        for item in items:
            normalized = normalize_comment_item(item, scenic_name, city, district_name, scenic_url)
            if normalized:
                page_comments.append(normalized)
        comments.extend(page_comments)

        if total_count and len(comments) >= total_count:
            break
        if page_index * page_size >= max_comments_per_spot:
            break
        page_index += 1
        time.sleep(max(page_interval, 0))

    deduped = pd.DataFrame(comments).drop_duplicates(subset=["review_id"]) if comments else pd.DataFrame()
    if deduped.empty:
        return []
    if len(deduped) > max_comments_per_spot:
        deduped = deduped.head(max_comments_per_spot)
    return deduped.to_dict(orient="records")


def extract_scenic_payload(
    target: dict[str, str],
    session: requests.Session,
    max_comments_per_spot: int,
    page_size: int,
    page_interval: float,
    retry_count: int,
    retry_backoff: float,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    scenic_url = resolve_scenic_url(target, session=session, retry_count=retry_count, retry_backoff=retry_backoff)
    scenic_html = fetch_text(scenic_url, session, retry_count=retry_count, retry_backoff=retry_backoff)
    scenic_data = extract_next_data(scenic_html)
    poi = scenic_data.get("poiDetail", {})
    if not poi or not poi.get("poiName"):
        raise ValueError(f"景区详情解析失败: {scenic_url}")

    meta = {
        "scenic_name": target["scenic_name"],
        "city": target["city"],
        "district_name": str(poi.get("districtName") or "").strip(),
        "comment_count": int(poi.get("commentCount") or 0),
        "comment_score": float(poi.get("commentScore") or 0),
        "heat_score": float(poi.get("heatScore") or 0),
        "address": clean_text(str(poi.get("address") or "")),
        "source_url": scenic_url,
    }

    reviews = fetch_comment_pages(
        scenic_url=scenic_url,
        scenic_name=meta["scenic_name"],
        city=target["city"],
        district_name=meta["district_name"],
        session=session,
        max_comments_per_spot=max_comments_per_spot,
        page_size=page_size,
        page_interval=page_interval,
        retry_count=retry_count,
        retry_backoff=retry_backoff,
    )
    return meta, reviews


def validate_targets(targets: pd.DataFrame) -> pd.DataFrame:
    missing = [column for column in REQUIRED_TARGET_COLUMNS if column not in targets.columns]
    if missing:
        raise ValueError(f"目标文件缺少字段: {missing}")
    data = targets.copy()
    for column in REQUIRED_TARGET_COLUMNS:
        data[column] = data[column].astype(str).str.strip()
    data = data[data["scenic_name"].ne("")]
    return data.reset_index(drop=True)


def main() -> int:
    args = parse_args()
    targets = validate_targets(pd.read_csv(Path(args.targets), encoding="utf-8"))
    reviews_output = Path(args.reviews_output)
    meta_output = Path(args.meta_output)
    reviews_output.parent.mkdir(parents=True, exist_ok=True)
    meta_output.parent.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    session.headers.update(HEADERS)

    scraped_reviews: list[dict[str, Any]] = []
    scenic_meta: list[dict[str, Any]] = []
    failures: list[str] = []

    for _, target in targets.iterrows():
        target_dict = target.to_dict()
        try:
            meta, reviews = extract_scenic_payload(
                target_dict,
                session=session,
                max_comments_per_spot=args.max_comments_per_spot,
                page_size=args.page_size,
                page_interval=args.page_interval,
                retry_count=args.retry_count,
                retry_backoff=args.retry_backoff,
            )
            scenic_meta.append(meta)
            scraped_reviews.extend(reviews)
            print(
                f"[OK] {target_dict['scenic_name']}: "
                f"{len(reviews)} 条评论 / 官方总点评 {meta['comment_count']}"
            )
        except Exception as exc:  # noqa: BLE001
            message = f"{target_dict['scenic_name']}: {exc}"
            failures.append(message)
            print(f"[FAIL] {message}", file=sys.stderr)
        time.sleep(max(args.request_interval, 0))

    reviews_df = pd.DataFrame(scraped_reviews)
    if reviews_df.empty:
        raise RuntimeError("没有抓到任何有效评论，已停止写入。")

    reviews_df = (
        reviews_df.drop_duplicates(subset=["review_id"])
        .sort_values(by=["publish_date", "scenic_name", "review_id"], ascending=[False, True, True])
        .reindex(columns=REVIEW_COLUMNS)
    )
    reviews_df.to_csv(reviews_output, index=False, encoding="utf-8-sig")

    meta_df = (
        pd.DataFrame(scenic_meta)
        .drop_duplicates(subset=["scenic_name"])
        .reindex(columns=META_COLUMNS)
    )
    meta_df.to_csv(meta_output, index=False, encoding="utf-8-sig")

    print(f"\n已写入评论数据: {reviews_output}")
    print(f"已写入景区元数据: {meta_output}")
    print(f"评论总量: {len(reviews_df)}")
    print(f"景区数量: {len(meta_df)}")

    if failures:
        print("\n以下景区抓取失败:", file=sys.stderr)
        for item in failures:
            print(f"- {item}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
