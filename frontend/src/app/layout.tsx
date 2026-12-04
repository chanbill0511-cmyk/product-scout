import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ProductScout · 个人选品工作台",
  description: "AI 驱动的跨境电商选品决策工具",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}