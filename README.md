# MIC BioActivity Intelligence

**微生物抗胜肽（AMP）生物活性資料整合與視覺化分析平台**
以**繁體中文／English 可切換**的生物資訊學風格互動網頁，讀取真實的 MIC／MBC／IC50／溶血（Hemolysis）資料，
完整顯示全部欄位與記錄，支援**先選菌種再挑胜肽**與以**序列**或**各種編號**查詢活性資訊，並以互動式圖表呈現分析結果。

> **所有畫面數字均來自真實資料庫**（`app/data/amp.db`），沒有任何示範或假造資料。
> 介面圖表為自繪 SVG，前端零外部 CDN，可完全離線執行。

**專案首頁**：<https://github.com/cctcmu/AMP_Data_In> ｜ **下載 EXE**：<https://github.com/cctcmu/AMP_Data_In/releases/latest>
（程式碼與 Release 已公開；EXE 的預設更新來源就是這個倉庫，之後你只要發佈新版 Release，使用者端會自動更新。）

**版本 v1.26** — **ML 分頁新增「深度模型 MIC 預測」＋版本號自動帶入＋科學記號改數字顯示**：
- **MIC 預測卡**（ML 分頁最上方）：輸入 1–50 條序列、勾選菌種，直接取得 MIC 預測。NTM／MTBC 用 Shared RF（classic_m3＋ESM-2 特徵，µg/ml），EC／SA／PA 用 AMP-Designer legacy GPT-2（µM，長度上限 32）；模型檔放在 `mic_models/`（不進 Git、不打包進 EXE；EXE 版請放到 `%LOCALAPPDATA%\AMP_Data_In\mic_models` 或 EXE 同目錄 `mic_models\`，啟動器會自動設定 `AMP_MIC_MODELS`；原始碼模式放專案根目錄；亦可用環境變數 `AMP_MIC_MODELS` 指定）。EC/SA/PA 超過 32 aa 會標示未預測；NTM/MTBC 樹集成員變異過大會標 † 超出適用範圍（action 如 `ABSTAIN_TREE_STD_HIGH`）。
  - `ml_server.py` 新增 `GET /api/mic/status`、`GET/POST /api/mic/predict`（POST JSON `{sequences:[...],species:[...],names:[...]}`；GET `?seqs=A,B&species=NTM,EC`）；新增 `app/ml/mic_service.py` 包裝 `mic_models/predict_by_species.py`。模型首次呼叫才載入（約 50 秒），之後同批 10 秒內。
- **版本號自動帶入**：`server.py` 開機讀 `deploy/version.txt`（EXE 內為 `app/version.txt`，打包時自動寫入），`/api/meta` 回傳 `version`，前端徽章與頁尾自動顯示，不再手改 `index.html`。
- **科學記號改數字顯示**：活性值若原檔是 E 記法（如 `1.814E6`）顯示改為 `1.814 × 10⁶`（`sciText`），並以灰字附註「原檔值 1.814E6（需換算）」（`rawNote`，tooltip 說明）。原始資料庫未改。
- 檔案：`app/ml/mic_service.py`、`app/ml/ml_server.py`、`app/server.py`、`app/static/{index.html,app.js,i18n.js,style.css}`、`deploy/build_portable.py`。

**版本 v1.25** — **HC50 曲線挖掘（非正式資料再分析）＋非正式 HC50 全面標示**：
- 新增 `ACP_HC50_CURVE_MINING/` 分析程式：讀 `input/09_非正式HC50_隔離清單.csv`（非正式溶血資料，只取「=」實測點、排除「>」「<」邊界值），以 Log 濃度與 4PL 交叉檢查，額外推估 HC50；**原始資料與原 HC50 欄位完全未改動**。
- 結果 5,999 組 → 387 條可推估曲線；分級：確認級 164（A/B 級・單調・與 4PL 相符）、暫時級 163（C 級 2 點插值或條件稍弱）、待人工核驗 60，另有近邊界 38 條（最高溶血率 45–55%）。
- `GET /api/hc50` 回應新增 `curves`（每條序列的濃度點、HC50 插值／4PL、R²、4PL 差、單調性、交集數、sparkline 用點），並保留 `groups`／`near_boundary`／`stats`。
- 前端新增第 5 個子頁籤 **「HC50 曲線挖掘」**（查詢／全部資料／SI 專區／**HC50 曲線挖掘**／ML 預測與 XAI）：5 張 KPI 卡、等級與判定篩選、主表（序列／等級／判定／濃度點數／濃度範圍／HC50 插值／HC50 4PL／R²／4PL 差／單調性／迷你曲線）、近邊界 38 筆可展開明細。
- **非正式 HC50 標示**（附加層，不動數值）：`/api/records`、`/api/peptides`、`/api/si`、`/api/compare`、`/api/search` 各列新增 `hc50_source`（`formal`／`nonformal`／`both`），判定規則是「該序列最佳 HC50 是否只出現在帶比較符的截尾資料」。前端在「全部資料」表、詳情視窗、SI 排行、SI 對照表、多序列對比、查詢結果卡片以琥珀色虛線 pill 顯示「非正式HC」（tooltip 說明 `>66` 只代表 66 µg/ml 已達 50% 溶血），正式值另以淡綠 pill 標「正式HC」。
- 修正：`modules/03_screen_fit_export.py` 的 group_id 型別不一致（csv 字串 vs pandas int）導致 387 條 sparkline 全空，已統一轉字串。
- 驗證：新增 `ui_hc50` 24/24（子頁籤、387 列、387 個 sparkline、KPI 與篩選、近邊界 38、三處非正式標記、查詢卡片、雙語、無 JS error）；原有 `ui_test` 25/25、`ui_deep` 31/31、`ui_overview` 15/15、`ui_cmp_below` 25/25、`ui_si_org` 21/21、`ui_si_multi` 29/29（子頁籤斷言更新為 5 個）。

**版本 v1.24** — **SI 專區新增多菌種分析（每個菌種各自算 SI）**：
- `GET /api/si` 新增 `mode` 參數：`single`（預設，原單菌種排行）、`multi`（多菌種排行）、`matrix`（多菌種對照表）。
- **多菌種排行（`mode=multi`）**：HC50 是全庫固有的測定值（只存在於 `HC` 菌種），MIC 則依菌種不同，因此同一條序列對 EC／PA／SA／NTM／MTB 各自可得一個 SI。回應 `groups={EC:[列…],PA:[…],…}`、`counts={EC:2591,PA:1980,SA:2626,NTM:84,MTB:51}`（合計 7,332 筆序列×菌種），每組各自依 `sort` 排序，前端分五段渲染並提供菌種跳轉錨點。
- **多菌種對照表（`mode=matrix`）**：每條序列一列，`orgs={EC:{mic,si,n_mic},…}`、`n_orgs`、`si_min`／`si_max`，2,899 條序列；預設只顯示 `n_orgs≥2` 的 2,580 條（1 菌種 319／2 菌種 808／3 菌種 1,701／4 菌種 61／5 菌種 10），可取消勾選看全部，並可依「菌種數」「最差 SI」「HC50」排序。
- 前端 SI 卡片新增「分析模式」下拉；單菌種模式才顯示菌種下拉與每頁筆數，對照表模式改顯示「對照排序」與「僅 ≥2 菌種」。三種模式共用同一份表格渲染（`siHead/siRow/siTable`），每列都有「＋對比」可加入多序列對比。
- 一併修正：`org_counts.ALL` 過去算成「有 MIC 或 HC50」(3,181)，改為「能算出 SI」(2,899)，各菌種計數不變。
- 驗證：`ui_si_multi.js` 29/29、`ui_si_org.js` 21/21、`ui_test` 25/25、`ui_overview` 15/15、`ui_deep` 31/31、`ui_cmp_below` 25/25。

**版本 v1.23** — **活性值全面正規化：µg/ml 單一比較尺度、0 值失效、HC50 判定修正**：
- 新增 `app/activity.py`（規則單一來源）與 `app/migrate_activity.py`（可重複執行的回填遷移）。`records` 新增四個衍生欄位：`value_ugml`（正規化為 µg/ml）、`value_note`（換算備註）、`is_valid`（是否可用於排序／最佳值）、`is_hc50`（是否為真 HC50），並加上 `idx_rec_ugml`／`idx_rec_valid`／`idx_rec_hc50` 索引。原始欄位（`value_text`／`value_num`／`value_min_text`／`value_max_text`／`unit`）一律保留，可回溯。
- 修正 1：**混單位排序**。過去 `MIN(CAST(value_num AS REAL))` 直接比較原始數字，µM 與 µg/ml 混在一起（1/4 MIC 數值其實是 µM），例如 `AAGKWKLFKKLPKFLHLAKKF` 的 0.8 µM 被當成 0.8 µg/ml、實際約 1.696 µg/ml，全庫 1,078/16,992 條序列的最佳 MIC 因此錯誤。現在一律換算成 µg/ml 後才比較；分子量缺值時才退回原值。
- 修正 2：**0 值與負值失效**（`is_valid=0`）。原始資料把「未測到抑制」記成 `0.0 µM`，若算進最佳值會變成「MIC=0、SI=∞」。6 筆（MIC 4／MBC 1／Hemolysis 1）改為不參與排序與最佳值。區間但下界為 0 者（如 `0-32.5`）改取上界並標 `range_lower_zero`，不整筆丟棄（1 筆）。
- 修正 3：**HC50 判定**。原本 `indicator LIKE '%50%Hemolysis%'` 會誤收 `>50% Hemolysis`、`9.63±1.50% Hemolysis`、`50.8±4.7% Hemolysis` 等 21 筆（18 條序列）非 HC50 測定。改為正規表達式 `^50\s*%\s*hemolysis`（`activity.hc50_indicator`），並把結果預算成 `is_hc50`。
- 修正 4：**未知殘基的分子量**。`XFXXXX` 這類序列過去只按 X（147 Da）計算而低估莫耳濃度換算，現在未知殘基（X/B/Z/J/O/U）以平均殘基質量 110 Da 估算並標 `mw_partial`（19,308 筆，主要影響 µM 換算）。
- 前端：最佳 MIC 後方的 `*` 小圖示會說明「0–X 區間取上界」「僅有上界」「分子量為估算」「單位無法辨識」；同值多筆時優先顯示 `=` 而非 `≤`／`≥`。
- 影響：`/api/analytics`、`/api/scatter`、`/api/heatmap`、`/api/statistics`、`/api/peptides`、`/api/si`、`/api/export/peptides` 與 ML 特徵（`app/ml/features.py`、`app/ml/ml_server.py`）全部改讀 `value_ugml`／`is_valid`／`is_hc50`。序列數：ALL 18,895（不變）、EC 15,102、PA 10,268、SA 14,104、NTM 459、MTB 353、HC 9,355；SI 序列 ALL 2,899／EC 2,591／PA 1,980／SA 2,626／NTM 84／MTB 51。
- 驗證：`ui_test` 25/25、`ui_si_org` 21/21（計數改為 2,899／2,626／2,591）、`ui_overview` 15/15、`ui_deep` 31/31、`ui_cmp_below` 25/25；`python app/migrate_activity.py --dry-run` 可先看分布（ok 84,197／mw_partial 19,308／unit_unknown 96／no_mw 27／zero 5／range_lower_zero 1）。

**版本 v1.22** — **多序列對比區塊移到「查詢」結果與「SI 專區」表格正下方**：
- 「多序列對比」不再是獨立子頁籤（子頁籤只剩 查詢／全部資料／SI 專區／ML 預測與 XAI）；同一塊介面改為直接顯示在查詢結果正下方與 SI 表格正下方，切到哪個子頁籤就出現在那個子頁籤，已加入的序列與比對結果都保留（同一份 DOM 搬移，不重跑）。
- 對比區塊自帶菌種說明與操作：`加入`輸入框（可貼多條，逗號／換行分隔，自動去重、上限 8 條）、`載入範例`（3 條示範序列）、`比對`。
- 連動：上方步驟 1 改菌種時，查詢／SI 兩個子頁籤下已載入的比對結果都會依新菌種重算；SI 表格每列的「＋對比」也把序列送進下方同一個對比清單。
- 相容：舊連結 `#search?sub=cmp` 會切到「查詢」子頁籤、把對比區塊放回查詢結果下方並自動載入範例比對。
- 驗證：新增 jsdom 測試 `ui_cmp_below` 25/25（子頁籤清單、區塊插槽位置、初始未載入、選菌種後不自動填範例、載入範例比對、SI 插槽搬移、加入去重、SI ＋對比、改菌種重算、切頁籤保留、雙語、舊連結相容、無 JS error）；原有 `ui_test` 25/25、`ui_deep` 31/31、`ui_si_org` 21/21、`ui_overview` 15/15 全數通過。

