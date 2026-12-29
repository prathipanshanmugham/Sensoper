// Build settings on top of create-react-app: the "@/…" import path, React's hook rules, and fewer watched folders.
const path = require("path");
require("dotenv").config();

module.exports = {
  eslint: {
    configure: {
      extends: ["plugin:react-hooks/recommended"],
      rules: { "react-hooks/rules-of-hooks": "error", "react-hooks/exhaustive-deps": "warn" },
    },
  },
  webpack: {
    alias: { "@": path.resolve(__dirname, "src") },
    configure: (config) => ({
      ...config,
      watchOptions: { ...config.watchOptions, ignored: ["**/node_modules/**", "**/.git/**", "**/build/**", "**/dist/**", "**/coverage/**", "**/public/**"] },
    }),
  },
};
