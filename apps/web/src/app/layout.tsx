import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "DValoLineup — Dynamic 3D Valorant Lineup Calculator",
  description:
    "Interactive stylized low-poly 3D Valorant projectile lineup calculator powered by a live Rust physics solver with 103° FOV first-person aim preview.",
  openGraph: {
    title: "DValoLineup — 3D Valorant Lineup Calculator",
    description:
      "Click anywhere on the 3D map to compute 0-, 1-, and 2-bounce projectile lineups from repeatable standing spots.",
    type: "website",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark">
      <body className="overflow-hidden bg-obsidian text-valoSand antialiased">
        {children}
      </body>
    </html>
  );
}
