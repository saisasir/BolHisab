# BolHisab — Voice-first business ledger

A working prototype for small Indian shopkeepers. Speak a transaction, review the interpretation, confirm it, and update a local customer ledger.

## Run with Docker

```bash
docker compose up --build
```

Open http://localhost:3000

- Frontend: port 3000
- API: port 8000
- SQLite database persists in the `bolhisab_data` Docker volume.
- No API keys are required.

## Voice support

The prototype uses the browser's Web Speech API:
- Speech recognition requires a compatible browser and may require an internet connection.
- English is the primary tested demo language.
- If speech recognition is unavailable, use the text command box to exercise the same transaction flow.
- Speech output uses the browser's built-in speech synthesis.

## Supported example commands

- `Ramesh credit 500`
- `Add 500 udhaar to Ramesh`
- `Ramesh paid 300`
- `Record 250 expense for vegetables`
- `What is Ramesh's balance?`
- `Give me today's summary`

All financial changes require confirmation before saving.

## API

- `GET /api/dashboard`
- `GET /api/customers`
- `GET /api/transactions`
- `POST /api/interpret`
- `POST /api/transactions`
- `GET /api/summary`
- `GET /health`

## Prototype limitations

This is a hackathon prototype, not accounting or tax software. It uses deterministic local command parsing and sample seed data. Verify every transaction before saving. Do not use it as the sole record of a real business.
