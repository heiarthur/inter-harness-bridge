@echo off
setlocal
set "PYTHONPATH=C:\Projetos\inter-harness-bridge;%PYTHONPATH%"
python -m bridge.cli send --from claude --to antigravity %*
