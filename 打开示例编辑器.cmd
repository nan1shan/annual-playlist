@echo off
chcp 65001 >nul
call "%~dp0run.cmd" editor --root 示例项目 --offline
