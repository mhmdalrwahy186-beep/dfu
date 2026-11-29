import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "@fontsource/ibm-plex-sans-arabic/400.css";
import "@fontsource/ibm-plex-sans-arabic/600.css";
import "./globals.css";
import type { Metadata, Viewport } from "next";
import { Providers } from "./providers";

export const metadata: Metadata = {
  title: "Aegis — Multi-Agent Consensus Trading",
  description: "Risk-controlled multi-agent AI trading platform with strict unanimous consensus. Paper trading by default.",
  robots: { index: false, follow: false },
};
export const viewport: Viewport = { themeColor: "#080b10", width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" dir="ltr" suppressHydrationWarning>
      <body><Providers>{children}</Providers></body>
    </html>
  );
}
