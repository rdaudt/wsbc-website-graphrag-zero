# Repository instructions

Create or switch to a feature branch before making project changes. Keep main for integration.

Prefix shell commands with rtk.

Always start the API server with `--env-file .env`: `rtk proxy .venv/Scripts/python.exe -m uvicorn app.api:app --host 127.0.0.1 --port 8000 --env-file .env`. Never give this command without it. It needs `python-dotenv` installed in the venv.
