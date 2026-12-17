# Start the ResearchOS API on http://localhost:8000  (run from anywhere)
Set-Location "$PSScriptRoot\backend"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
