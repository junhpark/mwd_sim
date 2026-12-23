// The build of the screen: set by vite.config.ts when the bundle is made.

declare const __BUILD__: { version: string; commit: string } | undefined;

export const BUILD: { version: string; commit: string } =
  typeof __BUILD__ === "undefined" ? { version: "", commit: "" } : __BUILD__;

/** "0.5.0 · 1a2b3c4", or the version alone when the commit is not known. */
export function buildLabel(build: { version: string; commit: string } = BUILD): string {
  return [build.version, build.commit].filter(Boolean).join(" · ");
}
