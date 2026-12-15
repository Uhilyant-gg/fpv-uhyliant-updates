# Dot-source it (`. tools\qml_data_args.ps1`) to get $qmlArgs: every QML file and the «Що нового» text as PyInstaller
# --add-data arguments (the same list for the release, the first-run test and the startup diagnostics builds).
$qmlArgs = Get-ChildItem src\app\*.qml | Sort-Object Name | ForEach-Object { @('--add-data', "$($_.FullName);.") }
$qmlArgs += @('--add-data', "$((Resolve-Path src\app\changelog.json).Path);.")
