"""Baza postów FB zbudowana z plików CSV w folderze dane/ (np. w repozytorium GitHub)."""
from __future__ import annotations

import glob
import hashlib
import os
from datetime import datetime

import pandas as pd

import matcher as m

KLUCZ = "Identyfikator posta"
FOLDER = os.environ.get("BAZA_FOLDER", "dane")


# ---------- pomocnicze ----------

def _ujednolic(df: pd.DataFrame) -> pd.DataFrame:
    """Wszystko jako tekst (brak problemów z typami), braki = NaN."""
    df = df.copy()
    df = df.astype(str).where(df.notna())
    if KLUCZ not in df.columns:           # awaryjnie klucz z linku
        df[KLUCZ] = df["Link bezpośredni"]
    return df.dropna(subset=[KLUCZ])


def daty(df: pd.DataFrame) -> pd.Series:
    """Daty publikacji (format Mety: mm/dd/rrrr gg:mm)."""
    if "Czas publikacji" not in df.columns:
        return pd.Series(pd.NaT, index=df.index)
    return pd.to_datetime(df["Czas publikacji"], format="%m/%d/%Y %H:%M", errors="coerce")


def polacz(baza, nowy: pd.DataFrame, zrodlo: str) -> pd.DataFrame:
    """Dokłada nowy eksport do bazy. Duplikaty (po ID posta): wygrywa nowszy import."""
    nowy = _ujednolic(nowy)
    nowy["_zrodlo"] = zrodlo
    nowy["_wczytano"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    if baza is None:
        return nowy.drop_duplicates(KLUCZ, keep="last").reset_index(drop=True)
    wszystko = pd.concat([baza, nowy], ignore_index=True)    # suma kolumn
    return wszystko.drop_duplicates(KLUCZ, keep="last").reset_index(drop=True)


# ---------- odczyt bazy z folderu ----------

def _pliki() -> list:
    return sorted(glob.glob(os.path.join(FOLDER, "*.csv")))


def wczytaj_baze() -> pd.DataFrame | None:
    """Łączy wszystkie CSV z folderu (starsze najpierw, nowsze nadpisują duplikaty)."""
    wczytane = []
    for sciezka in _pliki():
        with open(sciezka, "rb") as f:
            df = m.wczytaj_csv_bytes(f.read())
        d = daty(df).dropna()
        wczytane.append((d.max() if len(d) else pd.Timestamp.min,
                         os.path.basename(sciezka), df))
    if not wczytane:
        return None
    baza = None
    for _, nazwa, df in sorted(wczytane, key=lambda x: x[0]):
        baza = polacz(baza, df, nazwa)
    return baza


def wersja() -> str:
    """Do kluczy cache: zmienia się, gdy zmieni się lista lub rozmiar plików CSV."""
    opis = "|".join(f"{p}:{os.path.getsize(p)}" for p in _pliki())
    return hashlib.md5(opis.encode()).hexdigest()
