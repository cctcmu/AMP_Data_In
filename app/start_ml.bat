@echo off
rem MIC BioActivity — ML service (Phase 1~3)
rem 需要 ml_venv（numpy/pandas/sklearn/lightgbm/shap）
rem 主站 server.py（8766）保持純標準函式庫；ML 服務獨立 8768。
setlocal
set "APP_DIR=%~dp0"
set "PY=%APP_DIR%ml_venv\Scripts\python.exe"
if not exist "%PY%" (
  echo [ml] ml_venv not found. Create it with:
  echo   python -m venv "%PY%"
  echo   uv pip install --python "%PY%" numpy pandas scikit-learn lightgbm shap
  pause
  exit /b 1
)
echo [ml] starting on http://127.0.0.1:8768/
"%PY%" -B "%APP_DIR%ml\ml_server.py" --host 127.0.0.1 --port 8768
