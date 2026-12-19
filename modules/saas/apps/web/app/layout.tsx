import type { Metadata } from "next";
import "./ui.css";
import "./globals.css";
import "./mobile.css";
import PageTitle from "@/lib/page-title";
import { ThemeProvider } from "@/lib/theme";
import { SessionProvider } from "@/lib/session";
import { dashboardFont, latinFont } from "./fonts";

export const metadata: Metadata = {
  description: "Business Mind: AI chatbot, inbox and messaging channels in one workspace",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className={`${dashboardFont.variable} ${latinFont.variable}`}>
        <PageTitle />
        <SessionProvider>
          <ThemeProvider>{children}</ThemeProvider>
        </SessionProvider>
      </body>
    </html>
  );
}
