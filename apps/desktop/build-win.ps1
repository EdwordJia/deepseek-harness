# 权聚（ws 分支）Windows 安装包构建脚本
#
# 必须在 Windows x64 机器上运行（仓库打包流程要求 Windows 主机 + powershell）。
# 与官方 DeepSeek Harness 隔离：
#   - 产品名 productName = 权聚   → 安装目录/快捷方式均为「权聚」
#   - appId     = com.quanju.harness → 独立 userData，不共用官方配置
#   - 产物名     = quanju-harness-<ver>-win-x64.exe
#
# 用法（在仓库根目录、PowerShell 中）：
#   .\apps\desktop\build-win.ps1
#
# 环境要求：Node >= 24.9，pnpm；首次会下载 Electron。

$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw '此脚本只能在 Windows 上运行（仓库要求 Windows x64 构建主机）' }
Set-Location (Resolve-Path (Join-Path $PSScriptRoot '..\..'))

# --- 隔离与产物配置 ---
$env:DSH_DESKTOP_APP_ID = 'com.quanju.harness'
$env:DSH_DESKTOP_UNSIGNED = '1'   # 无证书签名的本地安装包；有证书时删掉此行并配置签名
$env:DSH_CLIENT_COMMIT_HASH = '0000000'   # 源码包没有 .git，用占位提交号
if (-not $env:DSH_QUANJU_STOCK_NSIS) { $env:DSH_QUANJU_STOCK_NSIS = '1' }   # 标准安装界面，免装 Visual Studio

# 若仓库根目录放了 qianfan.token，就随安装包分发（首次启动自动安装到 ~/.dsh）
$tokenFile = Join-Path (Resolve-Path (Join-Path $PSScriptRoot '..\..')) 'qianfan.token'
if (Test-Path $tokenFile) {
  $env:DSH_QUANJU_TOKEN_FILE = $tokenFile
  Write-Host "==> 已找到 $tokenFile，将随安装包分发" -ForegroundColor Cyan
}

# 内置 Python 首次构建会下载 embeddable 包并安装 Pillow/requests/openpyxl/PyMuPDF（约几分钟）
# 如需跳过：$env:DSH_QUANJU_SKIP_PYTHON = '1'

Write-Host '==> 安装依赖' -ForegroundColor Cyan
pnpm install
if ($LASTEXITCODE -ne 0) { throw 'pnpm install 失败' }

Write-Host '==> 构建并打包 Windows 安装包（unsigned，内部会自动编译）' -ForegroundColor Cyan
pnpm --filter '@deepseek-ai/dsh-desktop' run package:win:x64:unsigned
if ($LASTEXITCODE -ne 0) { throw '打包失败' }

Write-Host '完成。安装包在 apps\desktop\.desktop-build\targets\win-x64\unsigned-artifacts\，名称以 quanju-harness- 开头。' -ForegroundColor Green