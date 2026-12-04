@echo off
rem Records the light sensor for one condition. Usage: sense.cmd LABEL [SECONDS] [--port COMn]
uv run --project "%~dp0.." python "%~dp0sense.py" %*
