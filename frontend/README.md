# Decision Mirror frontend

Install dependencies, then start the API in another terminal (see the root
README) and run the dev server:

```bat
npm install
npm run dev
```

The app talks to the real API at `http://127.0.0.1:8000` by default. Point it
somewhere else with `VITE_API_BASE_URL`:

```bat
set VITE_API_BASE_URL=http://127.0.0.1:8000
npm run dev
```

There is no silent mock. If the API cannot be reached the app shows a banner
saying so. To work on the UI without a backend, ask for fixtures explicitly;
the banner then says every value is made up:

```bat
set VITE_USE_MOCK=true
npm run dev
```

Regenerate the API types after updating the backend OpenAPI export:

```bat
npm run generate:api
```

Type check and build:

```bat
npm run build
```
