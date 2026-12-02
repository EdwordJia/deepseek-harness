@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"

set "NODE_VERSION=24.9.0"
set "NODE_DIR=%~dp0.tools\node-v%NODE_VERSION%-win-x64"
set "NODE_EXE=%NODE_DIR%\node.exe"
set "PNPM_DIR=%~dp0.tools\pnpm"

echo ========================================
echo   权聚 Harness - Windows 安装包构建
echo   独立 appId，绝不覆盖官方 DeepSeek Harness
echo   缺少 Node/pnpm 会自动下载，无需手动安装
echo   安装界面：标准（不需要 Visual Studio）
echo ========================================
echo.

rem ---------- Node.js：系统有 24.9+ 就用，没有就下载便携版 ----------
set "NODE_OK=0"
where node >nul 2>nul
if not errorlevel 1 (
  node -e "const [a,b]=process.versions.node.split('.').map(Number);process.exit(a>24||(a===24&&b>=9)?0:1)" >nul 2>nul
  if not errorlevel 1 set "NODE_OK=1"
)

if "%NODE_OK%"=="0" (
  if not exist "%NODE_EXE%" (
    echo [准备] 未检测到可用的 Node.js，正在自动下载便携版，约 36MB ...
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0apps\desktop\scripts\bootstrap-node.ps1" -Tools "%~dp0.tools" -Version "%NODE_VERSION%"
    if errorlevel 1 goto fail
  )
  set "PATH=%NODE_DIR%;%PATH%"
  "%NODE_EXE%" -e "const [a,b]=process.versions.node.split('.').map(Number);process.exit(a>24||(a===24&&b>=9)?0:1)" >nul 2>nul
  if errorlevel 1 (
    echo [失败] 便携版 Node.js 不可用：%NODE_EXE%
    goto fail
  )
)
for /f "delims=" %%v in ('node -v') do echo Node 版本: %%v

rem ---------- pnpm：系统有就用，没有就装到仓库内 .tools，不污染全局 ----------
set "PNPM_OK=0"
where pnpm >nul 2>nul
if not errorlevel 1 set "PNPM_OK=1"

if "%PNPM_OK%"=="0" (
  if not exist "%PNPM_DIR%\pnpm.cmd" (
    echo [准备] 正在自动安装 pnpm ...
    call npm install -g pnpm@11.28.5 --prefix "%PNPM_DIR%" --no-fund --no-audit
    if errorlevel 1 goto fail
  )
  set "PATH=%PNPM_DIR%;%PATH%"
  where pnpm >nul 2>nul
  if errorlevel 1 (
    echo [失败] pnpm 安装后仍找不到：%PNPM_DIR%\pnpm.cmd
    goto fail
  )
)

set DSH_DESKTOP_APP_ID=com.quanju.harness
set DSH_DESKTOP_UNSIGNED=1
rem 源码包没有 .git：给客户端构建一个占位提交号，避免要求安装 Git
set "DSH_CLIENT_COMMIT_HASH=0000000"
rem 默认使用标准安装界面，不依赖 Visual Studio；有 VS 且要品牌安装界面时先设 DSH_QUANJU_STOCK_NSIS=0
if not defined DSH_QUANJU_STOCK_NSIS set "DSH_QUANJU_STOCK_NSIS=1"

rem 若仓库根目录放了 qianfan.token，就随安装包分发（首次启动自动安装）
if exist "%~dp0qianfan.token" set DSH_QUANJU_TOKEN_FILE=%~dp0qianfan.token

echo.
echo [1/2] 安装依赖 ...
call pnpm install
if errorlevel 1 goto fail

echo.
echo [2/2] 构建并打包（打包流程内部会自动编译，首次下载较多，耐心等）...
call pnpm --filter "@deepseek-ai/dsh-desktop" run package:win:x64:unsigned
if errorlevel 1 goto fail

echo.
echo ========================================
echo 完成！安装包在：
echo   apps\desktop\.desktop-build\targets\win-x64\unsigned-artifacts\
echo 文件名以 quanju-harness- 开头、以 .exe 结尾。
echo 双击安装即可（未签名，Windows 提示"未知发布者"选"仍要运行"）。
echo ========================================
pause
exit /b 0

:fail
echo.
echo 构建失败，请把上面的报错发出来。
echo 如果窗口一闪而过看不到报错，请打开 PowerShell，执行：
echo   cd /d "%~dp0"
echo   cmd /k build-win.bat
pause
exit /b 1