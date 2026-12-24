/** Written by scripts/build-demo.ts. */
declare module 'virtual:demo' {
  export const kit: import('./engine').Kit
  export const answers: Record<string, unknown> // "GET /api/meta " -> what the engine answered
}
