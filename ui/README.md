# ui

The React + TypeScript (Vite) presentation layer. It calls the FastAPI backend in
`src/ug_agent_kill_switch/api/` and holds no business rules.

```bash
npm ci && npm run build   # writes ui/dist, which FastAPI serves at /
npm run dev               # hot reload on :5173, proxying /api to a backend on :8000
```
