@echo off
rem Local trial without GitHub: collect, then serve data\ for Power BI Desktop.
rem In Power BI set the parameter DataRoot to http://localhost:8000/
cd /d "%~dp0.."
pip install -r collector\requirements.txt
python collector\run.py --data data
python -m http.server 8000 --bind 127.0.0.1 --directory data
