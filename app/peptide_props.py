# -*- coding: utf-8 -*-
"""
peptide_props.py — 胜肽理化性質計算（純標準庫）
------------------------------------------------------------------
僅依賴 Python 標準函式庫，針對正規化序列（A-Z 與 | 多聚體連結符）
計算抗菌胜肽研究常用的理化描述子，供篩選、排序、匯出與展示。

計算範圍：
  * molecular_weight  單同位素分子量（Da；去水縮合）
  * net_charge        pH 7.0 淨電荷
  * isoelectric_point 等電點 pI（二分法）
  * gravy             疏水性（Kyte-Doolittle 平均）
  * boman             Boman index（蛋白質結合潛能，kcal/mol）
  * hydrophobic_moment 疏水力矩（Eisenberg 共識尺度，δ=100°）
  * aromatic_count    芳香族殘基數（F/W/Y）

多聚體（含 |）：分子量／電荷／pI 以整條分子（所有片段串接）計算；
長度以字母數計（不含 |），與 peptides.length 一致。
"""
import math

# 標準 20 種胺基酸（單字母 → 性質）
# MW: 單同位素殘基分子量（Da）
_MONO_MASS = {
    'A': 71.03711, 'R': 156.10111, 'N': 114.04293, 'D': 115.02694,
    'C': 103.00919, 'E': 129.04259, 'Q': 128.05858, 'G': 57.02146,
    'H': 137.05891, 'I': 113.08406, 'L': 113.08406, 'K': 128.09496,
    'M': 131.04049, 'F': 147.06841, 'P': 97.05276, 'S': 87.03203,
    'T': 101.04768, 'W': 186.07931, 'Y': 163.06333, 'V': 99.06841,
}
_WATER = 18.010565

# Kyte-Doolittle 疏水性
_HYDROPHOBICITY = {
    'A': 1.8, 'R': -4.5, 'N': -3.5, 'D': -3.5, 'C': 2.5, 'Q': -3.5,
    'E': -3.5, 'G': -0.4, 'H': -3.2, 'I': 4.5, 'L': 3.8, 'K': -3.9,
    'M': 1.9, 'F': 2.8, 'P': -1.6, 'S': -0.8, 'T': -0.7, 'W': -0.9,
    'Y': -1.3, 'V': 4.2,
}

# Boman index（蛋白質結合潛能，kcal/mol）
_BOMAN = {
    'A': 0.0, 'R': -1.01, 'N': -0.48, 'D': -0.77, 'C': -0.17, 'Q': -0.57,
    'E': -0.70, 'G': 0.0, 'H': -0.17, 'I': 0.83, 'L': 0.83, 'K': -0.72,
    'M': 0.53, 'F': 1.13, 'P': 0.0, 'S': -0.11, 'T': -0.08, 'W': 1.31,
    'Y': 1.18, 'V': 0.86,
}

# Eisenberg 疏水性共識尺度（供疏水力矩）
_EISENBERG = {
    'A': 0.62, 'R': -2.53, 'N': -0.78, 'D': -0.90, 'C': 0.29, 'Q': -0.85,
    'E': -0.74, 'G': 0.48, 'H': -0.40, 'I': 1.38, 'L': 1.06, 'K': -1.50,
    'M': 0.64, 'F': 1.19, 'P': 0.12, 'S': -0.18, 'T': -0.05, 'W': 0.81,
    'Y': 0.26, 'V': 1.08,
}

# pKa：淨電荷與 pI 計算
_NTERM_PKA = 9.69
_CTERM_PKA = 2.34
_PKA_ACID = {'D': 3.86, 'E': 4.25, 'C': 8.33, 'Y': 10.07}   # 酸性（解離帶負電）
_PKA_BASE = {'K': 10.5, 'R': 12.48, 'H': 6.0}                 # 鹼性（質子化帶正電）

_AROMATIC = ('F', 'W', 'Y')


def _letters(seq):
    """只保留標準 20 種胺基酸字母（忽略 | 與其他符號）。"""
    return [c for c in str(seq or '').upper() if c in _MONO_MASS]


def molecular_weight(letters):
    if not letters:
        return None
    mw = sum(_MONO_MASS[c] for c in letters) - (len(letters) - 1) * _WATER
    return round(mw, 2)


def net_charge(letters, ph=7.0):
    """pH 下的淨電荷（含 N 端／C 端）。"""
    if not letters:
        return None
    q = 0.0
    # 酸性基團：去質子化比例（負電）
    q -= 1.0 / (1.0 + 10 ** (_CTERM_PKA - ph))          # C 端
    for c in letters:
        if c in _PKA_ACID:
            q -= 1.0 / (1.0 + 10 ** (_PKA_ACID[c] - ph))
    # 鹼性基團：質子化比例（正電）
    q += 1.0 / (1.0 + 10 ** (ph - _NTERM_PKA))          # N 端
    for c in letters:
        if c in _PKA_BASE:
            q += 1.0 / (1.0 + 10 ** (ph - _PKA_BASE[c]))
    return round(q, 3)


def isoelectric_point(letters):
    """以二分法求淨電荷 = 0 的 pH。"""
    if not letters:
        return None
    lo, hi = 0.0, 14.0
    qlo = net_charge(letters, lo)
    qhi = net_charge(letters, hi)
    if qlo >= 0 >= qhi:
        pass
    elif qhi >= 0 >= qlo:
        lo, hi = hi, lo
    for _ in range(60):
        mid = (lo + hi) / 2.0
        q = net_charge(letters, mid)
        if q > 0:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2.0, 2)


def gravy(letters):
    if not letters:
        return None
    return round(sum(_HYDROPHOBICITY[c] for c in letters) / len(letters), 3)


def boman_index(letters):
    if not letters:
        return None
    return round(sum(_BOMAN[c] for c in letters), 2)


def hydrophobic_moment(letters, angle_deg=100.0):
    if not letters:
        return None
    n = len(letters)
    ang = math.radians(angle_deg)
    hx = hy = 0.0
    for i, c in enumerate(letters):
        h = _EISENBERG[c]
        hx += h * math.cos(i * ang)
        hy += h * math.sin(i * ang)
    return round(math.hypot(hx, hy), 3)


def aromatic_count(letters):
    return sum(1 for c in letters if c in _AROMATIC)


def compute(seq):
    """回傳一條序列的完整理化描述子 dict。"""
    letters = _letters(seq)
    if not letters:
        return {
            'length': 0, 'molecular_weight': None, 'net_charge': None,
            'isoelectric_point': None, 'gravy': None, 'boman': None,
            'hydrophobic_moment': None, 'aromatic_count': 0,
        }
    return {
        'length': len(letters),
        'molecular_weight': molecular_weight(letters),
        'net_charge': net_charge(letters, 7.0),
        'isoelectric_point': isoelectric_point(letters),
        'gravy': gravy(letters),
        'boman': boman_index(letters),
        'hydrophobic_moment': hydrophobic_moment(letters),
        'aromatic_count': aromatic_count(letters),
    }
