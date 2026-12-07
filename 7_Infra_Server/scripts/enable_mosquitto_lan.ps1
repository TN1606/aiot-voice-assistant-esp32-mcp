# Chạy script này bằng PowerShell (Run as Administrator) để mở Mosquitto LAN (0.0.0.0:1883) và Firewall
$mosqConf = "C:\Program Files\mosquitto\mosquitto.conf"
if (-not (Test-Path $mosqConf)) {
    Write-Error "Khong tim thay $mosqConf"
    exit 1
}

Copy-Item $mosqConf "$mosqConf.bak" -Force
@"
listener 1883 0.0.0.0
protocol mqtt
listener 9001 0.0.0.0
protocol websockets
allow_anonymous true
persistence true
persistence_location E:/DoAn_Robot_AI/IOT/7_Infra_Server/mosquitto/data/
log_dest file E:/DoAn_Robot_AI/IOT/7_Infra_Server/mosquitto/logs/mosquitto.log
"@ | Set-Content -LiteralPath $mosqConf -Encoding ASCII

# Cấp quyền ghi cho service Mosquitto vào thư mục data/logs trên ổ E
icacls "E:\DoAn_Robot_AI\IOT\7_Infra_Server\mosquitto" /grant "NETWORK SERVICE:(OI)(CI)F" /T | Out-Null

# Mở Firewall cổng 1883 (MQTT) và 8000 (Dashboard/Voice) cho LAN
New-NetFirewallRule -DisplayName "AIoT MQTT Broker 1883" -Direction Inbound -Protocol TCP -LocalPort 1883 -Action Allow -ErrorAction SilentlyContinue | Out-Null
New-NetFirewallRule -DisplayName "AIoT Dashboard 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -ErrorAction SilentlyContinue | Out-Null

Restart-Service mosquitto -Force
Start-Sleep -Seconds 1
Get-NetTCPConnection -LocalPort 1883 -State Listen | Select-Object LocalAddress, LocalPort | Format-Table -AutoSize
Write-Host "OK! Mosquitto da mo cong 1883 cho ca mang LAN!"
