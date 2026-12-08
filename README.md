
<h2 align="center">🚀 專題成果展示｜Project Demo</h2>

<p align="center">
  <a href="https://stock-investment-journal.onrender.com">
    <img src="https://img.shields.io/badge/LIVE_DEMO-立即體驗線上系統-6759D1?style=for-the-badge&logo=render&logoColor=white" width="450" alt="立即體驗線上系統">
  </a>
</p>

<h3 align="center">免下載・免安裝・直接操作</h3>

<p align="center">
首次開啟可能因免費伺服器休眠而較慢。<br>
請使用測試帳號及虛擬交易資料。
</p>

<p align="center">
  <a href="https://youtu.be/r60zYjAJhT0">
    <img src="https://img.shields.io/badge/PROJECT_VIDEO-觀看專題介紹影片-FF0000?style=for-the-badge&logo=youtube&logoColor=white" width="450" alt="觀看專題介紹影片">
  </a>
</p>

<p align="center">
  <a href="https://youtu.be/r60zYjAJhT0">
    <img src="https://img.youtube.com/vi/r60zYjAJhT0/hqdefault.jpg" width="650" alt="專題介紹影片預覽">
  </a>
</p>

<p align="center">
  <b>▲ 點擊上方圖片即可觀看完整專題介紹影片</b>
</p>

<p align="center">
股票搜尋 × 交易日誌 × 選股策略 × 個股分析
</p>

---



# 股票投資學習日誌系統平台

**Stock Investment Learning & Journal Platform**

![Python](https://img.shields.io/badge/Python-3.x-3776AB?logo=python&logoColor=white) ![Flask](https://img.shields.io/badge/Flask-Web%20Framework-000000?logo=flask) ![SQLite](https://img.shields.io/badge/SQLite-Database-003B57?logo=sqlite) ![JavaScript](https://img.shields.io/badge/JavaScript-Visualization-F7DF1E?logo=javascript&logoColor=black)

> 整合金融資料工程、多條件選股、交易紀錄與規則式風險分析的 Web 投資學習平台。

靜宜大學 資訊工程學系｜畢業專題

[快速啟動](#快速啟動) · [系統功能](#系統功能) · [技術架構](#技術架構) · [技術亮點](#技術亮點) · [個人貢獻](#個人貢獻)

<!-- 發布 GitHub Release 後，在此加入完整 ZIP 下載連結；上傳操作影片後，在此加入影片網址。 -->

## 專題背景與動機

本團隊從初次接觸股票市場的學習經驗出發，發現金融資訊分散、選股條件複雜，且投資決策缺少可回顧的紀錄。因此結合資訊工程所學，開發一套整合金融資料擷取、資料庫查詢、視覺化及投資學習紀錄的系統，讓使用者能從資訊查詢、策略篩選到交易回顧，建立完整的學習流程。

## 系統功能

| 模組 | 功能與實作 |
|---|---|
| 股票搜尋 | 上市櫃股票查詢、個股財務資訊、K 線與均線、近期瀏覽紀錄 |
| 交易日誌 | 記錄買賣價格、股數、交易理由與策略標籤，支援歷史交易回顧 |
| 我的策略 | 配息型、成長型、熱門型策略；產業、價格區間及財務條件篩選 |
| 股票分析（AI 教練） | 依近期價格與法人買賣超等資訊進行規則式評分、風險提示與賣出區間分析 |

## 技術架構

```mermaid
flowchart TD
    U[使用者] --> W[HTML / CSS / JavaScript]
    W --> F[Flask Routes / API]
    F --> A[股票查詢與圖表]
    F --> B[交易日誌與帳號]
    F --> C[策略篩選]
    F --> D[規則式風險分析]
    B --> E[(SQLite / SQLAlchemy)]
    A --> G[(股價快取與財務 JSON)]
    C --> G
    D --> G
    H[TWSE / TPEx / yfinance 等資料來源] --> I[Python 資料更新程式]
    I --> G
    J[Windows 工作排程器] --> I
```

## 技術亮點

- **金融資料工程**：整合公開市場資訊與金融資料來源，以 SQLite 與 JSON 建立本地資料快取；隨附股價快取共 1,982 檔，交易日期介於 2026-10-23 至 2026-12-03，不代表所有股票均已更新至同一天。
- **多條件查詢與資料驗證**：處理價格上下限、產業及財務條件；成長型策略依已存最新月營收年增率判斷，排除缺值及非正成長資料。
- **自動化更新與容錯**：使用 Windows 工作排程器於台北時間收盤後安排多次更新檢查，來源失敗時保留既有資料並記錄狀態。
- **帳號與資料庫設計**：透過 Flask-Login、密碼雜湊及 SQLAlchemy 管理使用者、交易紀錄、觀察清單、歷史查詢與策略。
- **智慧風險輔助**：以近期股價及法人資料進行規則式分析。現行 AI 教練並非已訓練的機器學習模型或 LLM Agent。
- **軟體測試**：保留 tests/ 中的測試程式，涵蓋價格更新、K 線修復、財務資料、成長型條件等。原始測試報告為 40 通過、3 失敗（固定數值與快取不同）；公開整理版尚未重新執行測試。

## 系統展示

<!-- 將實際截圖放入 screenshots/，再解除下列註解。
![系統首頁](screenshots/home.png)
![股票搜尋](screenshots/search.png)
![交易日誌](screenshots/journal.png)
![我的策略](screenshots/strategy.png)
![股票分析](screenshots/analysis.png)
-->

## 快速啟動

建議使用 Windows 與 Python 3.10 或 3.11，需網路連線以安裝套件及取得即時金融資料。

1. 下載或 Clone 本專案並解壓縮。
2. 雙擊 `Start-Windows.cmd` 安裝套件並啟動本機網站（不會主動安裝 Windows 排程）。
3. 瀏覽器開啟 http://127.0.0.1:5000 並註冊新帳號。

也可在 PowerShell 手動執行：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

交易資料庫 `trading.db` 將於啟動時建立，原始私人資料不包含於公開版。部分功能需外部資料來源可用；可選擇設定環境變數 `FINMIND_TOKEN`。公開版僅供本機展示，不建議直接部署為公開網站。

如需啟用 Windows 自動更新，可另行執行 `安裝每日更新排程.cmd`（會建立或更新同名工作排程，請先確認設定）。

## 主要程式結構

```text
app.py                        # Flask 主程式與功能路由
Templates/                    # HTML 模板
static/                       # CSS、JavaScript 與圖像
stock_kline.py                # K 線資料處理
company_finance_dashboard.py  # 財務資訊整理
financial_api.py              # 金融資料 API
download_daily_prices.py      # 每日股價更新
update_prices_job.py          # 更新工作與檢查
install_schedule.ps1          # Windows 工作排程
tests/                        # 自動化測試
requirements.txt              # 套件需求
```

## 個人貢獻

張紜慈：參與 Python / Flask 平台開發與股票策略篩選功能調整，核對資料欄位、資料型別及價格區間條件，排查區間外候選股票問題，提升篩選結果的正確性。

## 未來展望

規劃導入 AI Agent，探索自然語言金融資訊查詢、工具呼叫與個人化交易紀錄分析；目前尚未實作此功能。

## 專題團隊

- 指導老師：謝孟諺
- 專題成員：彭敏晶、張紜慈、蔡承祐
- 靜宜大學 資訊工程學系

本系統供學習與研究使用，不構成投資建議。公開前請確認團隊授權及第三方資料、圖片的使用與再散布權限。
