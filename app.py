import os
from dataclasses import asdict

import pandas as pd
import streamlit as st

import artykuly as art
import baza as b
import matcher as m

st.set_page_config(page_title="Dopasowanie postów FB do artykułów",
                   page_icon="🔗", layout="wide")


# ---------- dostęp (logowanie przez Google) ----------

def _secret(nazwa, domyslnie=None):
    try:
        return st.secrets[nazwa]
    except Exception:
        return domyslnie


def _lokalnie() -> bool:
    return os.environ.get("ALLOW_NO_LOGIN") == "1"


def wymagaj_logowania():
    # tylko do pracy lokalnej: ALLOW_NO_LOGIN=1 streamlit run app.py
    if _lokalnie():
        return

    if _secret("auth") is None:
        st.error("Brak sekcji `[auth]` w Secrets. Uzupełnij konfigurację logowania Google.")
        st.stop()

    if not st.user.is_logged_in:
        st.title("🔗 Dopasowanie postów z Facebooka do artykułów")
        st.write("Zaloguj się kontem Google, aby korzystać z aplikacji.")
        st.button("Zaloguj przez Google", on_click=st.login, type="primary")
        st.stop()

    dozwolone = [str(e).lower() for e in (_secret("ALLOWED_EMAILS", []) or [])]
    email = str(st.user.get("email") or "").lower()
    zweryfikowany = bool(st.user.get("email_verified"))

    if not dozwolone or email not in dozwolone or not zweryfikowany:
        st.error(f"Brak dostępu dla konta: {email or 'nieznane'}")
        st.button("Wyloguj", on_click=st.logout)
        st.stop()

    with st.sidebar:
        st.caption(f"Zalogowano: {email}")
        st.button("Wyloguj", on_click=st.logout)


def czy_admin() -> bool:
    """Kto może zasilać bazę: ADMIN_EMAILS w Secrets (lokalnie zawsze tak)."""
    if _lokalnie():
        return True
    adm = [str(e).lower() for e in (_secret("ADMIN_EMAILS", []) or [])]
    return str(st.user.get("email") or "").lower() in adm


# ---------- cache ----------

@st.cache_data(show_spinner="Wczytywanie bazy postów…", max_entries=2)
def baza_cached(wersja: float):
    return b.wczytaj_baze()


@st.cache_data(show_spinner="Budowanie indeksu postów…", max_entries=2)
def indeks_cached(wersja: float):
    return m.przygotuj_indeks(baza_cached(wersja))


@st.cache_data(show_spinner="Pobieranie artykułów…", ttl=600, max_entries=10)
def pobierz_cached(urls: tuple, selektor: str, max_akapitow: int):
    return art.pobierz_artykuly(list(urls), selektor, max_akapitow)


def tabela_pobranych(pobrane: dict) -> pd.DataFrame:
    wiersze = []
    for u, d in pobrane.items():
        status = d["blad"] or ("OK" if d["lead"] else "brak leadu (tylko tytuł/opis)")
        wiersze.append({"artykul": u, "status": status, "tytuł SEO": d["tytul_seo"],
                        "H1": d["h1"], "lead": d["lead"][:250]})
    return pd.DataFrame(wiersze)


# ---------- panel bazy postów ----------

def panel_bazy(df, wersja):
    with st.expander("📦 Baza postów FB", expanded=df is None):
        if df is None:
            st.warning("Baza jest pusta. Wgraj pierwszy eksport CSV z Mety.")
        else:
            d = b.daty(df).dropna()
            zakres = f", publikacje: {d.min():%d.%m.%Y} – {d.max():%d.%m.%Y}" if len(d) else ""
            st.write(f"Postów w bazie: **{len(df)}**{zakres}")

        if not czy_admin():
            if df is None:
                st.info("Poproś administratora o wgranie bazy.")
            return

        pliki = st.file_uploader("Dodaj eksporty z Meta (CSV, można kilka naraz)",
                                 type=["csv"], accept_multiple_files=True, key="import_csv")
        nowe = []
        for p in pliki or []:
            try:
                nowe.append((p.name, m.wczytaj_csv_bytes(p.getvalue())))
            except ValueError as e:
                st.error(f"{p.name}: {e}")

        symulowana = df
        for nazwa, ndf in sorted(nowe, key=lambda x: b.daty(x[1]).max()
                                 if b.daty(x[1]).notna().any() else pd.Timestamp.min):
            pod = b.podglad_importu(symulowana, ndf)
            st.caption(f"**{nazwa}**: {pod['wierszy']} wierszy → "
                       f"nowych {pod['nowe']}, aktualizacji {pod['aktualizacje']}")
            if pod["luka"]:
                st.warning(f"Luka w danych: brak postów od {pod['luka'][0]:%d.%m.%Y} "
                           f"do {pod['luka'][1]:%d.%m.%Y}.")
            symulowana = b.polacz(symulowana, ndf, nazwa)

        if nowe and st.button("Dodaj do bazy", type="primary"):
            b.zapisz_baze(symulowana)
            st.cache_data.clear()
            st.success("Baza zaktualizowana.")
            st.rerun()


