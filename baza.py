"""Trwała baza postów FB: łączenie kolejnych eksportów CSV."""
from __future__ import annotations
import os
from datetime import datetime
import pandas as pd

KLUCZ = "Identyfikator posta"
SCIEZKA = os.environ.get("BAZA_PATH", "data/baza_postow.parquet")


def _ujednolic(df: pd.DataFrame) -> pd.DataFrame:
    """Wszystko jako tekst (bez problemów z typami w parquet), braki = NaN."""
    df = df.copy()
    df = df.astype(str).where(df.notna())
    if KLUCZ not in df.columns:           # awaryjnie klucz z linku
        df[KLUCZ] = df["Link bezpośredni"]
    return df.dropna(subset=[KLUCZ])


def _daty(df: pd.DataFrame) -> pd.Series:
    return pd.to_datetime(df["Czas publikacji"], format="%m/%d/%Y %H:%M", errors="coerce")


# ---- magazyn (do podmiany na S3/Supabase/Postgres) ----
def wczytaj_baze() -> pd.DataFrame | None:
    if not os.path.exists(SCIEZKA):
        return None
    return pd.read_parquet(SCIEZKA).astype(object)

def zapisz_baze(df: pd.DataFrame) -> None:
    os.makedirs(os.path.dirname(SCIEZKA) or ".", exist_ok=True)
    tmp = SCIEZKA + ".tmp"
    df.to_parquet(tmp, index=False)
    os.replace(tmp, SCIEZKA)             # zapis atomowy
# -------------------------------------------------------

def wersja() -> float:
    """Do kluczy cache: zmienia się po każdej modyfikacji bazy."""
    return os.path.getmtime(SCIEZKA) if os.path.exists(SCIEZKA) else 0.0


def podglad_importu(baza, nowy: pd.DataFrame) -> dict:
    nowy = _ujednolic(nowy).drop_duplicates(KLUCZ, keep="last")
    ids = set(baza[KLUCZ]) if baza is not None else set()
    d = _daty(nowy)
    luka = None
    if baza is not None and len(d.dropna()):
        db = _daty(baza).dropna()
        if len(db) and d.min() > db.max():
            luka = (db.max(), d.min())    # nowy plik zaczyna się po końcu bazy
    return {"wierszy": len(nowy),
            "nowe": int((~nowy[KLUCZ].isin(ids)).sum()),
            "aktualizacje": int(nowy[KLUCZ].isin(ids).sum()),
            "od": d.min(), "do": d.max(), "luka": luka}


def polacz(baza, nowy: pd.DataFrame, zrodlo: str) -> pd.DataFrame:
    nowy = _ujednolic(nowy)
    nowy["_zrodlo"] = zrodlo
    nowy["_wczytano"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    if baza is None:
        return nowy.drop_duplicates(KLUCZ, keep="last").reset_index(drop=True)
    wszystko = pd.concat([baza, nowy], ignore_index=True)   # suma kolumn
    return wszystko.drop_duplicates(KLUCZ, keep="last").reset_index(drop=True)