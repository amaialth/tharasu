import type { Metadata } from "next";
import { Anek_Devanagari, Anek_Latin } from "next/font/google";
import "./globals.css";
import { APP_NAME } from "@/lib/brand";
import { ThemeProvider } from "@/components/theme/ThemeProvider";
import { ThemedToaster } from "@/components/theme/ThemedToaster";
import { ThemeScript } from "@/components/theme/ThemeScript";
import { AppShell } from "@/components/theme/AppShell";
import { AuthNotice } from "@/components/auth/AuthNotice";

// Both faces are one family (Ek Type, Mumbai). `wdth` is loaded because the
// design uses three widths: wide headlines, normal text, narrow tables.
const anek = Anek_Latin({ variable: "--font-anek", subsets: ["latin", "latin-ext"], axes: ["wdth"] });

// Only for Hindi reports, so it is not preloaded.
const anekDevanagari = Anek_Devanagari({ variable: "--font-anek-devanagari", subsets: ["devanagari"], preload: false });

export const metadata: Metadata = {
  title: APP_NAME,
  description: "AI-powered short-term trading decisions for NSE/BSE",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      className={`${anek.variable} ${anekDevanagari.variable} h-full antialiased`}
      suppressHydrationWarning
    >
      <head>
        <ThemeScript />
      </head>
      {/* suppressHydrationWarning: the browser extension on this machine
          (cz-shortcut-listen) injects an attribute into <body> after load.
          React's attribute diff for this element is the only thing being
          silenced; it does not cascade to children. */}
      <body className="min-h-full flex" suppressHydrationWarning>
        <ThemeProvider>
          <AppShell>{children}</AppShell>
          <ThemedToaster />
          <AuthNotice />
        </ThemeProvider>
      </body>
    </html>
  );
}