# ---------- UI ----------

wymagaj_logowania()
st.title("🔗 Dopasowanie postów z Facebooka do artykułów")
st.caption("Baza postów jest przechowywana na serwerze; pliki z linkami przetwarzane są w pamięci.")

wersja = b.wersja()
baza_df = baza_cached(wersja)
panel_bazy(baza_df, wersja)

with st.sidebar:
    st.header("Ustawienia dopasowania")
    min_trafien = st.slider("Minimum wspólnych słów", 1, 5, 2)
    min_wynik = st.slider("Minimalny wynik", 0.05, 1.0, 0.30, 0.05)
    min_wynik_2 = st.slider("Wynik wymagany przy 2 trafieniach", 0.05, 1.0, 0.45, 0.05)
    min_przewaga = st.slider("Minimalna przewaga nad drugim (1.0 = wyłączone)", 1.0, 2.0, 1.2, 0.05)
    potega_idf = st.slider("Waga słów rzadkich (potęga IDF)", 1.0, 3.0, 2.0, 0.5)
    dlugosc_klucza = st.slider("Długość klucza słowa (krótszy = lepiej łapie odmiany)", 4, 7, 6)
    stop_txt = st.text_input("Dodatkowe słowa do pominięcia (po przecinku)", "",
                             help="Małe litery, bez polskich znaków, np.: igus, automatyka")
    dodatkowe_stop = tuple(s.strip().lower() for s in stop_txt.split(",") if s.strip())
    unikalne = st.checkbox("Jedna treść tylko do jednego artykułu", value=True)

    st.header("Leady z artykułów")
    pobierz_leady = st.checkbox(
        "Pobierz leady z artykułów (wolniej)", value=True,
        help="Pobiera tytuł i lead artykułów, które nie zostały znalezione bezpośrednio, "
             "i dodaje ich najrzadsze słowa do dopasowania.")
    selektor = st.text_input("Selektor CSS leadu (opcjonalnie)", "",
                             disabled=not pobierz_leady,
                             help="Domyślnie: pierwszy dłuższy akapit <p> w treści strony. "
                                  "Przykład: article p")
    max_akapitow = st.slider("Liczba akapitów leadu", 1, 3, 3, disabled=not pobierz_leady)
    liczba_kluczy_leadu = st.slider("Słowa z leadu do dopasowania", 0, 15, 8,
                                    disabled=not pobierz_leady)
    waga_leadu = st.slider("Udział leadu w wyniku (0–1)", 0.1, 0.9, 0.4, 0.1,
                           disabled=not pobierz_leady,
                           help="Wynik = (1 - udział) x wynik ze sluga + udział x wynik z leadu.")

    ust = m.Ustawienia(min_trafien, min_wynik, min_wynik_2, min_przewaga,
                       potega_idf, unikalne, 5,
                       dlugosc_klucza=dlugosc_klucza, dodatkowe_stop=dodatkowe_stop,
                       liczba_kluczy_leadu=liczba_kluczy_leadu if pobierz_leady else 0,
                       waga_leadu=waga_leadu)
    leady_ust = (pobierz_leady, selektor.strip(), max_akapitow)

art_file = st.file_uploader("Linki do artykułów (.txt/.csv)", type=["txt", "csv"])

