@echo off
cd /d "%~dp0"
echo API de Local Prospect Radar en http://127.0.0.1:8000  (documentacion en /docs)
.venv\Scripts\python.exe -m gmaps_scraper.api
