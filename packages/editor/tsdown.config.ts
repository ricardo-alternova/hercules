import { defineConfig } from "tsdown";

export default defineConfig({
  // constants is its own entry so a toolbar can render without loading the editor (apps/web loads the editor lazily).
  entry: { index: "src/index.ts", lib: "src/lib.ts", server: "src/server.ts", constants: "src/constants/common.ts" },
  format: ["esm"],
  dts: true,
  copy: ["src/styles"],
  exports: {
    customExports: (exports) => ({
      ...exports,
      "./styles.css": "./dist/styles/index.css",
      "./styles": "./dist/styles/index.css",
    }),
  },
  platform: "neutral",
});
