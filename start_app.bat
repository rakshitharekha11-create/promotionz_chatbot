@echo off
cd /d "%~dp0"
py manage.py runserver 127.0.0.1:8000
