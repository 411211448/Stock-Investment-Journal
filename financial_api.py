
import os
import requests
from datetime import date, timedelta

TWSE_URL = (
    "https://openapi.twse.com.tw/v1/"
    "opendata/t187ap03_L"
)

FINMIND_URL = (
    "https://api.finmindtrade.com/api/v4/data"
)


def get_company_info(stock_id):
    """取得上市公司基本資料"""

    try:
        response = requests.get(
            TWSE_URL,
            timeout=15
        )
        response.raise_for_status()

        for company in response.json():
            code = str(
                company.get("公司代號", "")
            ).strip()

            if code == stock_id:
                return {
                    "code": code,
                    "name": company.get(
                        "公司名稱", "無資料"
                    ),
                    "industry": company.get(
                        "產業別", "無資料"
                    ),
                    "chairman": company.get(
                        "董事長", "無資料"
                    ),
                    "address": company.get(
                        "住址", "無資料"
                    )
                }

    except (requests.RequestException, ValueError):
        return None

    return None


def get_monthly_revenue(stock_id):
    """取得最近12個月的營收"""

    start_date = (
        date.today() - timedelta(days=450)
    ).isoformat()

    params = {
        "dataset": "TaiwanStockMonthRevenue",
        "data_id": stock_id,
        "start_date": start_date
    }

    token = os.getenv("FINMIND_TOKEN")

    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        response = requests.get(
            FINMIND_URL,
            params=params,
            headers=headers,
            timeout=20
        )
        response.raise_for_status()

        result = response.json()

        if result.get("status") != 200:
            return []

        data = result.get("data", [])

        data = sorted(
            data,
            key=lambda item: (
                int(item["revenue_year"]),
                int(item["revenue_month"])
            )
        )[-12:]

        return [
            {
                "month": (
                    f'{item["revenue_year"]}/'
                    f'{int(item["revenue_month"]):02d}'
                ),
                # 元轉換成億元
                "revenue": round(
                    float(item["revenue"]) / 100000000,
                    2
                )
            }
            for item in data
        ]

    except (
        requests.RequestException,
        ValueError,
        KeyError,
        TypeError
    ):
        return []