**版本 v1.21** — **SI 專區新增獨立菌種下拉**：
- SI 專區卡片新增「菌種」下拉（全部／EC／PA／SA／NTM／MTB，選項附各菌種可用序列數：ALL 2,912、EC 2,603、PA 1,988、SA 2,636、NTM 84、MTB 51；HC 無 MIC 不列出）。
- 首次進入預設跟隨上方步驟 1 菌種；切換 SI 下拉只影響 SI 專區（不動上方步驟 1 與查詢／全部資料），離開再回 SI 仍保留；在上方步驟 1 改菌種時 SI 下拉同步跟隨。
- `GET /api/si` 回應新增 `org_counts`（各菌種同時具 MIC＋HC50 的序列數）。
- 驗證：jsdom 21/21（SI 預設 ALL 2912、下拉 NTM 84／SA 2636／MTB 51、上方步驟 1 選 EC 後 SI 下拉跟隨 2603、`min_si=50` 與菌種並用、分頁、雙語切換保留選值、快速切換菌種時慢的舊回應被丟棄、無 JS error）；原有 `ui_test` 23/23 通過。

**版本 v1.20** — **GitHub Releases 自動更新**：
- 系統匣新增「檢查更新」「設定更新來源…」。已設定來源時，啟動後 4 秒自動查詢 GitHub 最新正式 release（`/releases/latest`）。
- 發現新版本（tag 如 `v1.21`）→ 詢問確認（設環境變數 `AMP_AUTO_UPDATE=1` 可免確認直接更新）→ 下載 `AMP_Data_In.exe` 與 `SHA256SUMS.txt` → SHA-256 與檔內組件版本雙重比對 → 停止本次啟動的服務 → 舊 EXE 改名 `.old`、複製新 EXE 到原路徑 → 啟動新版（解壓到 `%LOCALAPPDATA%\AMP_Data_In\<版號>`，下次啟動自動清除 `.old`）。
- 更新來源（`owner/repo`）：EXE 同目錄的 `update_source.txt`、`%LOCALAPPDATA%\AMP_Data_In\update_source.txt`，或環境變數 `AMP_UPDATE_REPO`；`AMP_UPDATE_API` 可覆蓋 API 網址（測試用）。倉庫需公開，release 需 Published（非 draft／pre-release）。
- 發佈流程：改 `deploy/version.txt` → `python deploy/build_portable.py` → `python deploy/release.py --repo owner/repo --tag vX.Y --build`（Release 不放版本說明；無 `GITHUB_TOKEN` 時只產生 `SHA256SUMS.txt` 並印出手動上傳步驟）→ GitHub Releases 確認已上傳 `AMP_Data_In.exe` 與 `SHA256SUMS.txt`。
- 若 git 的 HTTPS／SSH 在該機器不通（例如 schannel／signal pipe 被鎖），可用 `deploy/push_to_github.py`：純 REST API 建立倉庫、批次建立 blob/tree/commit 推上 `main`，`--release` 再建立 Release 並上傳附件（需 `GITHUB_TOKEN`）。倉庫只上傳運行必需檔案（`RUNTIME_FILES` 白名單，報告／測試／截圖／HC50 曲線挖掘輸出不上傳）。
- 驗證：本機 mock GitHub API 端對端（v1.20 → v1.21）自動下載、驗證、自我替換、重啟成功；已實際發佈 `cctcmu/AMP_Data_In` v1.20 Release（公開可下載）。

**版本 v1.19** — **一件式啟動 EXE（`AMP_Data_In.exe`）**：
- 單一檔案 `AMP_Data_In.exe`（約 145 MB）內嵌整套系統：純標準庫主站、靜態頁、
  `amp.db`／`fts.db`／`supplement.db`、ML 模型，以及可攜 Python 3.12 與 ML 套件
  （numpy／scipy／sklearn／lightgbm／shap／pandas）。目標電腦不必安裝 Python。
- 雙擊後首次執行會把 payload 解壓到 `%LOCALAPPDATA%\AMP_Data_In\1.19`（之後啟動直接沿用；
  更新版本會解到新目錄），依序啟動主站（8766，被占用則往後找空埠）與 ML 服務（8768），
  就緒後開啟預設瀏覽器，並在系統匣常駐（右鍵：開啟系統網頁／開啟部署資料夾／結束服務）。
- 若 8766 已有 AMP 主站在跑，直接開啟瀏覽器，不重複啟動。
- 原始碼：`deploy/launcher.cs`（C#，.NET Framework `csc.exe` 編譯，無需額外套件）；
  重建：`python deploy/build_portable.py`。
- 驗證：首次解壓約 90 秒（507 MB、9,660 檔）；`/api/stats` 200（103,634 筆）、
  `/api/peptides?org=NTM` total 459／10 頁、ML `/api/ml/status` 200。

**版本 v1.18** — **NTM 菌種胜肽清單只顯示一頁（分頁無法翻頁）**：
- 根因：`/api/peptides` 回傳缺少 `total_pages`，前端 `renderPager()` 拿到 `last=undefined`，
  頁碼顯示「Page 1 / 0」「1 undefined」，且下一頁按鈕被 `p <= last` 擋掉，永遠停在第一頁。
- 修正：`_peptide_browse()` 回傳值補上 `'total_pages': pages`；`renderPager()` 另加防呆
  `last = d.total_pages || Math.ceil((d.total || 0) / (d.page_size || 50)) || 1`。
- 同時修正「選定菌種的清單沒有依該菌過濾」：此前選 NTM 其實列出全部 18,895 條胜肽；
  現在 `_peptide_browse()` 選定菌種時只列「該菌種有活性資料」的胜肽（`records` 有
  `value_num` 的 `seq_key`），`ALL` 才列全部 18,895 條。各菌種筆數：EC 15,103、PA 10,268、
  SA 14,104、NTM 459、MTB 353、HC 9,355。
- 驗證：NTM 清單顯示「Page 1 / 10 · 50 per page · 459 total」，按 › 換到第 2 頁、
  首列序列由 `XXXAXLX` 變 `RQRRVVIWW`；`ui_test.js` 23/23。

**版本 v1.17** — **胜肽列表 MIC 顯示修復（多數胜肽 MIC 變成「—」）**：
- 根因：`app/server.py` `_peptide_agg()` 的 MIC 匯總 SQL 少了 `GROUP BY seq_key`。
  SQLite 對無 GROUP BY 的聚合查詢只回一列，`seq_key` 取任意列、`COUNT(*)` 變成整個菌種的
  MIC 筆數（例：EC 28296），結果只有一個胜肽拿到 MIC 與筆數，其餘 18,894 筆 `best_mic=None`。
- 修正：`mic_sql` 補上 `GROUP BY seq_key`，且 `org_group=?` 條件必須加在 `GROUP BY` 前
  （若接在 `GROUP BY` 後，`GROUP BY seq_key AND org_group=?` 會被當成布林表達式，全部併成一組）。
- 驗證：EC 18,895 筆中 14,271 筆有 MIC、ALL 18,895 筆中 16,992 筆有 MIC，
  potency 排序單調遞增；UI 回歸 23/23 通過。

**版本 v1.16** — **篩選器級聯連動修復（資料表與上方條件對不上）**：
- 後端 `/api/facets` 新增 `org` / `family` 參數，回傳**該菌種／該指標家族實際存在**的
  indicator／unit／comparison／source；`orgs` 名單本身保持完整（菌種選擇器不自我限縮）。
- 修正 `#f-indicator` 長期列出全庫 1,528 種指標的問題：選 EC 時只剩 9 種、再選 MIC 只剩 4 種，
  不再出現「選了必定 0 筆」的選項。
- 修正切換語言後篩選條件被洗掉：`fillSelect()` 原本直接覆寫 `innerHTML`，select 會退回第一項；
  現在重建選項後還原原選值（不存在才退回 ALL）。
- 修正 `selectOrg()` 競態：改為 `await loadFacets()` 後才 `loadRecords()`，
  否則資料表會用尚未更新的 select 值送出查詢，造成「下拉是 A、表格是 B」。
- 統一菌種正規化 `normOrg()`：`'ALL'` / `''` / 後端空字串視為同一件事，
  修正 SI 專區與多序列對比因型別不一致造成的重複重載或漏載。
- 「重設」改走 `selectOrg('ALL', { reset: true })`，所有篩選器一併回到 ALL。
- 修復「多序列對比」子頁籤一開啟就拋 `ReferenceError: cmpSelSeqs is not defined`：
  補回 `cmpSelSeqs()`（從 CMP_SEL 取出序列寫回隱藏 textarea），chips／徽章／比對表格恢復正常。
- 修復總覽頁熱圖載入即失敗（`ReferenceError: cell is not defined`）：`loadHeatmap()` 內
  `{ val: c.ugml, cell }` 改為 `{ val: c.ugml, cell: c }`，熱圖表格恢復顯示。
- 驗證：jsdom 實測 8 條連動路徑 + 4 條競態情境（快速連點菌種、改家族後立即換菌種、
  SI 頁快速切換），最終狀態皆與最後操作一致。

**版本 v1.15** — **「02 全部資料」與「03 查詢」整併＋SI 專區＋多序列對比**：
- 介面整併：原 02「全部資料」收編進 03，主介面改為單一「02｜查詢與全部資料」頁，
  頁內子頁籤「查詢／全部資料／SI 專區／多序列對比」；頂列收編為 4 個分頁
  （01 總覽／02 查詢與全部資料／03 建置計畫／04 ML），舊 `#records` hash 自動跳「全部資料」子頁籤。
- **SI 專區**（`GET /api/si`）：全庫收錄 2,912 條同時具 MIC 與 HC50（50% Hemolysis 代理）的序列，
  SI = HC50 / best MIC；µM 依分子量換算 µg/ml；**MIC 依上方步驟 1 菌種篩選，HC50 為勝肽固有測定不隨菌種**；
  支援 SI≥ 門檻、三種排序與分頁。
- **多序列對比**（`GET /api/seqcompare`）：指定菌種一次比對最多 8 條序列（英逗號／換行輸入），
  每序列回 best MIC／HC50／SI、分子量／電荷／pI／GRAVY／Boman 與紀錄數，
  並自動摘要**差異點**（跨序列 MIC／SI／MW／電荷／pI／長度區間與倍數、未找到序列、無數據序列）。
- 前端：子頁籤路由（`#search?sub=si|cmp|records`）、切換菌種時依目前子頁籤同步刷新、
  **點子頁籤即自動執行**（SI 專區依目前菌種自動載入；多序列對比空輸入時自動預填 3 條範例序列
  `KKLLKLLKLLL / GLLKRIKTLL / ILPWKWPWWPWRR` 並立即比對）、diffbox 差異點視覺化；
  i18n 新增 `stab.`／`si.`／`scmp.` 雙語鍵。

