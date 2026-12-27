import { readFileSync } from "node:fs";
import path from "node:path";
import * as dotenv from "dotenv";
import { reactRouter } from "@react-router/dev/vite";
import { defineConfig } from "vite";
import type { Plugin } from "vite";
import tsconfigPaths from "vite-tsconfig-paths";

dotenv.config({ path: path.resolve(__dirname, ".env") });

// Expose only vars starting with VITE_
const viteEnv = Object.keys(process.env)
  .filter((k) => k.startsWith("VITE_"))
  .reduce<Record<string, string>>((a, k) => {
    a[k] = process.env[k] ?? "";
    return a;
  }, {});

// The emoji picker loads its data from /emojibase-data on this app (packages/blocks emoji.tsx), never from a CDN.
const emojibaseDir = path.resolve(__dirname, "node_modules/emojibase-data");
const emojibaseFiles = ["en/data.json", "en/messages.json"];
function emojibaseData(): Plugin {
  return {
    name: "hercules-emojibase-data",
    configureServer(server) {
      server.middlewares.use("/emojibase-data", (req, res, next) => {
        const file = req.url?.split("?")[0].slice(1) ?? "";
        if (!emojibaseFiles.includes(file)) return next();
        res.setHeader("Content-Type", "application/json");
        res.end(readFileSync(path.join(emojibaseDir, file)));
      });
    },
    generateBundle() {
      if (this.environment.name !== "client") return;
      for (const file of [...emojibaseFiles, "LICENSE"]) {
        this.emitFile({
          type: "asset",
          fileName: `emojibase-data/${file}`,
          source: readFileSync(path.join(emojibaseDir, file)),
        });
      }
    },
  };
}

// Drop Tiptap's remote fallback images and use this app's data for Frimousse's default.
function stripRemoteEmojiUrls(): Plugin {
  return {
    name: "hercules-strip-remote-emoji-urls",
    enforce: "pre",
    transform(code, id) {
      if (id.includes("/@tiptap/extension-emoji/dist/")) {
        return code.replace(/,\s*fallbackImage: "https:\/\/[^"]+"/g, "");
      }
      if (id.includes("/frimousse/dist/")) {
        return code.replace(/`https:\/\/cdn\.jsdelivr\.net\/npm\/emojibase-data@\$\{[^`]*\}`/, '"/emojibase-data"');
      }
    },
  };
}

export default defineConfig(() => ({
  define: {
    "process.env": JSON.stringify(viteEnv),
  },
  build: {
    assetsInlineLimit: 0,
  },
  plugins: [
    reactRouter(),
    emojibaseData(),
    stripRemoteEmojiUrls(),
    tsconfigPaths({ projects: [path.resolve(__dirname, "tsconfig.json")] }),
  ],
  resolve: {
    alias: {
      // Next.js compatibility shims used within web
      "next/link": path.resolve(__dirname, "app/compat/next/link.tsx"),
      "next/navigation": path.resolve(__dirname, "app/compat/next/navigation.ts"),
      "next/script": path.resolve(__dirname, "app/compat/next/script.tsx"),
    },
    dedupe: ["react", "react-dom"],
  },
  server: {
    host: "127.0.0.1",
  },
  // No SSR-specific overrides needed; alias resolves to ESM build
}));
