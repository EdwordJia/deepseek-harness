@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ========================================
echo   权聚 Harness - Windows 安装包构建
echo   独立 appId，绝不覆盖官方 DeepSeek Harness
echo ========================================
echo.

where node >nul 2>nul
if errorlevel 1 (
  echo [缺少] 未检测到 Node.js。请先安装 Node.js 24.9 或更高版本： https://nodejs.org
  pause
  exit /b 1
)

node -e "const [a,b]=process.versions.node.split('.').map(Number);process.exit(a>24||(a===24&&b>=9)?0:1)"
if errorlevel 1 (
  echo [版本过低] 当前 Node 版本不满足要求，请安装 Node.js 24.9 或更高版本： https://nodejs.org
  node -v
  pause
  exit /b 1
)
for /f "delims=" %%v in ('node -v') do echo Node 版本: %%v

where pnpm >nul 2>nul
if errorlevel 1 (
  echo [安装] 未检测到 pnpm，正在通过 npm 安装 ...
  call npm i -g pnpm
  if errorlevel 1 goto fail
  where pnpm >nul 2>nul
  if errorlevel 1 (
    echo [失败] pnpm 安装后仍找不到。请关闭本窗口重开后再试，或手动执行: npm i -g pnpm
    pause
    exit /b 1
  )
)

set DSH_DESKTOP_APP_ID=com.quanju.harness
set DSH_DESKTOP_UNSIGNED=1

rem 若仓库根目录放了 qianfan.token，就随安装包分发（首次启动自动安装）
if exist "%~dp0qianfan.token" set DSH_QUANJU_TOKEN_FILE=%~dp0qianfan.token

echo.
echo [1/3] 安装依赖 ...
call pnpm install
if errorlevel 1 goto fail

echo.
echo [2/3] 构建 ...
call pnpm run build
if errorlevel 1 goto fail

echo.
echo [3/3] 打包 Windows 安装包 ...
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