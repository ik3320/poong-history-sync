import datetime
import json
import os
import time
import requests


GAS_WEB_APP_URL = os.environ.get(
    "GAS_WEB_APP_URL",
    "https://script.google.com/macros/s/AKfycbzqW473sr-eT9bhaVEGnqCxLVmSyxQilqvBqZ3eIaj9D87mOdOf7Tm8qVbAta78lzz1ng/exec",
).strip()

USE_VERSION_2 = False  # True면 '스타대학2' 대상 (getPoongHistoryTargets2 / updatePoongTodayHistory2)
START_YEAR = 2025
START_MONTH = 1
CHUNK_SIZE = 300

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://poong.today/",
}


def get_target_months(start_year: int, start_month: int) -> list[str]:
    now = datetime.datetime.now()
    y, m = start_year, start_month
    months = []
    while (y, m) <= (now.year, now.month):
        months.append(f"{y:04d}-{m:02d}")
        if m == 12:
            y += 1
            m = 1
        else:
            m += 1
    return months


def fetch_month_map(ym: str) -> dict[str, dict[str, float]]:
    year_str, month_str = ym.split("-")
    formatted_month = str(int(month_str))
    url = (
        f"https://static.poong.today/chart/get"
        f"?ctype=month&ks=false&year={year_str}&month={formatted_month}&day=undefined"
    )

    for attempt in range(1, 4):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            resp.raise_for_status()
            data = resp.json()
            api_map: dict[str, dict[str, float]] = {}

            items = data.get("b")
            if isinstance(items, list):
                for item in items:
                    streamer_id = str(item.get("i") or "").strip()
                    if not streamer_id:
                        continue
                    raw_poong = float(item.get("b") or 0)
                    seconds = float(item.get("t") or 0)
                    api_map[streamer_id] = {
                        "poong": round(raw_poong / 10000, 4),
                        "time": round(seconds / 3600, 2) if seconds > 0 else 0,
                    }
            return api_map
        except Exception as e:
            print(f"[{ym}] 조회 실패 (시도 {attempt}/3): {e}")
            time.sleep(1.5 * attempt)

    return {}


def fetch_targets(gas_url: str, is_v2: bool) -> list[dict]:
    action = "getPoongHistoryTargets2" if is_v2 else "getPoongHistoryTargets"
    resp = requests.get(gas_url, params={"action": action}, timeout=30)
    resp.raise_for_status()
    result = resp.json()
    if isinstance(result, dict) and result.get("error"):
        raise RuntimeError(f"GAS getPoongHistoryTargets 오류: {result['error']}")
    return result


def post_payload_chunks(gas_url: str, is_v2: bool, rows: list[dict]) -> None:
    action = "updatePoongTodayHistory2" if is_v2 else "updatePoongTodayHistory"
    for i in range(0, len(rows), CHUNK_SIZE):
        chunk = rows[i : i + CHUNK_SIZE]
        body = {"action": action, "payload": chunk}
        resp = requests.post(
            gas_url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json; charset=utf-8"},
            timeout=60,
        )
        resp.raise_for_status()
        print(f"전송 완료 ({i + 1}~{i + len(chunk)} / {len(rows)}): {resp.text.strip()}")


def main() -> None:
    if not GAS_WEB_APP_URL:
        raise ValueError("GAS_WEB_APP_URL 환경변수 또는 스크립트 상단 값을 설정해주세요.")

    target_months = get_target_months(START_YEAR, START_MONTH)
    print(f"대상 기간 ({len(target_months)}개월): {target_months[0]} ~ {target_months[-1]}")

    month_api_cache: dict[str, dict[str, dict[str, float]]] = {}
    for ym in target_months:
        print(f"API 호출 중... ({ym})")
        month_api_cache[ym] = fetch_month_map(ym)
        time.sleep(0.5)

    targets = fetch_targets(GAS_WEB_APP_URL, USE_VERSION_2)
    print(f"시트 대상 행 수: {len(targets)}")

    updates: list[dict] = []
    for row in targets:
        row_num = row.get("rowNum")
        s_id = str(row.get("sId") or "").strip()
        raw_year = str(row.get("year") or "").strip()
        raw_month = str(row.get("month") or "").strip()

        if not row_num or not s_id:
            continue

        current_poong = 0
        current_time = 0

        if raw_year and raw_month and raw_year != "undefined" and raw_month != "undefined":
            try:
                formatted_month = f"{int(float(raw_month)):02d}"
                row_ym = f"{raw_year}-{formatted_month}"
                entry = month_api_cache.get(row_ym, {}).get(s_id)
                if entry:
                    current_poong = entry["poong"]
                    current_time = entry["time"]
            except ValueError:
                pass

        streamer_history = {}
        for ym in target_months:
            entry = month_api_cache.get(ym, {}).get(s_id)
            streamer_history[ym] = entry if entry else {"poong": 0, "time": 0}

        updates.append({
            "rowNum": row_num,
            "poong": current_poong,
            "time": current_time,
            "historyJson": json.dumps(streamer_history, ensure_ascii=False),
        })

    print(f"업데이트 대상 레코드 수: {len(updates)}")
    if updates:
        post_payload_chunks(GAS_WEB_APP_URL, USE_VERSION_2, updates)
    print("모든 작업 완료!")


if __name__ == "__main__":
    main()
