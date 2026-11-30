import type { Metadata } from "next";
import "./globals.css";
import "./readability.css";
export const metadata: Metadata = {
  title: "Repo Intelligence",
  description: "从架构到源码，每一个结论都有迹可循。",
};
export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
