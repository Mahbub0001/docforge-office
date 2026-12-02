import type { Metadata } from "next";
import { Lexend, Source_Sans_3 } from "next/font/google";
import "./globals.css";

const lexend = Lexend({
  subsets: ["latin"],
  weight: ["500", "600", "700"],
  variable: "--font-lexend",
  display: "swap",
});

const sourceSans = Source_Sans_3({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-source-sans",
  display: "swap",
});

export const metadata: Metadata = {
  title: "DocForge Office — Document Conversion Workbench",
  description:
    "Internal office document conversion and PDF utility workbench for Word, PowerPoint, Excel, PDF, and images.",
  icons: {
    icon: "/icon.svg",
    shortcut: "/icon.svg",
  },
};

const themeInitScript = `
(() => {
  try {
    const saved = localStorage.getItem('docforge-theme');
    if (saved === 'dark') {
      document.documentElement.classList.add('dark');
    } else {
      document.documentElement.classList.remove('dark');
    }
  } catch {}
})();
`;

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      className={`${lexend.variable} ${sourceSans.variable}`}
      suppressHydrationWarning
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeInitScript }} />
      </head>
      <body className="min-h-screen antialiased selection:bg-[#1D4ED8]/15 selection:text-[var(--ink-primary)]">
        {children}
      </body>
    </html>
  );
}
