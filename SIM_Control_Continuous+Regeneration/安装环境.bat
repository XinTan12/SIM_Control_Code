@echo off
chcp 65001 >nul
echo ========================================
echo   SIM硬件同步控制系统 - 环境安装
echo ========================================
echo.

REM 检查Python是否安装
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到Python！
    echo.
    echo 请先安装Python 3.9或更高版本。
    echo 下载地址: https://www.python.org/downloads/
    echo.
    pause
    exit /b 1
)

echo [1/4] 检测到Python版本:
python --version
echo.

REM 创建虚拟环境
if exist "venv" (
    echo [2/4] 虚拟环境已存在，跳过创建
) else (
    echo [2/4] 创建虚拟环境...
    python -m venv venv
    if errorlevel 1 (
        echo [错误] 创建虚拟环境失败！
        pause
        exit /b 1
    )
)
echo.

REM 激活虚拟环境
echo [3/4] 激活虚拟环境...
call venv\Scripts\activate.bat
echo.

REM 升级pip
echo [3.5/4] 升级pip...
python -m pip install --upgrade pip
echo.

REM 安装依赖
echo [4/4] 安装Python依赖包...
pip install -r requirements.txt
if errorlevel 1 (
    echo [错误] 依赖包安装失败！
    pause
    exit /b 1
)
echo.

echo ========================================
echo   安装完成！
echo ========================================
echo.
echo 下一步：
echo   1. 安装NI-DAQmx驱动（如果尚未安装）
echo      运行: python -m nidaqmx installdriver
echo.
echo   2. 运行测试程序
echo      双击: 启动_配置示例.bat
echo.
echo   3. 查看文档
echo      阅读: 快速开始指南.md
echo.
pause
