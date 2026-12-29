# MIC BioActivity Intelligence

**微生物抗胜肽（AMP）生物活性資料整合與視覺化分析平台**

以**繁體中文／English 可切換**的離線網頁，讀取真實的 MIC／MBC／IC50／溶血（Hemolysis）資料，
支援先選菌種再挑胜肽、以序列或編號查詢、跨菌種比較、選擇性指數（SI）、HC50 曲線挖掘，
以及深度模型 MIC 預測。

- **專案首頁**：<https://github.com/cctcmu/AMP_Data_In>
- **下載 EXE**：<https://github.com/cctcmu/AMP_Data_In/releases/latest>
- 所有畫面數字都來自 `app/data/amp.db`，沒有示範或假造資料；前端零外部 CDN，可完全離線執行。

## 最新版本 v1.28

- **深度模型 MIC 預測**（模型包 `AMP_MIC_INFERENCE_DEPLOY`，5 菌種）：NTM／MTBC 用 Shared RF（classic_m3 + ESM-2 特徵，µg/ml），EC／SA／PA 用 AMP-Designer legacy GPT-2（µM）。
- 結果卡附「執行資訊」面板：模型包／內部版本／運算裝置／載入與推論計時／每菌種模型、推論方式與判定統計。
- EC／SA／PA 超過 32 aa 以 **32-aa 重疊切片平均**預測（不再跳過）。
- 模型檔放 `mic_models/`（不進 Git、不打包進 EXE）。EXE 版請放到 `%LOCALAPPDATA%\AMP_Data_In\mic_models` 或 EXE 同目錄 `mic_models\`，啟動器會自動設定 `AMP_MIC_MODELS`；也可用環境變數 `AMP_MIC_MODELS` 指定。
- 版本號由 `deploy/version.txt` 自動帶入頁面；科學記號活性值（如 `1.814E6`）顯示為 `1.814 × 10⁶`，原始值放在 tooltip。
- 完整變更歷史見 [GitHub Releases](https://github.com/cctcmu/AMP_Data_In/releases)。

## 快速開始

### 下載 EXE（免安裝 Python）

1. 從 [Releases](https://github.com/cctcmu/AMP_Data_In/releases/latest) 下載 `AMP_Data_In.exe`。
2. 雙擊後首次啟動會解壓到 `%LOCALAPPDATA%\AMP_Data_In\<版號>`，啟動主站（8766）與 ML 服務（8768），並開啟瀏覽器、常駐系統匣。
3. 之後只要發佈新 Release，EXE 會自動檢查並更新（系統匣也可手動「檢查更新」）。

### 從原始碼執行

需求：**Python 3.9 以上**（主站只用標準函式庫，不需 pip 安裝）。ML 服務另需 `app/ml_venv`（numpy／pandas／scikit-learn／lightgbm／shap）。

```bat
cd app
start.bat        :: 主站 http://127.0.0.1:8766/（可傳埠號：start.bat 8080）
start_ml.bat     :: ML 服務 http://127.0.0.1:8768/
```

若 `app/data/amp.db` 不存在，先重建索引：

```bash
python -u app/build_index.py
```

## 專案結構

| 位置 | 用途 |
| --- | --- |
| `app/server.py` | 主站後端（`http.server`），所有 `/api/*` 都在這一檔，並服務 `app/static/` |
| `app/run_server.py` | 主站 supervisor（預設 8766） |
| `app/amp_search.py`、`app/amp_fts.py` | 查詢核心、FTS5 索引 |
| `app/activity.py` | 活性值正規化（`value_ugml`／`is_valid`／`is_hc50`）與判讀規則單一來源 |
| `app/static/` | 前端唯一頁面（`index.html`、`app.js`、`i18n.js`、`style.css`） |
| `app/ml/ml_server.py`、`app/ml/mic_service.py` | ML 服務（8768）與 MIC 模型包裝（`mic_models/predict_by_species.py`） |
| `mic_models/` | MIC 深度模型（約 1.1 GB，不進 Git；路徑規則見上） |
| `app/data/amp.db` | SQLite 主資料庫（103k+ 筆） |
| `deploy/version.txt` | 版本號唯一來源 |
| `deploy/build_portable.py`、`deploy/launcher.cs` | 建置單一 EXE 與 C# 啟動器 |
| `deploy/push_to_github.py`、`deploy/release.py` | REST API 推送原始碼、建立 Release |
| `ACP_HC50_CURVE_MINING/output/08_final_dataset/hc50_web_nuances.json` | HC50 曲線挖掘子頁籤唯一執行期讀取的產物 |

## 資料流

```
MIC/*.csv  ─┐
             ├─► 指標分類/*.csv（36 檔，UTF-8，40 欄中文表頭）
                     │  build_index.py（正規化序列／指標家族／活性值）
                     │  activity.py（µg/ml 換算、有效性、HC50 判定）
                     ▼
               app/data/amp.db ──► server.py /api/* ──► static/（原生 JS）
                                └─► amp_fts.db／supplement.db（全文檢索、補充資料）
```

## 正規化與判讀規則

- **序列**：`seq_norm` 去空白轉大寫；`seq_key` 只留 A–Z 與 `|`（多聚體連結）。
- **指標家族**：先判 `hemolysis` → `MBC` → `MIC` → `HC50` → `IC50`（`MIC50` 內含 `IC50` 子字串，順序不可換）。
- **活性值**：一律換算成 µg/ml（`value_ugml`）才比較；比較符號與單位必須保留。
- **失效值**：原始 `0.0` 代表未測到抑制，`is_valid=0` 不參與排序；`0–32.5` 這類區間改取上界 32.5 並標 `*`。
- **HC50**：只認 `^50\s*%\s*hemolysis`（`is_hc50`），避免把 `>50% Hemolysis`、`50.8±4.7%` 等誤收。

## API 概覽

| 類別 | 端點 |
| --- | --- |
| 基本 | `/api/health`、`/api/meta`、`/api/stats`、`/api/facets`、`/api/files` |
| 資料 | `/api/records`、`/api/record/<id>`、`/api/peptides`、`/api/peptide/<id>`、`/api/search`、`/api/suggest`、`/api/provenance`、`/api/supplement` |
| 分析 | `/api/analytics`、`/api/scatter`、`/api/heatmap`、`/api/statistics`、`/api/compare`、`/api/seqcompare`、`/api/si`、`/api/hc50` |
| 匯出 | `/api/export/matrix`、`/api/export/peptides`、`/api/export/fasta`、`/api/records/export` |
| ML（8768） | `/api/ml/status`、`/api/predict`、`/api/mic/status`、`/api/mic/predict`、`/api/xai/*`、`/api/recommend`、`/api/similar`、`/api/synthfeas`、`/api/meta_analysis`、`/api/model/report`、`/api/crossvalues`、`/api/profile`、`/api/pk_placeholders` |

## 介面分頁

- **01｜可視化總覽**：分布、熱圖、散佈圖（log–log、SI 等值線）。
- **02｜查詢與全部資料**：子頁籤「查詢／全部資料／SI 專區／HC50 曲線挖掘」；多序列對比區塊固定顯示在查詢結果與 SI 表格正下方。
- **03｜建置計畫與判讀原則**。
- **04｜ML 預測與 XAI**：深度模型 MIC 預測卡（1–50 條序列、5 菌種）。

## 發佈流程

1. 改 `deploy/version.txt`（唯一版本來源；Release tag 需為 `v`＋版本）。
2. `python -u deploy/build_portable.py`（約 8–10 分鐘）→ 產生 `AMP_Data_In.exe` 與 `SHA256SUMS.txt`。
3. `GITHUB_TOKEN=... python deploy/push_to_github.py --repo AMP_Data_In`（`--repo` 只傳倉庫名）。
4. `GITHUB_TOKEN=... python deploy/release.py --repo cctcmu/AMP_Data_In --tag vX.Y`（Release 不放版本說明，只附 EXE 與 `SHA256SUMS.txt`）。

## 測試

單檔 jsdom 測試放在 `.tmp_qa/`（需對應後端在跑，例如 `node .tmp_qa/ui_mic.js`）；Python 語法檢查用 `app/ml_venv/Scripts/python.exe -B -m py_compile app/server.py`。

## 資料判讀注意事項

1. 數值必須連同**比較符號與單位**解讀：`>32 µg/ml` 與 `=32 µg/ml` 意義不同。
2. 不同菌種的 MIC 不可直接相加或平均（培養基、pH、CFU 可能不同）。
3. 溶血指標是「濃度下的溶血比例」，方向與 MIC 相反。
4. 資料為文獻彙整，數值不構成實驗結論，需回原始文獻確認。
5. 平台不做任何療效推論；`0` 不代表 MIC=0，最佳 MIC 一律是 µg/ml。