**版本 v1.14** — **全面補全與審計修正**：
- 後端（`ml_server.py`）：`_K5` 5-mer 索引快取加 `threading.Lock`（執行緒安全）、`similar()` 改參數化 `IN` 子句與去重統計、`meta_analysis()` 移除 walrus 改明確 `cv` 變數、`crossvalues`/`model_report` 統一用 `model_features.to_ugml`（`mw=None` 安全）、`synthfeas` 回傳 `feasibility` code（low/medium/medium_high/high）＋`feasibility_label`。
- 前端（`app.js`）：`renderSynth` 改用 code 比對＋`feasibility_label` 顯示；`i18n.js` 補 3 組 synth 鍵（92 組 zh/en 全對齊）；`style.css` 補 `.pill.ok/.warn/.danger/.dim` 與 `.conflict-badge` 點擊樣式。
- 主站（`server.py`）：修正 `/api/record/<id>`、`/api/peptide/<id>` RESTful 路徑形式（原僅 query-string 可用）；**主站須用純標準函式庫 Python 啟動（`start.bat` 自動偵測），不可用 `ml_venv`**。
- README：6.10 端點表補 6 行（`/api/crossvalues`、`/similar`、`/pk_placeholders`、`/model/report`、`/synthfeas`、`/meta_analysis`）＋05 分頁全覽卡／模型驗證卡文件。

