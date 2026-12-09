/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** "1" serves fixture JSON from src/mocks instead of calling the backend. */
  readonly VITE_MOCK?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
