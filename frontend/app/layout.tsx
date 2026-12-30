import type { Metadata, Viewport } from "next";
import "./globals.css";
import FactoryShell from "@/components/FactoryShell";

export const metadata: Metadata = {
  title: "Software Factory",
  description: "Idea to pull request with AI agents",
  // Lets Safari on the iPad install it to the home screen as a full-screen app.
  appleWebApp: { capable: true, title: "Factory", statusBarStyle: "default" },
  formatDetection: { telephone: false },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#2459d8",
  viewportFit: "cover",  // use the whole iPad screen; the layout respects the safe areas
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <FactoryShell>{children}</FactoryShell>
      </body>
    </html>
  );
}
