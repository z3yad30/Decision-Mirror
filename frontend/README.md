# Decision Mirror frontend

## Run against the real API

1. From the repository root, install the backend (see the root README), then start it:

   ```powershell
   uvicorn decision_mirror.app.api:app --reload
   ```

2. In `frontend/`:

   ```powershell
   npm install
   npm run dev
   ```

The app calls `http://localhost:8000`. To use another address, set `VITE_API_BASE_URL` in `frontend/.env.local`.

## Run on mock data

Set both values in `frontend/.env.local`:

```
VITE_USE_MOCKS=true
VITE_API_BASE_URL=/api
```

## Types

After updating the backend OpenAPI export, run `npm run generate:api`.
