# Decision Mirror frontend

Install dependencies and start the Vite development server:

```powershell
npm install
npm run dev
```

In development, MSW serves the fixed API fixtures when `VITE_API_BASE_URL` is
unset (the default base URL is `/api`). Set `VITE_API_BASE_URL` to the real API
base URL to turn the mock off; no client code changes are needed.

Regenerate the API types after updating the backend OpenAPI export:

```powershell
npm run generate:api
```
