# 权聚构建辅助：自动下载便携版 Node.js（Windows x64），不写注册表、不需要管理员。
# 用法：powershell -NoProfile -ExecutionPolicy Bypass -File bootstrap-node.ps1 -Tools <目录> [-Version 24.9.0]
param(
  [Parameter(Mandatory = $true)][string]$Tools,
  [string]$Version = '24.9.0'
)

$ErrorActionPreference = 'Stop'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { }

$zipName = "node-v$Version-win-x64.zip"
$nodeDir = Join-Path $Tools "node-v$Version-win-x64"
$nodeExe = Join-Path $nodeDir 'node.exe'
if (Test-Path $nodeExe) {
  Write-Host "已存在 Node.js: $nodeDir"
  exit 0
}

New-Item -ItemType Directory -Force -Path $Tools | Out-Null
$zipPath = Join-Path $Tools $zipName
$urls = @(
  "https://registry.npmmirror.com/-/binary/node/v$Version/$zipName",
  "https://nodejs.org/dist/v$Version/$zipName"
)

$downloaded = $false
foreach ($url in $urls) {
  try {
    Write-Host "下载 Node.js: $url"
    Invoke-WebRequest -Uri $url -OutFile $zipPath -UseBasicParsing
    $downloaded = $true
    break
  } catch {
    Write-Host "下载失败，换下一个源：$($_.Exception.Message)"
  }
}
if (-not $downloaded) { throw 'Node.js 下载失败，请检查网络（或手动安装 Node.js 24.9+）' }

Write-Host '解压 Node.js ...'
Expand-Archive -LiteralPath $zipPath -DestinationPath $Tools -Force
Remove-Item -LiteralPath $zipPath -Force

if (-not (Test-Path $nodeExe)) { throw "Node.js 解压后未找到 node.exe: $nodeExe" }
Write-Host "Node.js 就绪: $nodeDir"