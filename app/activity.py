# -*- coding: utf-8 -*-
"""
activity.py — 活性值正規化（µg/ml）與有效性判定
------------------------------------------------------------------
統一「活性值 → 可比較的 µg/ml 數值」規則，供 build_index.py（寫入
records.value_ugml）、server.py（排序／最佳值／SI）、ml/features.py 共用。

規則
  * 0 或負值一律視為無效（原始資料把「未測到／未成長抑制」記成 0.0，
    若當成有效值，best MIC 會變成 0，SI 變成無限大）。
  * 區間 0–32.5（下界無效、上界有效）→ 以「上界」作為保守估計，
    並標記 note='range_lower_zero'，避免整筆被丟棄。
  * µM / mM / M / nM 依分子量換算成 µg/ml；mg/L 等值；mg/ml ×1000；
    µg/L ÷1000；單位未知者若數值 <1000 暫視為 µg/ml（note='unit_unknown'）。
  * 50% Hemolysis 判定採「指標字串開頭即 50%」的正規表達式，
    不可用 LIKE '%50%Hemolysis%'（會誤收 '>50% Hemolysis'、
    '9.63±1.50% Hemolysis' 等非 HC50 測定）。
"""
import re

# 依分子量的莫耳濃度 → µg/ml 係數（mol/L × g/mol × 1000）
MOLAR_FACTOR = {'uM': 1e-6, 'mM': 1e-3, 'M': 1.0, 'nM': 1e-9}

_HC50_RE = re.compile(r'^50\s*%\s*hemolysis', re.I)

# 未知／修飾殘基（X B Z J O U）：換算分子量時以平均殘基質量近似
STD_AA = 'ACDEFGHIKLMNPQRSTVWY'
UNKNOWN_RESIDUE_MASS = 110.0
WATER = 18.010565


def mw_for_conversion(seq):
    """分子量（供 µM→µg/ml 換算），回傳 (mw, has_unknown_residue)。

    與 peptide_props.compute 的差別：未知殘基以平均殘基質量計，
    避免 'XFXXXX' 被算成 147 Da 而讓莫耳濃度換算嚴重低估。
    """
    letters = [c for c in (seq or '').replace('|', '').upper() if 'A' <= c <= 'Z']
    if not letters:
        return None, False
    unknown = any(c not in STD_AA for c in letters)
    if not unknown:
        import peptide_props
        return peptide_props.compute(''.join(letters)).get('molecular_weight'), False
    from peptide_props import _MONO_MASS
    total = sum(_MONO_MASS.get(c, UNKNOWN_RESIDUE_MASS) for c in letters)
    return round(total - (len(letters) - 1) * WATER, 2), True



def hc50_indicator(indicator):
    """是否為「50% 溶血」測定（HC50 代理）。大小寫不敏感、必須在字串開頭。"""
    return bool(_HC50_RE.match((indicator or '').strip()))


def is_hc50(ind_family, indicator):
    return ind_family == 'HC50' or (ind_family == 'Hemolysis'
                                    and hc50_indicator(indicator))


def normalize_unit(v, unit, mw=None):
    """純數值換算。回傳 (µg/ml 或 None, note)。不處理 0/負值。"""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None, None
    u = (unit or '').strip()
    lu = u.lower().replace('µ', 'u')
    if lu in ('u/ml', 'ug/ml'):
        return v, None
    if u == 'mg/L':
        return v, None
    if u in ('mg/ml',):
        return v * 1000.0, None
    if lu in ('ug/l',):
        return v / 1000.0, None
    lu_m = u.replace('µ', 'u')
    if lu_m in MOLAR_FACTOR:
        if not mw:
            return None, 'no_mw'
        return v * MOLAR_FACTOR[lu_m] * float(mw) * 1000.0, None
    # 單位未知：數值合理時暫存原值
    if v < 1000:
        return v, 'unit_unknown'
    return None, 'unit_unknown'


def value_rows(value_num, value_max, unit, mw=None):
    """回傳 (ugml, note, invalid_reason)。

    value_num 是主值（區間時為下界）；value_max 為區間上界（可為 None）。
    """
    f = None
    try:
        f = float(value_num)
    except (TypeError, ValueError):
        f = None
    mx = None
    try:
        mx = float(value_max) if value_max not in (None, '') else None
    except (TypeError, ValueError):
        mx = None

    if f is None:
        if mx is not None and mx > 0:
            v, note = normalize_unit(mx, unit, mw)
            return (v, 'upper_only' if note is None else note,
                    None if v else 'unconvertible')
        return None, None, 'no_value'

    if f > 0:
        v, note = normalize_unit(f, unit, mw)
        return (v, note, None if v else 'unconvertible')

    # 主值為 0／負值：區間上界有效時取上界
    if mx is not None and mx > 0:
        v, note = normalize_unit(mx, unit, mw)
        return (v, 'range_lower_zero' if note is None else note,
                None if v else 'unconvertible')
    return None, None, 'zero'


def to_ugml(value_num, unit, mw=None):
    """相容舊介面：只換算、不判斷有效性（0 仍回 None）。"""
    v, _note, _bad = value_rows(value_num, None, unit, mw)
    return v
