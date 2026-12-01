@echo off
chcp 65001 >nul
cd /d "%~dp0"
set SRC=C:\Users\a1065\.fde\pttr_probe\PttrBridge\bin\Release\PttrBridge.dll
set DST=E:\SteamLibrary\steamapps\common\Paint the Town Red\Mods\PttrBridge.dll
if not exist "%SRC%" (
  echo 找不到编译产物：%SRC%
  pause
  exit /b 1
)
copy /Y "%SRC%" "%DST%"
if errorlevel 1 (
  echo.
  echo 复制失败：游戏正在运行，DLL 被占用。
  echo 请先完全关闭 Paint The Town Red，再双击本脚本。
) else (
  echo.
  echo 部署成功：%DST%
  echo 现在可以启动游戏，MelonLoader 会加载 Mod v0.6。
)
pause
