import { defineConfig } from "vitest/config";

export default defineConfig({
  // One React, the page's own, even when sdk-ui is this branch's local build
  // with its own copy beside it (as CI tests it).
  resolve: {
    dedupe: ["react", "react-dom", "lucide-react", "react-remove-scroll"],
  },
  test: {
    environment: "jsdom",
    globals: true,
    include: ["tests/**/*.test.tsx", "tests/**/*.test.ts"],
    server: { deps: { inline: [/@shipvoice\/sdk-ui/, /radix-ui/] } },
  },
});
