import type { Metadata, Viewport } from "next";
import "./globals.css";
import { AuthProvider } from "@/context/AuthContext";
import { ConfirmProvider, Toaster, TooltipProvider } from "@/components/ui";

export const metadata: Metadata = {
  title: {
    default: "CaseSaathi · Legal workspace",
    template: "%s · CaseSaathi",
  },
  description:
    "Voice-first, multilingual case workspace for Indian advocates. Every consultation becomes structured, verified, source-linked case knowledge.",
  manifest: "/manifest.json",
  icons: {
    icon: "/icon.svg",
  },
};

export const viewport: Viewport = {
  themeColor: "#0F172A",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en-IN">
      <body className="min-h-screen bg-canvas font-sans text-fg antialiased">
        <AuthProvider>
          <TooltipProvider delayDuration={300}>
            <ConfirmProvider>
              {children}
              <Toaster />
            </ConfirmProvider>
          </TooltipProvider>
        </AuthProvider>
      </body>
    </html>
  );
}
