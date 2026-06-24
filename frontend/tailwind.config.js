/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        primary: { DEFAULT: "#2563EB", 50: "#EFF6FF", 600: "#2563EB", 700: "#1D4ED8" },
        ai: { DEFAULT: "#7C3AED", 50: "#F5F3FF", 600: "#7C3AED" },
        success: { DEFAULT: "#059669", 50: "#ECFDF5" },
        warning: { DEFAULT: "#D97706", 50: "#FFFBEB" },
        danger: { DEFAULT: "#DC2626", 50: "#FEF2F2" },
      },
    },
  },
  plugins: [],
};