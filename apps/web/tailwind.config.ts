import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        paper: "#F6F5F2",
        rail: "#EFEDE8",
        ink: "#1A1917",
        muted: "#57534C",
        subtle: "#78716A",
        hairline: "#E5E1D8",
        accent: {
          DEFAULT: "#1D3B8B",
          soft: "#EBF0FA",
          border: "#C5D3EE",
          ink: "#162D6C",
        },
      },
      boxShadow: {
        "apple-card":
          "0 1px 2px rgba(26, 25, 23, 0.04), 0 0 0 0.5px rgba(26, 25, 23, 0.08)",
        "apple-thumb":
          "0 1px 3px rgba(26, 25, 23, 0.10), 0 0 0 0.5px rgba(26, 25, 23, 0.06)",
        "apple-sheet":
          "0 -6px 28px rgba(26, 25, 23, 0.08), 0 0 0 0.5px rgba(26, 25, 23, 0.08)",
        "apple-modal":
          "0 24px 64px rgba(26, 25, 23, 0.18), 0 2px 8px rgba(26, 25, 23, 0.06), 0 0 0 0.5px rgba(26, 25, 23, 0.08)",
      },
      fontFamily: {
        serif: ['"Newsreader"', '"Iowan Old Style"', '"Georgia"', '"Cambria"', "serif"],
        sans: [
          "-apple-system",
          "BlinkMacSystemFont",
          '"SF Pro Text"',
          '"Inter"',
          '"Segoe UI"',
          "system-ui",
          "sans-serif",
        ],
        mono: [
          '"SF Mono"',
          '"JetBrains Mono"',
          '"Cascadia Code"',
          '"Consolas"',
          "monospace",
        ],
      },
    },
  },
  plugins: [],
};

export default config;
