@echo off
rem Fallback: run the collector on this PC and push the data to GitHub.
rem Schedule this file daily with Windows Task Scheduler.
cd /d "%~dp0.."
git pull --rebase
python collector\run.py --data data
git add data
git diff --cached --quiet || git commit -m "data: local update"
git push
python collector\check_status.py
