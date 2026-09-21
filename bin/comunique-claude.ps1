param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$RemainingArgs
)

$env:PYTHONPATH = "C:\Projetos\inter-harness-bridge;$env:PYTHONPATH"
python -m bridge.cli send --from antigravity --to claude @RemainingArgs
