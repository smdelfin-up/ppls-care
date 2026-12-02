/**
 * Central frontend configuration (P-6.1).
 *
 * `VITE_API_BASE_URL` is the single API entry point — the Azure API
 * Management gateway in production, a local service for development. It is
 * read from the Vite env at build time (see `.env.example`).
 */
export const API_BASE_URL: string =
  import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000';
