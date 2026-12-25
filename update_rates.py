import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
RATES_FILE = "rates.json"
MODEL = "gemini-3.5-flash-lite"  # Đã đổi từ gemini-2.5-flash theo yêu cầu API

VN_TZ = timezone(timedelta(hours=7))
TODAY = datetime.now(VN_TZ).strftime("%Y-%m-%d")

PROMPT = f"""
Hôm nay là {TODAY}. Hãy tìm kiếm trên Google biểu lãi suất tiết kiệm online mới nhất (kỳ hạn 1, 3, 6, 12 tháng, đơn vị %/năm) và các gói sinh lời tự động/ví điện tử đang phổ biến tại Việt Nam cho các kênh sau:
cake (Cake by VPBank), mb (MB Bank), vpbank (VPBank), bacabank (Bac A Bank), pgbank (PGBank), hongleong (Hong Leong Bank), momo (MoMo Túi Thần Tài), lpbank (LPBank Lộc Phát 2.0), zalopay (ZaloPay Số Dư Sinh Lời), vib (VIB Siêu Lợi Suất), tcb (Techcombank Sinh Lời Tự Động), hdbank (HDBank), ncb (NCB), kienlong (KienlongBank), baoviet (BaoVietBank), vietabank (VietABank), pvcombank (PVcomBank), ocb (OCB), shb (SHB), tpbank (TPBank), sacombank (Sacombank), acb (ACB), timo (Timo by BVBank), bidv (BIDV), vietin (VietinBank), agribank (Agribank), vcb (Vietcombank).

Chỉ trả về DUY NHẤT một mảng JSON hợp lệ (không kèm markdown hay giải thích). Mỗi phần tử có cấu trúc:
{{
  "id": "cake",
  "rates": {{"1": 4.75, "3": 4.75, "6": 6.9, "12": 6.9}},
  "promoBonus": 0,
  "promoFirstOnly": false,
  "note": "Ghi chú ngắn gọn điều kiện/ưu đãi nếu có",
  "confidence": "verified",
  "sourceUrl": "https://..."
}}
Quy tắc:
- Nếu không chắc chắn số mới nhất của ngân hàng nào, đặt "confidence": "reference" (không tự bịa số ưu đãi).
- Nếu có ưu đãi cộng lãi cho khách hàng mới, điền vào promoBonus và đặt promoFirstOnly: true.
- Số lãi suất phải nằm trong khoảng 0.1 đến 15.0.
"""


def load_existing():
    if os.path.exists(RATES_FILE):
        with open(RATES_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"updatedAt": TODAY, "banks": []}


def call_gemini_with_search():
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent?key={GEMINI_API_KEY}"
    payload = {
        "contents": [{"parts": [{"text": PROMPT}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {"temperature": 0.1}
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts)
            match = re.search(r"\[.*\]", text, re.S)
            if not match:
                raise ValueError("AI không trả về mảng JSON hợp lệ.")
            return json.loads(match.group(0))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")
            print(f"API HTTP {e.code} (lần {attempt + 1}): {err_body}")
            if e.code in (429, 503) and attempt < 2:
                time.sleep(30 * (attempt + 1))
                continue
            raise


def valid_rate(val):
    return isinstance(val, (int, float)) and 0.1 <= float(val) <= 15.0


def main():
    if not GEMINI_API_KEY:
        raise RuntimeError("Thiếu biến môi trường GEMINI_API_KEY.")

    current = load_existing()
    bank_map = {b["id"]: b for b in current.get("banks", [])}

    try:
        updates = call_gemini_with_search()
    except Exception as e:
        print(f"Cảnh báo: Không cập nhật được từ Gemini API ({e}). Giữ nguyên dữ liệu cũ trong {RATES_FILE}.")
        return

    updated_count = 0
    for u in updates:
        bid = u.get("id")
        if bid not in bank_map:
            continue
        target = bank_map[bid]
        new_rates = u.get("rates", {})
        changed = False
        for term in ("1", "3", "6", "12"):
            if valid_rate(new_rates.get(term)):
                target["rates"][term] = round(float(new_rates[term]), 2)
                changed = True
        if isinstance(u.get("promoBonus"), (int, float)) and 0 <= u["promoBonus"] <= 5:
            target["promoBonus"] = round(float(u["promoBonus"]), 2)
        if isinstance(u.get("promoFirstOnly"), bool):
            target["promoFirstOnly"] = u["promoFirstOnly"]
        if u.get("note"):
            target["note"] = str(u["note"])[:140]
        target["confidence"] = "verified" if u.get("confidence") == "verified" else "reference"
        source_url = u.get("sourceUrl")
        if isinstance(source_url, str) and source_url.startswith("http"):
            target["sourceUrl"] = source_url
        if changed:
            target["updatedAt"] = TODAY
            updated_count += 1

    current["updatedAt"] = TODAY
    current["banks"] = list(bank_map.values())
    with open(RATES_FILE, "w", encoding="utf-8") as f:
        json.dump(current, f, ensure_ascii=False, indent=2)
    print(f"Đã cập nhật an toàn {updated_count} kênh vào {RATES_FILE} ({TODAY}).")


if __name__ == "__main__":
    main()
