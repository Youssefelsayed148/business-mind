import type { Metadata } from "next";
// One typeface, self-hosted (bundled from npm) so builds never depend on reaching Google Fonts.
import "@fontsource-variable/inter-tight";
import { ToastProvider } from "@/components/ToastProvider";
import { themeBootScript } from "@/lib/theme";
import "./globals.css";

export const metadata: Metadata = {
  title: "Business Mind",
  description: "Messaging automation for Instagram, Facebook and WhatsApp",
  icons: {
    icon: "/icon.svg",
  },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // suppressHydrationWarning: the boot script may add `dark` to <html> before React hydrates.
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeBootScript }} />
      </head>
      <body><ToastProvider>{children}</ToastProvider></body>
    </html>
  );
}
