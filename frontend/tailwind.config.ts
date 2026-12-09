import type { Config } from "tailwindcss";
import animate from "tailwindcss-animate";

/**
 * CaseSaathi design tokens.
 *
 * Colour system (60-30-10):
 *  - 60% neutrals: off-white canvas + cool-gray surfaces and borders
 *  - 30% structure: deep navy / slate for navigation and structural headers
 *  - 10% action: royal blue, reserved for primary actions, plus semantic status colours
 *
 * Colours are CSS variables holding space-separated RGB channels
 * (see globals.css), so Tailwind opacity modifiers work: bg-primary/10.
 */
const withAlpha = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    container: {
      center: true,
      padding: "1.5rem",
      screens: { "2xl": "1440px" },
    },
    extend: {
      colors: {
        // Neutrals (60%)
        canvas: withAlpha("canvas"),
        surface: {
          DEFAULT: withAlpha("surface"),
          muted: withAlpha("surface-muted"),
          sunken: withAlpha("surface-sunken"),
        },
        border: {
          DEFAULT: withAlpha("border"),
          strong: withAlpha("border-strong"),
        },
        fg: {
          DEFAULT: withAlpha("fg"),
          muted: withAlpha("fg-muted"),
          subtle: withAlpha("fg-subtle"),
          faint: withAlpha("fg-faint"),
          inverse: withAlpha("fg-inverse"),
        },
        // Structure (30%)
        navy: {
          DEFAULT: withAlpha("navy"),
          950: withAlpha("navy-950"),
          900: withAlpha("navy"),
          800: withAlpha("navy-800"),
          700: withAlpha("navy-700"),
          600: withAlpha("navy-600"),
          slate: withAlpha("navy-slate"),
        },
        // Action (10%)
        primary: {
          DEFAULT: withAlpha("primary"),
          hover: withAlpha("primary-hover"),
          active: withAlpha("primary-active"),
          soft: withAlpha("primary-soft"),
          border: withAlpha("primary-border"),
          fg: withAlpha("primary-fg"),
        },
        // Semantic status
        success: {
          DEFAULT: withAlpha("success"),
          soft: withAlpha("success-soft"),
          border: withAlpha("success-border"),
        },
        warning: {
          DEFAULT: withAlpha("warning"),
          soft: withAlpha("warning-soft"),
          border: withAlpha("warning-border"),
        },
        danger: {
          DEFAULT: withAlpha("danger"),
          hover: withAlpha("danger-hover"),
          soft: withAlpha("danger-soft"),
          border: withAlpha("danger-border"),
        },
        info: {
          DEFAULT: withAlpha("info"),
          soft: withAlpha("info-soft"),
          border: withAlpha("info-border"),
        },
        violet: {
          DEFAULT: withAlpha("violet"),
          soft: withAlpha("violet-soft"),
          border: withAlpha("violet-border"),
        },
        ring: withAlpha("ring"),
      },
      fontFamily: {
        sans: [
          '"Inter Variable"',
          '"Noto Sans Devanagari Variable"',
          '"Noto Sans Telugu Variable"',
          '"Noto Sans Tamil Variable"',
          '"Noto Sans Kannada Variable"',
          '"Noto Sans Malayalam Variable"',
          '"Noto Sans Gujarati Variable"',
          '"Noto Sans Bengali Variable"',
          '"Noto Sans Gurmukhi Variable"',
          '"Noto Sans Oriya Variable"',
          '"Noto Naskh Arabic Variable"',
          '"Noto Sans Ol Chiki Variable"',
          '"Noto Sans Meetei Mayek Variable"',
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          '"Segoe UI"',
          "sans-serif",
        ],
        mono: ['"JetBrains Mono"', "ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
      },
      fontSize: {
        "2xs": ["0.6875rem", { lineHeight: "1rem" }], // 11px
        xs: ["0.75rem", { lineHeight: "1.125rem" }], // 12px
        sm: ["0.8125rem", { lineHeight: "1.25rem" }], // 13px
        base: ["0.875rem", { lineHeight: "1.375rem" }], // 14px (app body)
        md: ["0.9375rem", { lineHeight: "1.5rem" }], // 15px
        lg: ["1.0625rem", { lineHeight: "1.625rem" }], // 17px
        xl: ["1.25rem", { lineHeight: "1.75rem" }], // 20px
        "2xl": ["1.5rem", { lineHeight: "2rem" }], // 24px
        "3xl": ["1.875rem", { lineHeight: "2.375rem" }], // 30px
      },
      borderRadius: {
        sm: "6px",
        DEFAULT: "8px",
        md: "8px",
        lg: "10px",
        xl: "12px",
        "2xl": "16px",
      },
      boxShadow: {
        xs: "0 1px 1px 0 rgb(15 23 42 / 0.03)",
        sm: "0 1px 2px 0 rgb(15 23 42 / 0.04), 0 1px 3px 0 rgb(15 23 42 / 0.03)",
        md: "0 6px 16px -4px rgb(15 23 42 / 0.08), 0 2px 4px -2px rgb(15 23 42 / 0.04)",
        lg: "0 16px 40px -10px rgb(15 23 42 / 0.16), 0 4px 8px -4px rgb(15 23 42 / 0.05)",
        xl: "0 24px 56px -12px rgb(15 23 42 / 0.24)",
        focus: "0 0 0 3px rgb(var(--ring) / 0.28)",
        "inset-border": "inset 0 0 0 1px rgb(var(--border))",
      },
      spacing: {
        sidebar: "248px",
        "sidebar-collapsed": "64px",
        topbar: "56px",
      },
      maxWidth: {
        content: "1280px",
        prose: "72ch",
      },
      keyframes: {
        "pulse-ring": {
          "0%": { boxShadow: "0 0 0 0 rgb(var(--danger) / 0.45)" },
          "70%": { boxShadow: "0 0 0 8px rgb(var(--danger) / 0)" },
          "100%": { boxShadow: "0 0 0 0 rgb(var(--danger) / 0)" },
        },
        shimmer: {
          "100%": { transform: "translateX(100%)" },
        },
        "level-bar": {
          "0%, 100%": { transform: "scaleY(0.35)" },
          "50%": { transform: "scaleY(1)" },
        },
      },
      animation: {
        "pulse-ring": "pulse-ring 1.6s cubic-bezier(0.4, 0, 0.6, 1) infinite",
        shimmer: "shimmer 1.6s infinite",
        "level-bar": "level-bar 0.9s ease-in-out infinite",
      },
      transitionTimingFunction: {
        standard: "cubic-bezier(0.2, 0, 0, 1)",
      },
    },
  },
  plugins: [animate],
};

export default config;
