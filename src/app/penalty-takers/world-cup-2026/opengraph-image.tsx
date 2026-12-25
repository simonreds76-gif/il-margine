import { ImageResponse } from "next/og";
import { SITE_BRAND_IMAGE } from "@/lib/site-brand-image";

export const alt = "World Cup 2026 Penalty Takers | Il Margine";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default function Image() {
  return new ImageResponse(<div style={{ height: "100%", width: "100%", display: "flex", flexDirection: "column", justifyContent: "space-between", padding: "64px 72px", background: "linear-gradient(135deg,#0d2019,#0b1116 60%)", color: "#f8fafc", fontFamily: "sans-serif" }}>
    <img src={SITE_BRAND_IMAGE} width={270} height={65} alt="Il Margine" />
    <div style={{ display: "flex", flexDirection: "column", fontSize: 84, lineHeight: 1.05, fontWeight: 700, letterSpacing: -3 }}><span>World Cup 2026</span><span style={{ color: "#6ee7b7" }}>penalty takers</span></div>
    <div style={{ display: "flex", fontSize: 32, color: "#a9bac6" }}>All 48 teams, and every penalty taken at the tournament</div>
  </div>, size);
}
