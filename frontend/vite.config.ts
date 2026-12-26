import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import warhammerHost from "./warhammerHost.mjs";

export default defineConfig({
  plugins: [react(), warhammerHost],
  server: {
    port: 5173,
    fs: {
      allow: [".."],
      deny: ["**/.env", "**/.env.*", "**/*.{crt,pem}", "**/.git/**", "**/.models/**", "**/.venv/**"],
    },
  },
});
