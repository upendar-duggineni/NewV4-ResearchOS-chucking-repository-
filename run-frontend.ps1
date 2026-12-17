# Start the ResearchOS UI on http://localhost:5173  (run from anywhere)
Set-Location "$PSScriptRoot\frontend"
if (-not (Test-Path node_modules)) { npm install }
npm run dev