if st.button("Szukaj", type="primary", disabled=not (baza_df is not None and art_file)):
    try:
        df = baza_df
        linki = m.wczytaj_linki_bytes(art_file.getvalue())
        if not linki:
            st.error("W pliku z artykułami nie znaleziono żadnych linków.")
            st.stop()

        wyniki_std = m.szukaj_bezposrednio(df, linki)
        nieznalezione = [w[0] for w in wyniki_std if not w[2]]

        pobrane, teksty_art = {}, None
        if pobierz_leady and nieznalezione:
            do_pobrania = nieznalezione[:art.MAX_LINKOW]
            if len(nieznalezione) > art.MAX_LINKOW:
                st.warning(f"Pobieranie ograniczone do {art.MAX_LINKOW} artykułów.")
            pobrane = pobierz_cached(tuple(do_pobrania), selektor.strip(), max_akapitow)
            teksty_art = {u: d["tekst"] for u, d in pobrane.items() if d["tekst"]}

        ind = indeks_cached(wersja)
        wyniki_dop, szczegoly = m.dopasuj(ind, nieznalezione, ust, teksty_art)
        raport_txt, raport_df = m.zbuduj_raport(wyniki_std, wyniki_dop)
        st.session_state["wynik"] = {
            "ust": asdict(ust), "leady_ust": leady_ust,
            "n_posty": len(ind.teksty),
            "n_pustych": sum(1 for t in ind.teksty.values() if len(t) < 30),
            "wyniki_std": wyniki_std, "wyniki_dop": wyniki_dop,
            "szczegoly": szczegoly, "pobrane": pobrane,
            "raport_txt": raport_txt, "raport_df": raport_df,
            "debug_txt": m.debug_txt(szczegoly, ust, ind, pobrane),
        }
    except ValueError as e:
        st.error(str(e))
        st.stop()

w = st.session_state.get("wynik")
if w:
    if w["ust"] != asdict(ust) or w["leady_ust"] != leady_ust:
        st.warning("Ustawienia zmieniły się od ostatniego wyszukiwania. "
                   "Kliknij „Szukaj\", żeby przeliczyć.")

    art_dop = {a for a, _, _ in w["wyniki_dop"]}
    brak = [x[0] for x in w["wyniki_std"] if not x[2] and x[0] not in art_dop]
    bezposr = sum(1 for x in w["wyniki_std"] if x[2])
    k = st.columns(5)
    k[0].metric("Artykułów", len(w["wyniki_std"]))
    k[1].metric("Bezpośrednio", bezposr)
    k[2].metric("Po słownictwie", len(art_dop))
    k[3].metric("Rekordów (z duplikatami)", len(w["wyniki_dop"]))
    k[4].metric("Bez posta", len(brak))
    st.caption(f"Postów w bazie: {w['n_posty']}, w tym bez tekstu lub krótkich: {w['n_pustych']} "
               "(nie da się ich dopasować po słowach).")

    t1, t2, t3, t4 = st.tabs(["Wyniki", "Bez posta", "Diagnostyka", "Pobierz"])
    with t1:
        st.dataframe(
            w["raport_df"], use_container_width=True, hide_index=True,
            column_config={
                "artykul": st.column_config.LinkColumn("Artykuł"),
                "post_fb": st.column_config.LinkColumn("Post FB"),
                "metoda": "Metoda",
            })
    with t2:
        if brak:
            st.write("\n".join(brak))
        else:
            st.success("Wszystkie artykuły mają przypisany post.")
    with t3:
        if w["pobrane"]:
            with st.expander("Pobrane leady artykułów"):
                st.dataframe(tabela_pobranych(w["pobrane"]), use_container_width=True,
                             hide_index=True)
        if not w["szczegoly"]:
            st.info("Wszystkie artykuły znaleziono bezpośrednio, brak diagnostyki.")
        else:
            wybrany = st.selectbox("Artykuł", list(w["szczegoly"].keys()))
            s = w["szczegoly"][wybrany]
            if s["powod"]:
                st.warning(s["powod"])
            if s["przydzial"]:
                st.success("Przydział: " + " | ".join(s["przydzial"]))
            p = w["pobrane"].get(wybrany) if w["pobrane"] else None
            if p:
                if p["blad"]:
                    st.error(f"Pobieranie nie powiodło się: {p['blad']}")
                else:
                    st.caption(f"Tytuł SEO: {p['tytul_seo']}")
                    st.caption(f"H1: {p['h1']}")
                    st.caption(f"Lead: {p['lead'][:400] or '(nie znaleziono)'}")
            if s["klucze"]:
                st.caption("Klucze: " + ", ".join(
                    f"{kk}{' [lead]' if z == 'lead' else ''} (idf {i}, w {d} postach)"
                    for kk, i, d, z in s["klucze"]))
            if s["kandydaci"]:
                st.dataframe(pd.DataFrame(s["kandydaci"]), use_container_width=True,
                             hide_index=True)
    with t4:
        st.download_button("Raport (.txt)", w["raport_txt"], "wyniki_linkow_fb.txt", "text/plain")
        st.download_button("Wyniki (.csv)",
                           w["raport_df"].to_csv(index=False, sep=";").encode("utf-8-sig"),
                           "wyniki_linkow_fb.csv", "text/csv")
        st.download_button("Diagnostyka (.txt)", w["debug_txt"],
                           "wyniki_linkow_fb_debug.txt", "text/plain")
