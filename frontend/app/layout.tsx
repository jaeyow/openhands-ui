import type { Metadata, Viewport } from "next";
import "./globals.css";
import FactoryShell from "@/components/FactoryShell";

export const metadata: Metadata = {
  title: "Software Factory",
  description: "Idea to pull request with AI agents",
};

export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <FactoryShell>{children}</FactoryShell>
      </body>
    </html>
  );
}