**版本 v1.13** — 新增「**特徵重要性獨立驗證＋合成可行性＋條件正規化 meta 分析**」（詳見 [6.10](#610-ml-預測與預選前端v110)）：
- `GET /api/model/report`：以 val 模型對**跨菌種 holdout（NTM+MTB）做獨立驗證**，
  回傳 RMSE/MAE/R²、train 池與 holdout 的 SHAP 重要性 **Spearman ρ 穩定性**、top-15 特徵與排名漂移。
- `GET /api/synthfeas?seq=`：依 `synth_type`（Synthetic/Ribosomal/Nonribosomal）、`complexity`、
  序列長度、Cys 數與 D-aa/修飾推斷**合成路徑與相對難度**。
- `GET /api/meta_analysis?seq=`：**實驗條件正規化**（依 medium/cfu/salt_type 分組）後，
  跨研究 pooled 中位 MIC、IQR、CV（log10 尺度）與**跨研究一致性**指標。
- 「05」分頁全覽卡新增「合成可行性」「跨研究 meta 分析」子區與「模型驗證」獨立卡
  （ρ、holdout R²、top-15 特徵重要性＋穩定性標記）。

**版本 v1.12** — **可解釋分析（XAI）修正與優化**（詳見 [6.10](#610-ml-預測與預選前端v110)）：
- 逐殘基歸因（`/api/xai/attrib`）加**模型 baseline**、特徵分級（chemical／kmer／structural）、
  逐殘基相對閾值（僅保留 ≥25% 最大絕對值之位置），並對 SHAP 3D 輸出做防護。
- 反事實突變（`/api/xai/mutate`）改為**批量預測**、加 `strengthens` 旗標與 `final_mic_ugml`、
  無效突變（未變強）即停止；05 分頁 XAI 區加逐殘基色帶圖例與最終序列摘要。

**版本 v1.11** — 新增「**序列全覽獨立查詢＋跨頁 † 衝突串聯**」（詳見 [6.10](#610-ml-預測與預選前端v110)）：
- 「05」頁新增**全覽獨立查詢卡**：輸入任序列直接回「跨菌種觀測＋模型預測＋同序列跨來源 † 衝突對照＋參考文獻溯源」，不依賴推薦清單。
- 「03」命中卡片的 **† 衝突標記改為可點擊**：一鍵跳「05」全覽卡檢視該序列的跨來源數值對照與溯源（`window` 事件 `ml-profile-jump` 串聯）。

**版本 v1.9** — 新增「**機器學習與可解釋性（Phase 0 基線）**」（詳見 [6.9](#69-機器學習與可解釋性v19--phase-0)）：
獨立 `app/ml_venv` 訓練 (胜肽×菌種) MIC 回歸（LightGBM＋SHAP），
`app/data/models/` 產出基線模型與可解釋結論；網頁端維持零相依、離線可用。

**版本 v1.8** — 新增「**DBASSP 為主去重與補充資料**」（詳見 [6.8](#68-dbaasp-為主去重與補充資料v18)）：
- 同序列（`seq_key`）＋同菌種（`org_group`）＋同指標家族跨來源的重複紀錄，以 **DBASSP 為主**保留、其餘來源（dbAMP／DRAMP／ADP6）移除；「同序列但數值不同」者另存**補充資料庫** `app/data/supplement.db`（`value_diff_pairs` 對照表＋`removed_records` 全量移除紀錄＋`supplement` 第 2 輪殘留 406 筆）。
- 「02｜全部資料」新增**補充資料**分節（同序列不同來源／數值對照、可搜尋、可切「數值差異／移除紀錄」兩張表）。
- 「03」查詢命中卡片對**同序列存在跨來源不同數值**者加 **† 衝突標記**。
- 統計數字（活性劑／入總數等）全部扣除同序列同菌種不同來源的重複後重算。

**版本 v1.6** — 新增三項分析功能（詳見 [6.7](#67-選擇性散佈圖與胜肽比較模式v16)）：
總覽頁「**MIC 與溶血選擇性散佈圖**」（log–log、SI 等值線、點擊查詢）、
「03」頁清單的**勾選比較模式**（並排理化性質／SI／跨菌種最佳活性）、
與比較視窗內的**批次活性熱力圖**（胜肽 × 菌種、對數色階）。
（另補記 v1.5 已存在但未記載於本文件的功能：理化性質 MW／淨電荷／pI／GRAVY／Boman／
疏水力矩、選擇性指數 SI、理化篩選與排序、FASTA 匯出。）

**版本 v1.4** — 「03｜序列與編號查詢」改為**菌種最上級**流程，該菌種胜肽清單重新優化：
菌種選擇獨立為步驟 1（選完下方資料立即跳出），清單新增**胜肽名稱**與**該菌種最佳效力**
欄（MIC 菌種用最低 MIC、溶血性菌種用 50% 溶血濃度）、三種排序、清內篩選與完整分頁
（詳見 [6.6](#66-菌種為最上級與該菌胜肽清單重新優化)）。
v1.3 起查詢頁下方表改為顯示**該胜肽確實資料**：
矩陣儲存格可點擊展開該格所有實際量測值、原始紀錄表每一列可點擊展開該筆紀錄的完整欄位
（詳見 [6.5](#65-查詢頁下方表改為該胜肽確實資料)）。
v1.2 起新增兩項輸出功能：
跨菌種活性彙整的 CSV 輸出（單一胜肽／整批命中 各一個按鈕，
詳見 [6.3](#63-跨菌種活性彙整的輸出矩陣寬格式)）、
胜肽清單依效力（最低 MIC）排序輸出（詳見 [6.4](#64-胜肽清單輸出依效力排序)）。
v1.1 起新增「查詢菌種」流程與繁中／英雙語介面（詳見 [6.2](#62-菌種篩選與雙語介面)）。

---

## 1. 快速開始

需求：**Python 3.9 以上**（僅使用標準函式庫，**不需 pip 安裝任何套件**）。

```bat
:: Windows：直接雙擊或於命令提示字元執行
cd C:\Users\chieh\Desktop\AMP_DATA_IN\app
start.bat
```

`start.bat` 會自動檢查 Python 與資料庫、開啟瀏覽器，並啟動伺服器。
若要換一個連接埠，可傳入埠號：

```bat
start.bat 8080
```

等效的手動啟動方式：

```bash
cd app
python -u server.py --host 127.0.0.1 --port 8765
```

啟動後開啟 <http://127.0.0.1:8765/>。

若 `app/data/amp.db` 不存在，請先重建索引：

```bash
python -u build_index.py
```

### 畫面

| 可視化總覽 | 序列查詢（先選菌種）＋跨菌種活性彙整 |
|---|---|
| ![總覽](app/docs/screenshot_overview.png) | ![查詢](app/docs/screenshot_search.png) |

| 全部資料（含 NTM／TM 一鍵匯出） | 跨菌種矩陣（固定保留 NTM／MTB 欄位） |
|---|---|
| ![全部資料](app/docs/screenshot_records.png) | ![矩陣](app/docs/screenshot_matrix_ntm_tm.png) |

| English UI（右上角 中文／EN 即時切換） |
|---|
| ![English](app/docs/screenshot_english.png) |

| 跨菌種彙整輸出（單一胜肽／整批命中 各一個按鈕） | 線上版 v1.2 實際畫面（結果標題列＋每張卡片各一顆） |
|---|---|
| ![匯出](app/docs/screenshot_export_matrix.png) | ![匯出 v1.2](app/docs/screenshot_export_matrix_v12.png) |

| 胜肽清單輸出（依最低 MIC 由強到弱排序） |
|---|
| ![胜肽清單](app/docs/screenshot_peptide_export.png) |

| 查詢頁下方表展開為該胜肽確實資料（點矩陣儲存格 → 全部實際量測值） | 原始紀錄表點擊任一列 → 該筆紀錄完整 54 欄 |
|---|---|
| ![儲存格展開](app/docs/screenshot_cell_detail.png) | ![紀錄展開](app/docs/screenshot_record_detail.png) |

| 線上版 v1.3 實測（菌種篩選 MTB → 點 Lassomycin → 點 MTB 儲存格 → 展開 26 筆真實量測值） |
|---|
| ![儲存格展開 v1.3](app/docs/screenshot_cell_detail_v13.png) |

| v1.4：菌種最上級流程＋該菌胜肽清單（名稱／該菌最佳 MIC／排序／篩選／分頁） |
|---|
| ![菌種胜肽清單 v1.4](app/docs/screenshot_org_list_v14.png) |

四個分頁：`01｜可視化總覽`、`02｜全部資料`、`03｜序列與編號查詢`、`04｜建置計畫與判讀原則`。

---

## 2. 專案結構

```
AMP_DATA_IN/
├─ MIC/                       原始 MIC 資料（5 個菌種 CSV，與「指標分類」內同名檔案位元相同）
│  ├─ 1_Escherichia_coli_MIC.csv
│  ├─ 2_Pseudomonas_aeruginosa_MIC.csv
│  ├─ 3_Staphylococcus_aureus_MIC.csv
│  ├─ 4_NTM_non_tuberculous_mycobacteria_MIC.csv
│  └─ 5_MTBC_tuberculosis_complex_MIC.csv
│
├─ 指標分類/                  ★ 權威來源資料夾（36 個 CSV）
│  ├─ 1_Escherichia_coli_{MIC,MIC50,MIC80,MIC90,MBC,IC50,HC}.csv
│  ├─ 2_Pseudomonas_aeruginosa_{...}.csv
│  ├─ 3_Staphylococcus_aureus_{...}.csv
│  ├─ 4_NTM_non_tuberculous_mycobacteria_{...}.csv
│  ├─ 5_MTBC_tuberculosis_complex_{...}.csv
│  └─ HC_溶血.csv             （溶血性資料，39 欄，無「系列菌種編號」）
│
└─ app/
   ├─ amp_search.py           查詢核心（序列/編號統一檢索、跨菌種彙整、Smith-Waterman 近似比對）
   ├─ amp_search.pyc          原始引擎位元碼（差異測試用 oracle，不可放在 __pycache__）
   ├─ server.py               stdlib HTTP + JSON API 伺服器
   ├─ build_index.py          從原始 CSV 重建 amp.db
   ├─ verify_build.py         重建結果與既有 DB 逐表逐欄比對
   ├─ start.bat               一鍵啟動
   ├─ test_equivalence.py     引擎等價性差異測試（846 項）
   ├─ test_search.py          原廠既有引擎測試
   ├─ test_api.py             API 逐支驗證
   ├─ data/amp.db             SQLite 索引（約 156 MB）
   ├─ docs/amp_search_disasm.txt   引擎反組譯紀錄（還原依據，稽核用）
   ├─ docs/screenshot_*.png     畫面截圖
   └─ static/                 前端（index.html / style.css / i18n.js / app.js，零外部相依）

exports/                       CSV 輸出成果（7 份胜肽清單依效力排序 + 2 份跨菌種矩陣範例）
```

---

## 3. 資料流

```
MIC/*.csv  ─┐
             ├─►  指標分類/*.csv（36 檔，UTF-8，40 欄中文表頭）
                     │
                     │  build_index.py
                     │   ├─ 正規化（序列 / 指標家族 / 活性值 / 比較符號）
                     │   ├─ 建立索引（peptides / id_index / kmer_index / peptide_segments）
                     │   └─ 寫入 SQLite
                     ▼
                app/data/amp.db  ──► server.py（唯讀連線）──► JSON API ──► app.js（自繪 SVG 圖表）
```

讀取順序：檔名以 Unicode 碼位排序（`1_` → `5_` → `HC_溶血.csv`），
每個檔案內依 CSV 原列序，`rid` 由 1 連續遞增；肽 `pid` 依序列第一次出現的順序指派。

---

## 4. 資料庫 Schema

`app/data/amp.db`（SQLite，7 張表 + 12 個索引；v1.8 去重後 `records` 降至 103,634）

| 表 | 列數 | 說明 |
|---|---:|---|
| `files` | 30 | 來源 CSV 摘要（檔名、菌種群組、菌種中英文名、列數）。空檔不列入；`n_rows` 已依去重後 `records` 重算 |
| `records` | 103,634 | 活性紀錄主表，54 欄（40 欄原始欄位 + 14 欄衍生欄位）。v1.8 依 DBASSP 為主去重後筆數 |
| `peptides` | 18,895 | 肽主檔（`seq_key` 唯一鍵、顯示序列、長度、紀錄數）；`n_records` 已重算 |
| `id_index` | 471,728 | 編號 → 肽/紀錄 的反向索引（`data_id`/`dbaasp`/`name`/`owner`/`series`）；懸空列已清除 |
| `kmer_index` | 292,408 | 3-mer 候選索引，供近似序列搜尋 |
| `peptide_segments` | 107,195 | 序列 A–Z 片段索引（多聚體片段查詢） |
| `meta` | 11 | 建置時間、總筆數、總肽數、家族／菌種分佈、來源檔數、去重與一致性修正標記 |

補充資料庫 `app/data/supplement.db`（v1.8 新增，供同序列不同來源／數值查對）：

| 表 | 列數 | 說明 |
|---|---:|---|
| `removed_records` | 49,797 | 第 1 輪 DBASSP 為主去重移除的其他來源紀錄（同 `seq_key`+`org_group`+`ind_family`，含 `value_differs` 旗標） |
| `value_diff_pairs` | 1,467 | 同序列但數值與 DBASSP 主值不同之對照（被移除值 vs DBASSP 值；數值集合比對，`80` 與 `80.0` 視為相同） |
| `supplement` | 406 | 第 2 輪去重（同 `seq_key`+`org_group` 跨來源殘留）移出之紀錄 |
| `supplement_meta` | — | 結構與還原說明 |

`records` 衍生欄位（14 欄）：

| 欄位 | 說明 |
|---|---|
| `src_tag` | 來源 CSV 檔名 |
| `org_group` / `org_label` / `org_zh` | 菌種群組代碼 / 英文名 / 中文名 |
| `seq_norm` | 序列正規化（去空白、轉大寫、ⓍⓈ→X） |
| `seq_key` | 比對鍵（只保留 A–Z 與 `\|`） |
| `seq_len` | 正規化序列長度（字串） |
| `ind_family` | 指標家族：`MIC` / `MBC` / `IC50` / `HC50` / `Hemolysis` / `OTHER` |
| `value_num` | 活性值數值（由「活性值」本身推導，不受最小值欄位影響） |
| `value_extra` | `±` 尾巴，例如 `±11` |
| `cmp_norm` | 比較符號正規化：`>>`→`>`、`≥`→`>=`、`<<`→`<` |
| `hemolysis_pct` | 溶血百分比（僅 `Hemolysis` 家族） |

---

## 5. 正規化與判讀規則（重要）

### 5.1 序列

- `seq_norm`：去所有空白、轉大寫、`Ⓧ`→`X`、`Ⓢ`→`X`；其餘字元（含數字、括號、`Ⓚ` 等圓圈字母）保留。
- `seq_key`：`seq_norm` 中只保留 `A–Z` 與 `|`（`|` 為多聚體連結符）。
- `peptides.length`：`seq_key` 中**字母**個數（不含 `|`），例：`K\|K` → 2。
- `peptides.seq_display`：同一 `seq_key` 可能有多種寫法，顯示**出現最多**者；同量時取最早出現者。

### 5.2 指標家族（`ind_family`）

判斷順序不可調換，因為 **`MIC50` 內含 `IC50` 子字串**：

```
含 "hemolysis"（不分大小寫） → Hemolysis
以 "MBC" 開頭               → MBC
以 "MIC" 開頭               → MIC
含 "HC50"                   → HC50
含 "IC50"                   → IC50
其他                        → OTHER
```

`OTHER` 共 24 筆，均在溶血檔：拼字誤植的 `3.0±0.8% Hemolisis`（1 筆）與 `HC10`（23 筆）。

### 5.3 活性值解析

| 情況 | `value_min_text` | `value_max_text` | `value_num` | `value_extra` |
|---|---|---|---|---|
| CSV 已填「活性最小值／最大值」 | 採用 CSV 原值 | 缺的那端才由活性值推導 | 由「活性值」推導 | — |
| 活性值為範圍 `56.2–112.4` | `56.2` | `112.4` | `56.2` | — |
| 活性值為 ± `69±11` | `69` | — | `69.0` | `±11` |
| 活性值為單值 `80` | `80` | — | `80.0` | — |
| 活性值為科學記法 `1.814E6` | `1.814e+06` | — | `1814000.0` | — |
| 活性值含雜訊 `0.01X10-6` | `0.01` | — | `0.01` | — |

- 推導出的數值一律以 `%g` 正規化（`3.10`→`3.1`、`80`→`80`、`1.814E6`→`1.814e+06`）。
- CSV 原值則原樣保留（溶血檔的「活性最小值」存放的是**溶血百分比**，如 `30.0`、`90.0`、`1.0`）。
- **比較符號與單位必須保留**：`<0.5 µg/ml` 與 `≥32 µg/ml` 意義不同，切勿只取數值。

### 5.4 溶血百分比（`hemolysis_pct`）

僅 `Hemolysis` 家族會填入，取指標字串中的第一個數字：`<5% Hemolysis`→`5.0`、
`(1±0.1)% Hemolysis`→`1.0`、`90-95% Hemolysis`→`90.0`、`≈12% Hemolysis`→`12.0`。

---

## 6. API 契約

所有回應為 JSON（UTF-8）。錯誤回應格式：`{"error": "...", "code": 404}`。

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/api/health` | 健康檢查 `{"ok":true,"ts":...}` |
| GET | `/api/meta` | 欄位中英文標籤、菌種順序、指標順序、來源檔清單 |
| GET | `/api/stats` | 總筆數、總肽數、家族／菌種分佈、建置時間 |
| GET | `/api/analytics` | 儀表板統計：菌種柱狀、家族圓餅、來源分佈、指標分佈、MIC 直方圖（對數軸）、數值直方圖、長度分布、活性最高肽、選擇性參考、各菌種 MIC 分位摘要 |
| GET | `/api/facets` | 各欄位可用篩選值（菌種、家族、指標、單位、比較符號、培养基、來源…） |
| GET | `/api/records` | 分頁紀錄清單 |
| GET | `/api/records/export` | CSV 匯出（UTF-8 BOM、`Content-Disposition: attachment`；檔名含菌種，如 `amp-records-NTM-*.csv`） |
| GET | `/api/export/matrix` | 跨菌種活性彙整矩陣 CSV（指標家族 × 菌種 交叉表；UTF-8 BOM、`Content-Disposition: attachment`） |
| GET | `/api/export/peptides` | 胜肽清單 CSV（序列／長度／紀錄數／最低 MIC），依效力由強到弱排序 |
| GET | `/api/scatter` | MIC vs HC50 選擇性散佈圖點位（限同時具備兩種資料者，v1.6） |
| GET | `/api/compare` | 比較模式資料（多肽理化性質、SI 與跨菌種最佳活性，v1.6） |
| GET | `/api/peptides` | 肽清單（可篩選） |
| GET | `/api/search` | 序列／編號／名稱統一查詢 |
| GET | `/api/suggest` | 查詢自動建議 |
| GET | `/api/peptide/<pid>` | 單一肽詳情（含全部紀錄） |
| GET | `/api/record/<rid>` | 單筆紀錄詳情（含中文字段對照） |
| GET | `/api/supplement` | 補充資料庫（`supplement.db`）：`table=` 可切 `value_diff_pairs`（預設）／`removed_records`／`supplement`；`q` 全文搜尋；含各表筆數 `summary`（v1.8） |
| GET | `/api/supplement/conflicts` | 依 `seq_key` 回傳同序列跨來源不同數值對照（v1.8） |
| GET | `/api/si` | **SI 專區**（v1.15／v1.24）：同時具 MIC 與 HC50（50% Hemolysis 代理）的序列，SI = HC50/best MIC；`org` 只篩 MIC（HC50 為固有測定不隨菌種）、`min_si`、`sort`(si/mic/hc50)、分頁；`mode=single\|multi\|matrix`；回應含 `org_counts`（各菌種可算 SI 的序列數）與 `mode`，multi 另有 `groups`／`counts`，matrix 另有 `matrix`／`orgs` |
| GET | `/api/seqcompare` | **多序列對比**（v1.15）：`seqs`（英逗號分隔、最多 8）＋ `org`，回每序列 best MIC/HC50/SI/理化性質＋`diffs` 差異點摘要 |
| GET | `/api/export/fasta` | FASTA 匯出（依 `pid` 清單或 `org` 清單篩選） |

> 註：`/api/search` 的命中（v1.8）含 `value_conflicts` 欄——該序列在 DBASSP 與其他來源存在不同數值時，附 `{count, sources, items}`，前端以 † 標記呈現。

### `/api/records` 查詢參數

```
page, page_size, q, org, family, indicator, source, unit, comparison,
min_value, max_value, sort, order
```

`sort` 可用：`rid, series_id, data_id, name, length, organism, indicator, value, unit, source, medium, cfu`；
`order` 為 `asc` / `desc`。

回應：`{page, page_size, total, total_pages, records:[...54 欄位...]}`

### `/api/search` 查詢參數

```
q, mode(auto|sequence|id|name), limit, min_identity, similar, segments, org
```

`org` 為選用的菌種群組代碼（`EC` / `PA` / `SA` / `NTM` / `MTB` / `HC`）。
引擎本身不支援菌種條件，故**在伺服器層**過濾命中結果並以引擎的 `_aggregate()` 重新彙整
（`app/amp_search.py` 維持零改動，等價性 846 項 0 差異）。
回應會額外帶 `org_filter`；若該菌種無任何命中，則帶 `org_notice`（由前端依語言渲染訊息）。

輸入型態自動判斷（`amp_search.classify`）：

| 型態 | 範例 |
|---|---|
| `series` | `EC-000036` |
| `data_id` | `DBAASPS_23437`、`DBAMP_23432`、`DRAMP18092`、`AP00479` |
| `owner_id` | 純數字 `23437` |
| `sequence` | 純胺基酸字母 `AKKFAKKFAKKFAKKFAKKFAKKF` |
| `name` | 其他（以包含比對搜尋名稱） |

回應包含 `hits[]`（每筆含 `match`、`summary`、`records`、`urls`、`dbaasp_ids`、`sources`）、
`total_peptides`、`not_found`、`notes`、`match_type`。

### `/api/peptides` 查詢參數

```
q, org, family, page, page_size, sort
```

指定 `org` 時，改以 `JOIN (SELECT seq_key, COUNT(*) … GROUP BY seq_key)` 連接該菌種的紀錄，
並在每列額外回傳 **`n_org_records`（該菌種的紀錄數）** 與 `n_records`（跨菌種總紀錄數）。
未指定 `org`（或 `org=ALL`）時回傳 `n_records` 欄位，`org` 為空字串。

v1.4 起每列另回傳：

| 欄位 | 說明 |
|---|---|
| `name` | 該序列的代表性胜肽名稱（資料庫中最常出現的名稱） |
| `best_mic_ugml` / `best_mic_value` / `best_mic_unit` / `best_mic_comparison` / `best_mic_indicator` | 該菌種的最低 MIC 資訊 |
| `best_hc50_ugml` / `best_hc50_value` / `best_hc50_unit` / `best_hc50_comparison` | 該菌種的 50% 溶血濃度（HC50）資訊 |
| `n_mic_records` / `n_hc50_records` | 該菌種的 MIC／50% 溶血測定筆數 |
| `hc50_raw_ugml` / `n_hc50_implausible` | 超出合理上限而被排除於排序之外的原始值與筆數 |
| `metric` | 該菌種使用的效力指標（`mic` 或 `hc50`） |

`sort` 可為 `potency`（依該菌效力，預設）／`org`（依該菌紀錄數）／`all`（依總紀錄數）；
`q` 可同時比對序列與**胜肽名稱**。

### 6.1 NTM 與 TM（結核分枝桿菌群）的輸出

分枝桿菌兩大群組在所有輸出管道中都可取得：

| 輸出位置 | 內容 |
|---|---|
| **「全部資料」頁一鍵輸出** | `匯出 NTM CSV`（非結核分枝桿菌，1,001 筆）、`匯出 TM CSV`（結核分枝桿菌群 MTBC，1,198 筆）。會保留目前其他篩選條件，僅將菌種固定為 NTM／TM |
| **CSV 匯出欄位** | 預設欄位含 `organism`（正規化菌名）與 `org_group`（群組代碼 `NTM`／`MTB`），可明確辨識每一筆屬於哪一群；檔名自動帶上菌種前綴 |
| **查詢結果跨菌種矩陣** | `NTM` 與 `MTB` 欄位**固定保留**，即使該肽沒有對應資料也顯示空欄（`—`），方便跨菌種欄位對齊比較 |
| **總覽圖表** | 「菌種資料量」長條圖、「各菌種 MIC 分位摘要」均含 NTM 與 MTB |
| **篩選器** | 「全部資料」頁的「菌種群組」下拉含 `NTM 非結核分枝桿菌`、`MTB 結核分枝桿菌群` |

> `TM` 即程式中的 `MTB`（MTBC, *M. tuberculosis* complex）群組，資料含
> *Mycobacterium tuberculosis* 1,081 筆與 *Mycobacterium bovis* 117 筆；
> `NTM` 群組涵蓋 *M. smegmatis*、*M. avium*、*M. abscessus*、*M. fortuitum*、
> *M. chelonae*、*M. vaccae*、*M. phlei*、*M. kansasii* 等非結核分枝桿菌。

### 6.2 菌種篩選與雙語介面

#### (a) 查詢頁的「先選擇菌種」流程

多數研究流程是**先決定菌種、再挑選胜肽**，因此「03｜序列與編號查詢」頁在搜尋框上方
新增菌種挑選列（`.orgpick`），以七顆按鈕呈現 `ALL`／`EC`／`PA`／`SA`／`NTM`／`MTB`／`HC`，
每顆標示該菌種的真實紀錄數（EC 51,231、PA 32,802、SA 51,610、NTM 1,001、MTB 1,198、HC 15,995）。

| 操作 | 行為 |
|---|---|
| 選定菌種 **且未輸入**查詢字串 | 直接列出**該菌種有活性資料的胜肽**清單（依「該菌種的紀錄數」排序），並同時顯示該菌種紀錄數與跨菌種總紀錄數；點選任一胜肽即進入該胜肽的完整活性彙整 |
| 選定菌種 **並輸入**查詢字串 | 查詢結果只保留該菌種的活性資料；跨菌種矩陣同步收斂（仍固定保留 `NTM`／`MTB` 欄位），標題標示「於 {菌種} 命中 N 條肽」 |
| 該菌種查無資料 | 顯示專屬訊息「查無符合「{q}」且屬於 {菌種} 的活性資料」，並建議改用其他編號格式或放寬近似門檻 |
| 點「清除」 | 清空查詢字串，回到該菌種的胜肽清單 |

菌種過濾**全部在伺服器層與前端層實作**，`app/amp_search.py` 零改動，
因此 `test_equivalence.py` 仍維持 **846 項 0 差異 0 例外**。

#### (b) 繁體中文／English 雙語介面

頂欄右上方提供 `中文` / `EN` 切換器，可即時切換全站文案：

- **實作方式**：`app/static/i18n.js` 定義 `I18N = { zh: {...}, en: {...} }`
  （中英各 329 個 key，逐項對齊、無缺漏），
  提供 `t(key, vars)`、`applyI18n(root)`、`setLang(l)`、`initLang()`。
- **套用範圍**：
  - 靜態文案以 `data-i18n`（純文字）、`data-i18n-html`（整段 HTML）、
    `data-i18n-ph`（placeholder）、`data-i18n-title`（title 提示）標記，於切換時統一套用。
  - 動態產生內容（KPI、SVG 圖表標題與 tooltip、三張摘要表、資料表欄位標題、
    查詢結果卡片、跨菌種矩陣、計畫頁來源檔案表）全部改以 `t()` 取字串。
  - 菌種／指標家族／比對方式等標籤另建 `org.*` / `fam.*` / `match.*` / `qt.*` 對照表。
- **偏好記錄**：語言寫入 `localStorage` 的 `amp-lang`，並同步 `<html lang>` 與頁面標題；
  首次進入時若無記錄，則依瀏覽器語言選擇（中文→繁體中文，其餘→English）。
- **多分頁同步**：`i18n.js` 監聽 `storage` 事件，任一分頁切換語言時，
  同來源的其他分頁會一併即時切換（不需重載頁面）。
- **不修改引擎**：引擎（`amp_search.py`）產生的固定備註（如「未找到完全相符資料…」）
  由前端 `ENGINE_NOTE_I18N` 對照表轉譯，引擎檔案維持零改動。

### 6.3 跨菌種活性彙整的輸出（矩陣寬格式）

「03｜序列與編號查詢」每一張命中卡片上方都有「跨菌種活性彙整」矩陣（指標家族 × 菌種 交叉表）。
該矩陣可透過兩個按鈕直接輸出為 CSV：

| 按鈕 | 位置 | 輸出內容 |
|---|---|---|
| **匯出此胜肽 CSV** | 每張命中卡片右上方 | 單一胜肽的跨菌種彙整 |
| **匯出全部命中 CSV** | 查詢結果區塊標題列 | 本次查詢所有命中胜肽的跨菌種彙整（每個胜肽一組列） |

#### 端點

```
GET /api/export/matrix?pid=<pid>[,<pid>…]
```

- `pid`：逗號分隔的肽編號（支援單一與批次）。
- 錯誤：`pid` 缺少 → HTTP 400「缺少 pid 參數」；查無資料 → HTTP 404「查無可匯出的跨菌種彙整資料」。
- 回應：`text/csv; charset=utf-8` + UTF-8 BOM，`Content-Disposition: attachment`，
  檔名為 `amp-matrix-p<pid>-<YYYYMMDD-HHMMSS>.csv`（單一）或
  `amp-matrix-hits<n>-<YYYYMMDD-HHMMSS>.csv`（批次）。

#### CSV 欄位定義

| 欄位 | 說明 |
|---|---|
| `peptide_name` | 胜肽主名稱 |
| `aliases` | 其他別名（以 `;` 分隔） |
| `sequence` | 胺基酸序列（正規化後） |
| `length` | 序列長度 |
| `indicator` | 指標家族（列）：`MIC` / `MIC90` / `IC50` / `MBC` / `HC50` / `Hemolysis`（語言中立） |
| `indicator_extra` | 指標的細部說明（如 `100% Hemolysis`） |
| `{ORG}` | 該菌種的測定值（含單位，如 `39 µg/ml`、`<0.5 µg/ml`）；無資料留空 |
| `{ORG}_n` | 該菌種此指標的測定筆數 |
| `{ORG}_strains` | 該菌種涉及的菌株（以 `;` 分隔） |
| `total_measurements` | 該胜肽跨菌種的總測量筆數 |

菌種欄位（欄組）固定保留 `NTM`（非結核分枝桿菌）與 `MTB`（結核分枝桿菌群），
其餘菌種依 `EC` → `PA` → `SA` → `HC` 順序出現，並取本次所有胜肽的**聯集**。

#### 設計要點

- **一律輸出全部菌種**：不受查詢頁當下的菌種篩選影響；資料取自引擎的
  `peptide_detail(pid).summary.matrix`（該矩陣本來就是未過濾的全菌種版本），
  `app/amp_search.py` 維持零改動。
- **批次檔的列結構**：單一胜肽時每個指標家族一列；批次時**每個胜肽一組列**，
  由該胜肽自身的指標家族決定列數（`indicator` 欄標示該列屬於哪個指標）。
- **前端實作**：`app/static/app.js` 的 `downloadMatrix()` 以 `fetch()` 取回 CSV、
  由 `Content-Disposition` 解析檔名後以 Blob 觸發下載，不會離開目前的查詢頁面；
  失敗時以 toast 顯示伺服器回傳的錯誤訊息。

### 6.4 胜肽清單輸出（依效力排序）

「03｜序列與編號查詢」選定菌種後，下方「該菌種的胜肽清單」右上角有
**「匯出全部胜肽 CSV」** 按鈕，可一次輸出該菌種（或不指定菌種時為全部）的
**完整**胜肽清單，並依**最低 MIC 由強到弱**排序。

#### 端點

```
GET /api/export/peptides?org=<ORG|ALL>[&q=<關字>][&family=<家族>]
```

- `org`：`ALL`（全部胜肽）或單一菌種代碼（`EC`/`PA`/`SA`/`NTM`/`MTB`/`HC`）。
  指定菌種時僅列出**該菌種有活性資料**的胜肽。
- 回應：`text/csv; charset=utf-8` + UTF-8 BOM，`Content-Disposition: attachment`，
  檔名為 `amp-peptides-<org|all>-<YYYYMMDD-HHMMSS>.csv`。

#### CSV 欄位定義

| 欄位 | 說明 |
|---|---|
| `#` | 輸出順序（依效力排名） |
| `name` | **胜肽名稱**（v1.4 新增；資料庫中最常出現的名稱） |
| `sequence` | 胺基酸序列（正規化顯示） |
| `length` | 序列長度 |
| `n_org_records` | 該菌種的活性紀錄數（`org=ALL` 時等於 `n_records`） |
| `n_records` | 跨菌種總紀錄數 |
| `best_mic_ugml` | **最低 MIC（µg/ml）** —— 排序依據，數值越小效力越強 |
| `best_mic_value` | 該筆測定的原始數值（未換算） |
| `best_mic_unit` | 該筆測定的原始單位（`µg/ml`／`µM`／…） |
| `best_mic_comparison` | 比較符號（`=`／`<`／`>`／`<=`／`>=`） |
| `best_mic_indicator` | 指標（`MIC`／`MIC90`／`MIC50`…） |
| `best_mic_organism` | 取得該最低值的菌名 |
| `best_mic_org_group` | 該菌種的群組代碼 |
| `n_mic_records` | 此胜肽在範圍內的 MIC 紀錄筆數 |
| `best_hc50_ugml` | **50% 溶血濃度（µg/ml）**（v1.4 新增；HC 菌種的排序依據，數值越高代表越不溶血） |
| `best_hc50_value` | 該筆測定的原始數值 |
| `best_hc50_unit` | 該筆測定的原始單位 |
| `n_hc50_records` | 50% Hemolysis 測定筆數 |
| `hc50_raw_ugml` | 超出合理上限（>10,000 µg/ml）而被排除於排序之外的原始值 |
| `n_hc50_implausible` | 上述被排除的筆數 |
| `pid` | 內部肽編號（可回查 `/api/peptide/<pid>`） |

#### 「效果最好」的定義（效力排序）

1. **效力 = 最低 MIC**：在指定範圍（該菌種或全部菌種）內，取此胜肽**最小**的 MIC 測定值。
2. **指標優先序**：同一胜肽若有一般 `MIC` 指標，用它；只有 `MIC50`／`MIC80`／`MIC90`
   者才改用那些指標，並於 `best_mic_indicator` 標明。
3. **比較符號**：同一數值時 `<`／`<=`（真值更低，效力更強）排在 `=` 之前，
   `>`／`>=` 排在最後；因此不會把「>32 µg/ml」誤判為比「=32 µg/ml」更強。
4. **單位統一換算到 µg/ml**（原始值與單位仍完整輸出於 `best_mic_value`／`best_mic_unit`）：
   - `µg/ml`、`mg/L` → 1 : 1
   - `µM` → `µM × MW / 1000`
   - `nM` → `nM × MW / 1e6`；`mM` → `mM × MW`；`M` → `M × MW × 1000`
   - `MW` 以 **110 Da × 胜肽長度** 估算（20 種標準胺基酸平均殘基量）；
     這是估算值，跨單位比較時請留意此假設。
   - 單位為「單位未知」者不參與效力排名（該胜肽列於無 MIC 的區塊）。
5. **無 MIC 數值者排在最後**，再依紀錄數、`pid` 次序排列。
6. **溶血性（HC）菌種例外**：HC 沒有任何 MIC 紀錄，v1.4 起改以
   **50% 溶血濃度（HC50）** 為效力指標 —— 取該胜肽所有 50% Hemolysis 測定中**最小**的 µg/ml
   為代表值，排序時**由高到低**（越高代表越不容易破壞紅血球、選擇性越好），
   無 50% 溶血測定者排在最後。

#### 實際檔案

`exports/` 資料夾已附本次產出（依菌種各一份 + 全部胜肽一份）：

| 檔案 | 內容 |
|---|---|
| `amp-peptides-all-20261123.csv` | 全部 18,895 條胜肽 |
| `amp-peptides-ec-20261123.csv` | EC 15,103 條 |
| `amp-peptides-pa-20261123.csv` | PA 10,268 條 |
| `amp-peptides-sa-20261123.csv` | SA 14,104 條 |
| `amp-peptides-ntm-20261123.csv` | NTM 459 條 |
| `amp-peptides-mtb-20261123.csv` | MTB（結核分枝桿菌群）353 條 |
| `amp-peptides-hc-20261123.csv` | HC 9,355 條（依 50% 溶血濃度由高到低） |

### 6.5 查詢頁下方表改為該胜肽確實資料

「03｜序列與編號查詢」每一張命中卡片的下方表，兩種視圖都可以展開成**該胜肽在資料庫中的實際紀錄**，
而非僅顯示彙整值。

| 位置 | 操作 | 展開內容 |
|---|---|---|
| 「跨菌種活性彙整」矩陣 | 點擊任一有資料的儲存格 | 該**胜肽 × 指標家族 × 菌種**在資料庫中的**全部實際量測值**（指標、活性值、單位、比較符、濃度、目標／菌株、培養基、pH、CFU、來源檔、文獻、資料ID） |
| 「原始紀錄 (N)」表 | 點擊任一列 | 該筆紀錄的**完整 54 個實際欄位**（含序列、活性值、比較符、菌株、培養基、pH、鹽類、離子強度、CFU、活性功能、胜肽類別、合成方式、來源檔、文獻、URL…） |

#### 對應規則（與引擎彙整完全一致）

矩陣儲存格只顯示彙整值（例如 `1.56 µg/ml　n=7`），展開後則列出該格 7 筆真實量測值。
儲存格 → 實際紀錄的對應方式**完全比照引擎 `_matrix()`／`_aggregate()` 的列標籤規則**實作於前端：

- 引擎的列標籤：`Hemolysis` 家族固定為「溶血 (50% Hemolysis)」，其餘家族取該格的 `indicator`；
- 前端 `cellFamilies()` 由 `summary.cells` 反推每個儲存格對應的 `ind_family`，
  再以 `org_group + ind_family` 篩出 `hit.records` 中的原始紀錄；
- 篩出的筆數與引擎彙整的 `n` **逐格相等**（已對 6 組查詢、157 個有資料的儲存格驗證，0 差異）。

#### 實作位置

- 全部在**前端層**完成（`app/static/app.js`），未改動 `app/amp_search.py`，
  等價性測試仍維持 **846 項 0 差異 0 例外**；
- 資料來源為搜尋結果既有的 `hit.records`（完整欄位）與 `hit.summary.cells`，
  **未新增 API 端點**，查詢結果的傳輸量不變；
- 順帶修正既有缺陷：原先點擊「原始紀錄 (N)」子頁籤會拋出 `ReferenceError: h is not defined`，
  導致該表從未真正渲染（v1.2 線上版即有此問題）；現已改以 `data-idx` 對應命中資料並修正。

#### 線上實測（v1.3）

於執行中的本機系統（`http://127.0.0.1:8765/`）實際走一遍：

1. `03｜序列與編號查詢` → 菌種按鈕選 `MTB`（結核分枝桿菌群）→ 標題改為「該菌種的胜肽清單 — MTB 結核分枝桿菌群」；
2. 點第一條胜肽 `GLRRLFADQLVGRRNX` → 命中 **Lassomycin**（序列長度 16 aa，活性紀錄 26 筆），MTB 篩選確實生效；
3. 點矩陣 `MTB` 儲存格（彙整值 `0.39 µg/ml　n=26`）→ 展開「MTB 結核分枝桿菌群 × MIC 的實際量測值（26 筆）」，
   逐列列出 0.39／0.39-0.78／0.78／0.78-1.56／1.56／1.56-3.1／3.1 µg/ml，
   含菌株 `mc2-6020`／`H37Rv`／`136`／`30`／`186`／`83-86`／`7`／`189`／`3`、培養基 `M7H9B`、
   來源檔 `5_MTBC_tuberculosis_complex_MIC.csv`、資料ID `DBAASPR_5555`／`dbAMP_31755`；
4. 點「原始紀錄 (26)」子頁籤（修正後可正常切換）→ 點第一列 → 展開「紀錄 `dbAMP_31755` 的完整實際欄位」54 欄
   （rid 137020、series_id `MTB-000305`、source_folder `dbAMP`、value `0.39 µg/ml`、target `mc2-6020`…）。

另以 API 直接重算比對：`n_records = 26`、該格 `n = 26`、26 筆重算值與 `cell.n` 一致、
`value_text`／`strains`／`mediums`／`src_tag`／`data_ids` 與畫面完全相同、`rid=137020` 逐欄吻合。
瀏覽器 Console 全程 0 error / 0 warn。

---

### 6.6 菌種為最上級與該菌胜肽清單重新優化

「03｜序列與編號查詢」改為**兩段式流程**，並把「該菌種的胜肽清單」由一份 20 筆的流水帳
改為可排序、可篩選、可翻頁的**依該菌處理**清單。

#### 版面：菌種是最上級

| 步驟 | 內容 |
|---|---|
| 步驟 1｜先選擇菌種 | `ALL`／`EC`／`PA`／`SA`／`NTM`／`MTB`／`HC` 七個按鈕（含各菌種紀錄數；`ALL` 為 103,634，v1.8 去重後）；**尚未選擇時，下方顯示「請先選擇菌種」引導卡** |
| 步驟 2｜序列／編號／名稱 統一查詢 | 輸入查詢字串才做精準比對；查詢結果同樣受所選菌種限制 |
| 下方結果 | **選完菌種立即跳出**該菌種的胜肽清單（不用先輸入任何字串） |

- `ALL` 也可選（原先選了 `ALL` 下方是空白，屬死路），此時顯示全部 18,895 條胜肽；
- 切換菌種會重設分頁與清內篩選條件，排序方式則保留使用者的選擇。

#### 清單欄位（依該菌處理）

| 欄位 | 說明 |
|---|---|
| `#` | 依分頁連續編號 |
| **胜肽名稱** | 取該序列在資料庫中最常出現的名稱（`records.name`）；**這是 v1.4 新增欄位**，v1.3 只顯示序列，看不出是什麼胜肽 |
| 序列 | 正規化序列（點擊即查詢） |
| 長度 | 胺基酸數 |
| **最佳 MIC（越低越強）** | 該菌種的最低 MIC（µg/ml），後方標示 `n=` 測定筆數 |
| **最佳 HC50（越高越不溶血）** | 溶血性菌種（HC）沒有 MIC，改用 50% 溶血濃度（µg/ml）；**越高代表越不容易破壞紅血球（選擇性越好）** |
| 該菌種紀錄數 | 該胜肽在此菌種的活性紀錄筆數 |
| 總紀錄數 | 該胜肽在全部菌種的紀錄筆數 |

#### 互動

- **三種排序**：依該菌效力（預設）／依該菌紀錄數／依總紀錄數；
- **清內篩選**：在清單內以**胜肽名稱或序列**即時篩選（輸入 320 ms 後自動重繪，焦點與游標位置保留）；
- **完整分頁**：每頁 50 筆，可翻頁（HC 9,355 條 = 188 頁、ALL 18,895 條 = 378 頁），不再只顯示前 20 筆；
- **點名稱或序列**皆可查詢該胜肽，名稱連結以名稱直接比對、序列連結以序列直接比對；
- **匯出全部胜肽 CSV**：依該菌效力由強到弱輸出完整清單。

#### 效力指標依菌種語意切換

| 菌種 | 指標 | 方向 | 範例（資料庫實際最佳值） |
|---|---|---|---|
| EC／PA／SA／NTM／MTB／ALL | 最低 MIC | 越低越強 | MTB：`Rufomycin-1` 0.00308 µg/ml、`Ilamycin F` 0.007546、`Griselimycin CGM` 0.014 |
| HC（溶血性） | 50% 溶血濃度 | 越高越不溶血 | `Immunosin-4` 9,586 µg/ml、`Immunosin-5` 8,458、`Eyesin-5` 8,458 |

MIC 與 HC50 的換算規則沿用既有慣例：µM／nM／mM 以 110 Da × 序列長度估算 MW 換算 µg/ml；
HC50 取該胜肽所有 50% Hemolysis 測定中最小的一個（與引擎 `_matrix()` 的 `pick()` 規則一致）。

#### 異常值的處理（資料本身不動）

原始來源檔 `HC_溶血.csv` 中有極少數明顯異常值（例如 `Medusin-PT` 的 `1.814E6 µg/ml`，換算後已是 1.8 kg/L）。
這些值**保留在資料庫與原始紀錄中**，但：

- 排序時排除超過 **10,000 µg/ml（1% w/v）** 的值（合理上限，溶血測定的實務上限）；
- 被排除者仍會顯示在清單上（黃色虛線標示），滑鼠停留可看到說明；
- CSV 匯出另設 `hc50_raw_ugml`、`n_hc50_implausible` 兩欄記錄原始值與被排除的筆數。

#### 實作位置

- 資料層（`app/server.py`）：`DataService.peptides()` 擴充 `name`／`best_mic_*`／`best_hc50_*`／`sort`／`page`；
  新增 `peptide_names()`、`hemolysis_potency()`，並以 `_cached()` 快取（名稱表與兩張效力表）；
  `/api/export/peptides` 同步改為依該菌語意排序並新增名稱與 HC50 欄位；
- 前端（`app/static/app.js`）：`selectOrg()`、`showOrgPrompt()`、`effCell()`、`sig4()`、
  `renderOrgBrowse()` 重寫（工具列、排序、篩選、分頁、匯出）；
- `app/amp_search.py` **維持零改動**，等價性測試仍為 **846 項 0 差異 0 例外**。

#### 線上實測（v1.4）

於執行中的本機系統實測：

1. 進入 `03｜序列與編號查詢` → 步驟 1 菌種列與步驟 2 查詢卡依序呈現，下方顯示「請先選擇菌種」引導；
2. 點 `HC`（溶血性）→ 立即跳出「該菌種的胜肽清單 — HC 溶血性（共 9,355 條）」，
   欄位為「最佳 HC50（越高越不溶血）」，首列 `Immunosin-4` 9,586 µg/ml、`Immunosin-5` 8,458、`Eyesin-5` 8,458…；
3. 切換排序為「依該菌紀錄數」→ 第一列回到 `XXXXXXXXXXXX`（該菌種 71／總計 307），
   同時多出名稱 `(NLys-Nspe-Nspe)4, Peptoid 1` 與 HC50 `6.25 µg/ml`；
4. 清內篩選輸入 `Eyesin` → 精準命中 8 筆（Eyesin-1～8）；
5. 翻頁器顯示「第 1 / 188 頁 · 每頁 50 筆 · 共 9,355 筆」；
6. 點 `MTB` → 欄位改為「最佳 MIC（越低越強）」，首列 `Lassomycin` 0.39 µg/ml `n=26`（該菌種 26／總計 34），
   其餘含 `Wollamide B [Orn6k]` 3.13、`Hytramycin I` 1.5、`Griselimycin CGM` 0.014、`Enterocin AS-48` 16…；
7. 點名稱 `Lassomycin` → 自動帶入查詢並命中該胜肽（`#search?q=Lassomycin`，MTB 篩選生效，26 筆紀錄）；
8. 切換 English → 標題、欄位、說明、提示全數轉為英文（`Best MIC (lower = stronger)` 等）；
9. Console 全程 0 error / 0 warn。

---

### 6.7 選擇性散佈圖與胜肽比較模式（v1.6）

#### (a) 總覽頁：MIC 與溶血選擇性散佈圖

「01｜可視化總覽」新增全寬卡片「**MIC 與溶血選擇性散佈圖（log–log）**」：

| 項目 | 說明 |
|---|---|
| 資料範圍 | 同時具備最低 MIC（非 HC 菌種）與 50% 溶血濃度（HC50）的肽，共 2,870 條 |
| 座標 | X = 最低 MIC（µg/ml）、Y = HC50（µg/ml），兩軸固定 10^-4 ~ 10^4 對數刻度 |
| 顏色 | 依 SI 分級：SI ≥ 100 綠、10–100 青、< 10 灰；圖例附總數 |
| 等值線 | SI = HC50 ÷ MIC 的 1／10／100 三條虚線對角線（越靠左上選擇性越好） |
| 互動 | hover 顯示名稱／MIC／HC50／SI／長度；點擊任一點跳轉查詢該肽 |

- 資料由新端點 `GET /api/scatter` 提供（快取 600 秒；`limit` 可取樣，預設全量）；
- 渲染於前端自繪 SVG（`app/static/app.js` 的 `drawScatter()`），零外部相依。

#### (b) 查詢頁：勾選比較模式

「03」頁「該菌種的胜肽清單」每列首欄新增**勾選框（選）**：

- 最多同時選 **6 條**（超過以 toast 提示）；選擇**跨分頁、跨菌種保留**，切換菌種不清除；
- 選取後工具列出現「已選 N 條」＋**比較所選／熱力圖／清除所選**；
- 「比較所選」開啟比較視窗（Esc／點背景／✕ 皆可關閉），預設**並排比較**檢視：
  - 屬性（列）× 胜肽（欄）：序列、長度、淨電荷（pH 7）、分子量、pI、GRAVY、
    Boman 指數、疏水力矩、最低 MIC、HC50、SI、紀錄數、涵蓋菌種，
    以及 EC／PA／SA／NTM／MTB／HC 各菌最佳活性（MIC 或 HC50）；
  - 每列最佳值以**青色加亮**（MIC 取最低，HC50／SI 取最高），單一有值者不加亮；
  - 欄首附「查詢」連結與「✕ 移除」按鈕（移除後即時重抓）。

#### (c) 比較視窗：批次活性熱力圖

同一視窗切換「**活性熱力圖**」檢視：**胜肽（列）× 菌種（欄）** 的色階網格。

| 菌種欄 | 色階語意 |
|---|---|
| EC／PA／SA／NTM／MTB | 深青 = MIC 低（效力強）→ 淺 = MIC 高（效力弱），以 log10 值映射透明度 |
| HC | 深藍 = HC50 高（不易溶血）→ 淺 = HC50 低（易溶血） |

- 格內顯示換算後的 µg/ml 值；hover 顯示指標與比較符號；點擊任一格查詢該肽；
- 無資料格顯示 `—`；下方附雙色階圖例與操作提示；
- 開啟中切換介面語言時，標題與內容即時以新語言重繪。

#### (d) API 契約（v1.6 新增）

| 端點 | 說明 |
|---|---|
| `GET /api/scatter[&limit=8000]` | `{total, points:[{pid, name, sequence, length, mic_ugml, hc50_ugml, si, mic_comparison, hc50_comparison, n_mic, n_hc50, n_records}]}`；以 MIC 測定筆數由多到少排序 |
| `GET /api/compare?pids=<pid[,pid…]>` | `{peptides:[…], org_order, org_labels}`；每肽含理化描述子（`mw`/`charge`/`pi`/`gravy`/`boman`/`hphob`）、SI 與 `org_cells`（跨菌種最佳活性）；`pids` 去重後最多 8 個，缺參數回 HTTP 400 |

- `compare()` 複用既有 `peptide_detail()`／`physchem_map()`／`selectivity_map()`／
  `cross_org_matrix()`（後兩者為 v1.5 既有快取表），`amp_search.py` 維持零改動；
- 附帶修正 `selectivity_map()` 的 `n_mic_records` 恒為 null 的缺陷
  （`peptide_potency()` 回傳 tuple，原計數被丟棄），散佈圖排序與 tooltip 因此可用。

#### 線上實測（v1.6）

於執行中的本機系統（`http://127.0.0.1:8765/`）實際走一遍：

1. `01｜可視化總覽` → 散佈圖卡片渲染 2,870 個點、SI 等值線與三色圖例；
2. 點擊任一點 → hash 變為 `#search?q=RWRWRWX`，自動切到查詢分頁並命中該肽；
3. `03` 頁選 EC → 勾選前 3 條 → 工具列顯示「已選 3 條」→「比較所選」；
4. 並排比較：19 列 × 3 欄，3 個最佳值加亮；切「活性熱力圖」→ 8 格有值、色階與圖例正確；
5. 開窗切換 中文／English → 標題、表頭、圖例即時重繪雙語；
6. Esc 關窗；全程 Console 0 error / 0 warn。

---

### 6.8 DBASSP 為主去重與補充資料（v1.8）

**動機**：同一序列（`seq_key`）＋同菌種（`org_group`）＋同指標家族（`ind_family`）的
紀錄會散落在 4 個來源（DBASSP、dbAMP、DRAMP、ADP6）。跨來源的「同序列同菌種」
重複會同時出現在「全部資料」頁與統計中，造成活性劑／入總數等數字膨脹。

**規則**（`_process_dedup.py` 第 1 輪、第 2 輪）：
- 同群組**有 DBASSP** → 其餘來源（dbAMP／DRAMP／ADP6）整段移除，DBASSP 全留。
- 同群組**無 DBASSP** → 全留（其他來源是該序列該菌種的唯一資料）。
- 無序列紀錄 → 全留。
- 第 2 輪再清掉同 `seq_key`+`org_group` 跨來源殘留（406 筆）。

**結果**：`records` 153,837 → 103,634；被移除紀錄與「同序列但數值不同」對照
另存 `app/data/supplement.db`（見 [§4 資料庫 Schema](#4-資料庫-schema)）。
統計（活性劑、入總數等）已扣除同序列同菌種不同來源的重複後重算。

**端點與前端**：
- `GET /api/supplement`（`table=value_diff_pairs|removed_records|supplement`、`q=` 搜尋、回 `summary` 各表筆數）
- `GET /api/supplement/conflicts?seq_key=`（同序列跨來源不同數值對照）
- 「02 全部資料」新增補充資料分節；「03」命中卡片對有衝突者加 † 標記。

### 6.9 機器學習與可解釋性（v1.9 / Phase 0）

**定位**：以「大數據＋機器學習」為主力、**減少濕實驗量**。以既有 103,634 筆活性
數據訓練 QSAR，in-silico 預排名，只把 Top-N 送濕實驗確認。

**架構（獨立 venv，網頁端保持零相依）**：
- 網頁端 `server.py` 只用 Python 標準函式庫、秒開、完全離線。
- ML 獨立於 `app/ml_venv`（`numpy`／`pandas`／`scikit-learn`／`lightgbm`／`shap`）。

**資料與建模**（`app/ml/features.py`、`app/ml/train.py`）：
- 樣本＝`(序列 × 菌種)` 可解析 MIC 對（77,962 對；EC/PA/SA 訓練池＋NTM/MTB 跨菌種留出）。
- 目標＝`log10(MIC µg/ml)`；`µM` 依序列分子量換算；界限值加 `bounded` 旗標。
- 特徵＝8 理化描述子（MW／淨電荷／pI／GRAVY／Boman／疏水力矩／芳香族／長度）
  ＋ 20 胺基酸比例 ＋ top-40 3-mer 占比 ＋ 菌種 one-hot ＋ `n_records`／`n_orgs`（共 57 維）。
- **防洩漏**：5-mer union-find 把近親序列聚成 1,041 群，整群切 train/val；
  NTM（632）＋MTB（854）全數留出做跨菌種泛化。

**基線結果（LightGBM）**：
- 訓練池：RMSE≈0.49 log10（≈3.1 折）、R²≈0.59。
- 5-mer 留出：RMSE≈0.63 log10（≈4.3 折）、R²≈0.40。
- NTM/MTB 跨菌種留出：RMSE≈0.80 log10（≈6.3 折）、R²≈0.24（跨菌種較難，符合預期）。
- Top-50 候選中 active（MIC≤16 µg/ml）命中：val 37/50、holdout 36/50——
  相對基礎率（38%、47%）有提升，可用於「只送 Top-N 上機」減量。

**XAI（SHAP，`shap.TreeExplainer`）**：
- 最重要特徵：`bounded`（界限值旗標）、`net_charge`、`n_records`、`molecular_weight`、
  `isoelectric_point`、`n_orgs`、`org_EC`、`hydrophobic_moment`、`boman`、`gravy`。
- 最重要 3-mer：`XXX`（未知殘基）、`KKL`、`RRR`、`RPP`、`WKK`、`KLK`、`AKK`、`LRK`…
  ——**帶電／鹼性 K/R 3-mer 主導活性與選擇性**，可直接指下代突變設計。

**產出**：
- `app/data/models/mic_lgbm_val.joblib`、`mic_lgbm_all.joblib`、`manifest.json`（含評估與 SHAP 摘要）。
- `app/ml/ml_results.json`：評估摘要與可解釋結論。

**下一步**：Phase 1~2（推薦端點、05 分頁、XAI）已於 v1.10 落實（詳見 [6.10](#610-ml-預測與預選前端v110)）。
「醫師預選」**不另設獨立入口**；其核心功能保留於 05 分頁與 `GET /api/recommend`
（`safety`＝HC50 安全門檻、`active` 旗標、觀測＋預測排序、溯源與 † 衝突標記），
未來若需對外開放再包裝入口即可，端點與資料結構無需更動。

### 6.10 ML 預測與預選前端（v1.10）

**獨立 ML 服務**（與主站 8766 分離，主站保持純標準函式庫、離線可用）：

```bat
:: 方式一：一鍵（start.bat 會自動偵測 ml_venv 並並行啟動 ML 服務）
start.bat

:: 方式二：手動分兩支
start.bat            :: 主站 http://127.0.0.1:8766/
start_ml.bat         :: ML   http://127.0.0.1:8768/
```

| 端點（8768） | 說明 |
|---|---|
| `GET /api/ml/status` | 模型／manifest 摘要（特徵數、訓練對數、評估） |
| `GET /api/recommend?org=SA&top_n=30&safety=100&sort=pred[&q=&active=1]` | 候選推薦：觀測 MIC＋LightGBM 預測、HC50 proxy、SI、`active` 旗標、`value_conflict`（跨來源 †）；`safety`＝HC50 安全門檻 |
| `GET /api/recommend/export`（同參數） | 工作單 CSV（UTF-8 BOM、attachment） |
| `GET /api/xai/global` | 全局 SHAP 特徵／3-mer 重要性（manifest 摘要） |
| `GET /api/xai/attrib?seq=&org=&top_k=12` | 逐殘基 SHAP 歸因（3-mer 值平均分配到位置） |
| `GET /api/xai/mutate?seq=&org=&depth=3` | 貪心反事實突變（每步在所有位置×20 aa 中選預測 logMIC 下降最大者） |
| `GET /api/profile?seq=` | 單序列全覽：跨菌種觀測 MIC/MBC/HC50＋模型預測、同序列跨來源 † 衝突對照、參考文獻／溯源（`value_diff_pairs`、`supplement.db`） |
| `GET /api/crossvalues?seq=` | 同序列全量跨來源值並排熱圖：`amp.db` 保留（kept）＋ `supplement.db` 移除（removed），依（來源×菌種×指標）群組，µM 依分子量換算 µg/ml |
| `GET /api/similar?seq=&limit=10` | 同 5-mer 家族相似度候選：與輸入序列共現 5-mer 最多的其他序列（`_K5` 全庫 5-mer 索引、執行緒安全快取） |
| `GET /api/pk_placeholders?seq=` | 醫師預選資料缺口：耐藥性／PK（半衰期、血漿穩定性、膜穿透、Cmax、毒性）「未評估」佔位 |
| `GET /api/model/report` | ④ 模型獨立驗證：val 模型對 NTM+MTB 跨菌種 holdout（RMSE/MAE/R²，log10 尺度）＋ train 池與 holdout SHAP 重要性的 **Spearman ρ**＋top-15 特徵漂移 |
| `GET /api/synthfeas?seq=` | ⑤ 合成可行性分級：依 `synth_type`（Synthetic/Ribosomal/Nonribosomal）、`complexity`、長度、Cys 數、D-aa／修飾回 `feasibility`（low/medium/medium_high/high）＋ `feasibility_label`（中／英）＋註解 |
| `GET /api/meta_analysis?seq=` | ⑤ 條件正規化跨研究 meta：依 `medium` 分組 pooled 中位 MIC；指定 `seq` 時回跨研究 pooled/IQR/CV（log10）／一致性 |

**前端「05｜ML 預測與預選」分頁**（`index.html` `tab-ml`）：
- 推薦控制列：目標菌種、HC50 安全門檻、顯示筆數、排序（預測/觀測 MIC、SI）、序列/名稱過濾、僅 active；
  候選表列（排名、名稱、序列→跳轉查詢頁、預測/觀測 MIC、HC50 proxy、SI、紀錄數），
  「匯出工作單 CSV」「匯出 FASTA」兩鍵。
- XAI 區：預測 MIC、**逐殘基 SHAP 色帶**（綠＝提升活性、紅＝降低活性、含模型 baseline 與特徵分級）、
  反事實突變建議（位置、替換、效力提升倍數、批量預測＋strengthens 旗標）、全局特徵重要性。
- **序列全覽卡（`loadProfileCard`）**：一鍵載入 6 端點（`/profile`＋`/crossvalues`＋`/similar`＋
  `/pk_placeholders`＋`/synthfeas`＋`/meta_analysis`），子區塊 `mlp-cross`（同序列跨來源並排熱圖）、
  `mlp-similar`（同 5-mer 家族候選，可跳轉）、`mlp-pk`（耐藥性/PK 未評估佔位）、
  `mlp-synth`（合成可行性分級）、`mlp-meta`（條件正規化跨研究 pooled/IQR/CV/一致性）。
- **模型驗證獨立卡**（`loadModelReport`、`btn-model-load`）：顯示跨菌種 holdout R²、Spearman ρ、
  RMSE（fold）與 top 特徵排名漂移（h→t），標記 stable／drift。
- **跨頁 † 串聯**：03 頁命中卡片的 † 值衝突標記（`conflict-badge`）與 05 全覽卡的 † 同序列值衝突
  皆可點擊，`ml-profile-jump` 事件跳轉 05 頁載入該序列全覽。
- **免責卡**：研究輔助、非醫訊；未納入耐藥性與 PK（以佔位標示缺口）。
- 雙語（`i18n.js` `ml.*` key，92 組 zh/en 對齊），ML 服務未啟動時顯示「ML 服務未回應」提示而不崩壞。

**程式結構**：

```
app/ml/features.py        Phase 0 特徵矩陣
app/ml/train.py           Phase 0 訓練＋評估＋SHAP
app/ml/model_features.py  推論期 57 維向量化＋逐殘基歸因＋貪心突變
app/ml/ml_server.py       獨立 HTTP 服務（port 8768）
app/ml_venv/              ML 專用 venv（numpy/pandas/sklearn/lightgbm/shap）
app/data/models/          mic_lgbm_all.joblib / manifest.json
```

> 「醫師預選」未設獨立入口：其功能（依菌種＋HC50 安全門檻＋觀測/預測排序推薦、
> 含溯源與 † 衝突標記）已內建於 05 分頁與 `GET /api/recommend`（`safety`、`active` 參數），
> 需要對外開放時僅須包裝入口，端點與資料結構不必更動。

---

### 6.11 活性值正規化（v1.23）：µg/ml、有效性與 HC50 判定

所有「最佳值、排序、SI、統計、ML 特徵」都只讀 `records` 上的四個衍生欄位，
規則集中在 `app/activity.py`，重建索引時寫入，舊資料庫可用遷移腳本補齊。

| 欄位 | 型別 | 說明 |
|---|---|---|
| `value_ugml` | REAL | 正規化活性值（µg/ml）。µM/mM/M/nM 依分子量換算；`mg/L` 等值；`mg/ml`×1000；`µg/L`÷1000 |
| `value_note` | TEXT | 換算備註：`range_lower_zero`／`upper_only`／`mw_partial`／`unit_unknown`／`no_mw`／`zero` |
| `is_valid` | INTEGER | `1`＝可參與最佳值與排序；`0`＝0／負值或無法換算 |
| `is_hc50` | INTEGER | `1`＝真 HC50（`ind_family='HC50'` 或 indicator 以「50% Hemolysis」開頭） |

- **單一尺度**：不得再以 `CAST(value_num AS REAL)` 比較或排序，一律用 `value_ugml`（`WHERE is_valid=1`）。混單位會讓 µM 值被當成 µg/ml。
- **0／負值無效**：原始資料的 `0.0` 代表「未測到抑制」，不參與最佳值；區間且下界為 0 時取上界並標 `range_lower_zero`。
- **HC50 判定**：用 `activity.hc50_indicator()`（`^50\s*%\s*hemolysis`），不可用 `LIKE '%50%Hemolysis%'`（會誤收 `>50% Hemolysis`、`9.63±1.50% Hemolysis` 等）。
- **未知殘基**：`activity.mw_for_conversion()` 以平均殘基質量 110 Da 估算 X/B/Z/J/O/U，並標 `mw_partial`（僅影響 µM→µg/ml 換算）。

遷移（既有資料庫就地補欄位，可重複執行）：

```bash
python app/migrate_activity.py --dry-run   # 先看分布
python app/migrate_activity.py             # 回填 value_ugml / value_note / is_valid / is_hc50
```

`build_index.py` 重建索引時會直接寫入這四欄，因此**不需要**再跑遷移。

---

## 7. 重建索引與驗證

`build_index.py` 會掃描來源資料夾內全部 CSV（36 檔），重建 `amp.db`：

```bash
# 重建到新檔並與現有 DB 逐表逐欄比對
python -u build_index.py --out app\data\amp_rebuilt.db --compare app\data\amp.db

# 只重建
python -u build_index.py --out app\data\amp.db
```

比對結果（`verify_build.py`）：

```
[files]            一致（30 列）
[records]         一致（103634 列，v1.8 去重後；重建原始 CSV 時為 153837 列）
[peptides]        一致（18895 列）
[id_index]        一致（471728 列，v1.8 清除懸空列；重建原始 CSV 時為 611954 列）
[kmer_index]      一致（292408 列）
[peptide_segments] 一致（107195 列，v1.8 去重後；重建原始 CSV 時為 157003 列）
[meta]            一致（built_at 已忽略）
```

也就是說，**從原始 CSV 可以完全還原出與現行 `amp.db` 相同內容的索引**。
（`meta.built_at` 為建置時間戳，每次重建必然不同，比對時刻意忽略。）

---

## 8. 測試

```bash
python -u test_equivalence.py   # 引擎等價性：846 項輸出，0 差異
python -u test_api.py           # API 逐支驗證
python  test_search.py          # 原廠既有引擎測試
```

### 關於 `amp_search.pyc` 這個 oracle

`app/amp_search.pyc` 是原始查詢引擎的位元碼。`amp_search.py` 是據以還原的可讀原始碼，
差異測試以 `.pyc` 為 oracle 逐項比對輸出（正規化為 JSON 後完全相等）。

> ⚠️ **重要陷阱**：這個 `.pyc` 必須留在 `__pycache__` **之外**。
> Python 匯入 `amp_search.py` 時會自動覆寫 `__pycache__/amp_search.cpython-314.pyc`，
> 若從該處取檔，測試會變成「自己跟自己比」而假性通過（此陷阱曾造成 325 個差異被完全漏掉）。
> `test_equivalence.py` 已加上檔案大小守門（必須為 36,617 bytes），
> 並將**任何例外一律視為失敗**，避免「雙方拋同一例外」被誤判為等價。

---

## 9. 設計說明

- **後端**：只用 Python 標準函式庫的 `http.server`（`ThreadingHTTPServer`），
  每個執行緒使用獨立唯讀 SQLite 連線。儀表板統計結果快取 120 秒，
  啟動時背景預熱，前端首次載入即可直接取用。
- **前端**：零外部相依、無 CDN、無框架；直方圖／長條圖／圓餅圖皆以原生 SVG 自繪，
  支援淺深色系、深色網格背景與響應式版面。
- **多語系**：`i18n.js` 以字典 + `data-i18n*` 標記 + `langchange` 事件實作，
  切換語言時重繪總覽、資料表、查詢結果、計畫頁等所有動態區塊；
  偏好存於 `localStorage`（`amp-lang`），無需重新載入頁面。
- **菌種篩選**：一律在**伺服器層**（SQL JOIN + 過濾後以引擎 `_aggregate()` 重新彙整）
  與**前端層**實作，`app/amp_search.py` 保持唯讀，確保 846 項等價性測試持續全數通過。
- **路由**：分頁與查詢狀態寫入 URL hash（`#tab?q=...`），可直接分享或重現查詢結果。
- **效能**：分析查詢以單次掃描 + JOIN 取代相關子查詢；
  `top_peptides`、`selectivity` 改用 `GROUP BY`；
  `peptides` 依菌種篩選改用 `JOIN (SELECT seq_key, COUNT(*) … GROUP BY seq_key)`，
  可同時取得該菌種的紀錄數並依此排序。

### 未來擴充

前端僅依賴上述 JSON 契約，後端可平移至 FastAPI + PostgreSQL + React 而**前端不需改動**。
若要支援更多資料來源，只需在 `build_index.py` 的 `ORG_BY_PREFIX` 與 `CSV_COLS` 對照表
增加對應規則即可，索引建置與驗證流程不變。

---

## 10. 資料判讀注意事項

1. **數值必須連同比較符號與單位解讀**：`>32 µg/ml` 與 `=32 µg/ml` 意義完全不同，
   前端表格一律保留 `comparison` 與 `unit` 欄位。
2. **不同菌種的 MIC 不可直接相加或平均**：測定條件（培養基、pH、CFU、離子強度）可能不同，
   跨菌種比較僅供參考。
3. **溶血指標是「濃度下的溶血比例」**：`50% Hemolysis` 表示在該濃度下溶血 50%，
   數值越高代表該濃度下溶血越嚴重，與 MIC 的「越高越強」方向相反。
4. **來源為文獻彙整資料**：同一條目的活性值來自不同文獻的測定結果，
   數值本身不構成任何實驗結論，需回到原始文獻確認。
5. **平台不做任何療效推論**：此系統僅整理與呈現既有文獻數據。
6. **`0` 不是「MIC=0」**：原始資料中的 `0.0` 代表未測到抑制（或該欄位無值），
   v1.23 起一律標為 `is_valid=0`、不參與最佳值；`0–32.5` 這種區間取下界 0 無意義，
   改取上界 32.5 並在介面標 `*`。
7. **最佳 MIC 一律是 µg/ml**：µM 值已依分子量換算（未知殘基以 110 Da 估算並標 `mw_partial`），
   排序不可直接比較原始 `value_num`。
