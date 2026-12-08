// The generated workflow JSON files are typed in model.ts; this lets TypeScript import them
// without turning on resolveJsonModule for the whole app.
declare module '*.gen.json' {
  const value: unknown
  export default value
}
