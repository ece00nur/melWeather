<#
.SYNOPSIS
melWeather - Backend Stres Testi (Hafta 11 odevi)

Firebase (Firestore) backend'ine artan sayida eszamanli "kullanici" ile
sadece OKUMA (read) istegi gonderip, sistemin kac kullaniciya kadar
hatasiz/stabil cevap verdigini olcer.

Guvenlik notu: Hicbir sekilde yeni paylasim/post OLUSTURMAZ; gercek
kullanicilarin gordugu paylasim akisini kirletmez. Sadece tek bir test
hesabiyla giris yapip o oturumla okuma istegi tekrarlar.
#>

$ErrorActionPreference = "Stop"

# Firebase web API key: istemci tarafinda zaten acik olan (google-services.json
# icindeki) bir deger, gizli degildir; gercek erisim kontrolu Firestore
# guvenlik kurallariyla yapilir.
$ApiKey = "AIzaSyBXAThtBrXCBxRrQZ2Nk4Jr1Ho0OwSXqdk"
$ProjectId = "havadurumu-b9b79"
$TestEmail = "stresstest@havadurumu.app"

# Sifreyi koda yazmak yerine ortam degiskeninden okunur (repo'ya sifre commit edilmez).
$TestPassword = $env:STRESS_TEST_PASSWORD
if ([string]::IsNullOrEmpty($TestPassword)) {
    Write-Error "STRESS_TEST_PASSWORD ortam degiskeni ayarli degil. Once ayarlayin: `$env:STRESS_TEST_PASSWORD = 'kendi-sifren'"
    exit 1
}

$FeedUrl = "https://firestore.googleapis.com/v1/projects/$ProjectId/databases/(default)/documents/posts?pageSize=40"
$SignInUrl = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=$ApiKey"
$SignUpUrl = "https://identitytoolkit.googleapis.com/v1/accounts:signUp?key=$ApiKey"

$ConcurrencyLevels = @(5, 10, 25, 50, 100, 200, 400)
$FailureRateThreshold = 0.05  # %5 ustu hata = "dayanamadi" kabul edilir

function Get-IdToken {
    $body = @{ email = $TestEmail; password = $TestPassword; returnSecureToken = $true } | ConvertTo-Json
    try {
        $resp = Invoke-RestMethod -Uri $SignInUrl -Method Post -Body $body -ContentType "application/json"
        return $resp.idToken
    } catch {
        $resp = Invoke-RestMethod -Uri $SignUpUrl -Method Post -Body $body -ContentType "application/json"
        return $resp.idToken
    }
}

function Invoke-Level {
    param([int]$Concurrency, [string]$Token)

    Add-Type -AssemblyName System.Net.Http

    $handler = New-Object System.Net.Http.HttpClientHandler
    $handler.MaxConnectionsPerServer = $Concurrency
    $client = New-Object System.Net.Http.HttpClient($handler)
    $client.Timeout = [TimeSpan]::FromSeconds(30)
    $client.DefaultRequestHeaders.Authorization = `
        New-Object System.Net.Http.Headers.AuthenticationHeaderValue("Bearer", $Token)

    $tasks = New-Object 'System.Collections.Generic.List[System.Threading.Tasks.Task[System.Net.Http.HttpResponseMessage]]'
    $stopwatch = [System.Diagnostics.Stopwatch]::StartNew()

    for ($i = 0; $i -lt $Concurrency; $i++) {
        $tasks.Add($client.GetAsync($FeedUrl))
    }

    try {
        [System.Threading.Tasks.Task]::WaitAll($tasks.ToArray(), 35000) | Out-Null
    } catch {
        # Bazi task'lar hata ile bitebilir (timeout/baglanti), asagida tek tek kontrol ediyoruz.
    }
    $stopwatch.Stop()

    $statusCodes = @()
    foreach ($t in $tasks) {
        if ($t.Status -eq [System.Threading.Tasks.TaskStatus]::RanToCompletion) {
            $statusCodes += [int]$t.Result.StatusCode
        } else {
            $statusCodes += -1
        }
    }

    $client.Dispose()

    $success = ($statusCodes | Where-Object { $_ -eq 200 }).Count
    $fail = $Concurrency - $success
    $failRate = $fail / $Concurrency
    $errorCodes = ($statusCodes | Where-Object { $_ -ne 200 } | Select-Object -Unique)

    [PSCustomObject]@{
        Concurrency = $Concurrency
        Success     = $success
        Fail        = $fail
        FailRate    = $failRate
        TotalMs     = $stopwatch.Elapsed.TotalMilliseconds
        ErrorCodes  = $errorCodes
    }
}

Write-Output ("=" * 70)
Write-Output "melWeather Backend Stres Testi - Firestore okuma yuku (PowerShell)"
Write-Output ("=" * 70)
Write-Output "Hedef proje : $ProjectId"
Write-Output "Test tarihi : $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
Write-Output ""

Write-Output "Test hesabiyla giris yapiliyor..."
$idToken = Get-IdToken
Write-Output "Giris basarili, token alindi."
Write-Output ""

Write-Output ("{0,10} | {1,8} | {2,6} | {3,6} | {4,10}" -f "Eszamanli", "Basarili", "Hatali", "Hata%", "Sure(ms)")
Write-Output ("-" * 70)

$lastGood = 0
$breakingPoint = $null

foreach ($level in $ConcurrencyLevels) {
    $r = Invoke-Level -Concurrency $level -Token $idToken
    Write-Output ("{0,10} | {1,8} | {2,6} | {3,5:N1}% | {4,10:N0}" -f `
        $r.Concurrency, $r.Success, $r.Fail, ($r.FailRate * 100), $r.TotalMs)
    if ($r.ErrorCodes.Count -gt 0) {
        Write-Output ("             -> hata kodlari: {0}" -f ($r.ErrorCodes -join ", "))
    }

    if ($r.FailRate -le $FailureRateThreshold) {
        $lastGood = $level
    } elseif ($null -eq $breakingPoint) {
        $breakingPoint = $level
    }
}

Write-Output ("-" * 70)
Write-Output ""
Write-Output "SONUC"
Write-Output ("-" * 70)
if ($null -eq $breakingPoint) {
    $maxLevel = $ConcurrencyLevels[-1]
    Write-Output "Test edilen tum seviyelerde (en yuksek $maxLevel eszamanli kullanici) hata orani %$($FailureRateThreshold*100) altinda kaldi."
    Write-Output "=> Uygulama en az $maxLevel eszamanli kullaniciya rahatlikla dayaniyor."
} else {
    Write-Output "=> Uygulama $lastGood eszamanli kullaniciya kadar sorunsuz/stabil calisiyor."
    Write-Output "=> $breakingPoint eszamanli kullanicida hata orani %$($FailureRateThreshold*100)'i asiyor (performans/hata artisi burada basliyor)."
}
Write-Output ("=" * 70)
