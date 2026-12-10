"""
melWeather - Backend Stres Testi (Hafta 11 odevi)

Firebase (Firestore) backend'ine artan sayida eszamanli "kullanici" ile
sadece OKUMA (read) istegi gonderip, sistemin kac kullaniciya kadar
hatasiz/stabil cevap verdigini olcer.

Guvenlik notu: Hicbir sekilde yeni paylasim/post OLUSTURMAZ; gercek
kullanicilarin gordugu paylasim akisini kirletmez. Sadece tek bir test
hesabiyla giris yapip o oturumla okuma istegi tekrarlar.
"""

import json
import os
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

# Firebase web API key: istemci tarafinda zaten acik olan (google-services.json
# icindeki) bir deger, gizli degildir; gercek erisim kontrolu Firestore
# guvenlik kurallariyla yapilir.
API_KEY = "AIzaSyBXAThtBrXCBxRrQZ2Nk4Jr1Ho0OwSXqdk"
PROJECT_ID = "havadurumu-b9b79"

TEST_EMAIL = "stresstest@havadurumu.app"
# Sifreyi koda yazmak yerine ortam degiskeninden okunur (repo'ya sifre commit edilmez).
TEST_PASSWORD = os.environ.get("STRESS_TEST_PASSWORD")
if not TEST_PASSWORD:
    print(
        "HATA: STRESS_TEST_PASSWORD ortam degiskeni ayarli degil.\n"
        "Once ayarlayin, ornek (PowerShell): $env:STRESS_TEST_PASSWORD = 'kendi-sifren'",
        file=sys.stderr,
    )
    sys.exit(1)

FEED_URL = (
    f"https://firestore.googleapis.com/v1/projects/{PROJECT_ID}"
    f"/databases/(default)/documents/posts?pageSize=40"
)

CONCURRENCY_LEVELS = [5, 10, 25, 50, 100, 200, 400]
FAILURE_RATE_THRESHOLD = 0.05  # %5 ustu hata = "dayanamadi" kabul edilir


def get_id_token() -> str:
    """Test hesabiyla oturum acar (yoksa olusturur), kimlik dogrulama token'i doner."""
    signin_url = (
        "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword"
        f"?key={API_KEY}"
    )
    resp = requests.post(
        signin_url,
        json={"email": TEST_EMAIL, "password": TEST_PASSWORD, "returnSecureToken": True},
        timeout=15,
    )
    if resp.status_code == 200:
        return resp.json()["idToken"]

    signup_url = (
        "https://identitytoolkit.googleapis.com/v1/accounts:signUp"
        f"?key={API_KEY}"
    )
    resp = requests.post(
        signup_url,
        json={"email": TEST_EMAIL, "password": TEST_PASSWORD, "returnSecureToken": True},
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()["idToken"]


def make_session(pool_size: int) -> requests.Session:
    """Her eszamanli istege kendi baglantisini verebilecek genislikte bir havuz kurar.

    requests'in varsayilan HTTPAdapter'i yalnizca 10 baglanti tutar; yuksek
    eszamanlilikta bu havuz test sonucunu yanlislikla kisitlayip, hatayi
    backend'e degil scriptin kendisine yazdirir.
    """
    session = requests.Session()
    adapter = requests.adapters.HTTPAdapter(
        pool_connections=pool_size, pool_maxsize=pool_size, max_retries=0
    )
    session.mount("https://", adapter)
    return session


def fetch_feed_once(session: requests.Session, id_token: str) -> tuple[int, float]:
    """Tek bir okuma istegi atar, (http_durum_kodu, gecen_sure_ms) doner."""
    start = time.perf_counter()
    try:
        resp = session.get(
            FEED_URL,
            headers={"Authorization": f"Bearer {id_token}"},
            timeout=30,
        )
        elapsed_ms = (time.perf_counter() - start) * 1000
        return resp.status_code, elapsed_ms
    except requests.RequestException:
        elapsed_ms = (time.perf_counter() - start) * 1000
        return -1, elapsed_ms


def run_level(id_token: str, concurrency: int) -> dict:
    """concurrency kadar istegi ayni anda baslatir, sonuclari ozetler."""
    session = make_session(pool_size=concurrency)
    results = []
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(fetch_feed_once, session, id_token) for _ in range(concurrency)]
        for f in as_completed(futures):
            results.append(f.result())

    codes = [r[0] for r in results]
    latencies = [r[1] for r in results]
    success = sum(1 for c in codes if c == 200)
    fail = concurrency - success
    fail_rate = fail / concurrency

    return {
        "concurrency": concurrency,
        "success": success,
        "fail": fail,
        "fail_rate": fail_rate,
        "avg_ms": statistics.mean(latencies),
        "p95_ms": sorted(latencies)[int(len(latencies) * 0.95) - 1],
        "max_ms": max(latencies),
        "error_codes": sorted(set(c for c in codes if c != 200)),
    }


def main() -> None:
    print("=" * 70)
    print("melWeather Backend Stres Testi - Firestore okuma yuku")
    print("=" * 70)
    print(f"Hedef proje : {PROJECT_ID}")
    print(f"Test tarihi : {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print()

    print("Test hesabiyla giris yapiliyor...")
    id_token = get_id_token()
    print("Giris basarili, token alindi.\n")

    print(f"{'Eszamanli':>10} | {'Basarili':>8} | {'Hatali':>6} | {'Hata%':>6} | "
          f"{'Ort(ms)':>8} | {'p95(ms)':>8} | {'Maks(ms)':>9}")
    print("-" * 70)

    last_good = 0
    breaking_point = None

    for level in CONCURRENCY_LEVELS:
        r = run_level(id_token, level)
        print(
            f"{r['concurrency']:>10} | {r['success']:>8} | {r['fail']:>6} | "
            f"{r['fail_rate'] * 100:>5.1f}% | {r['avg_ms']:>8.0f} | "
            f"{r['p95_ms']:>8.0f} | {r['max_ms']:>9.0f}"
        )
        if r["error_codes"]:
            print(f"             -> hata kodlari: {r['error_codes']}")

        if r["fail_rate"] <= FAILURE_RATE_THRESHOLD:
            last_good = level
        elif breaking_point is None:
            breaking_point = level

    print("-" * 70)
    print()
    print("SONUC")
    print("-" * 70)
    if breaking_point is None:
        print(
            f"Test edilen tum seviyelerde (en yuksek {CONCURRENCY_LEVELS[-1]} "
            f"eszamanli kullanici) hata orani %{FAILURE_RATE_THRESHOLD*100:.0f}'in altinda kaldi."
        )
        print(f"=> Uygulama en az {CONCURRENCY_LEVELS[-1]} eszamanli kullaniciya rahatlikla dayaniyor.")
    else:
        print(f"=> Uygulama {last_good} eszamanli kullaniciya kadar sorunsuz/stabil calisiyor.")
        print(f"=> {breaking_point} eszamanli kullanicida hata orani %{FAILURE_RATE_THRESHOLD*100:.0f}'i asiyor "
              f"(performans/hata artisi burada basliyor).")
    print("=" * 70)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        print(f"HATA: Test calistirilamadi: {exc}", file=sys.stderr)
        sys.exit(1)
