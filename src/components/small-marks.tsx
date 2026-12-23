import type { ReactNode } from "react";

// Small versions of the four illustrated emblems. The illustrations stay on page headings;
// below about 50px their detail turns to mud, so these carry one bold shape each.
const ink = "#102b32";
const ball = <><circle cx="46" cy="50" r="36" fill="#f4fbf8" /><path d="m46 34 16 11.500-6 18.500H36l-6-18.500Z" fill={ink} /><path d="M46 34V15M62 45.500l18-6M56 64l11 16M36 64 25 80M30 45.500l-18-6" stroke={ink} strokeWidth="5" /></>;
const bars = (fill: string) => <g fill={fill} stroke="#111a21" strokeWidth="5"><rect x="54" y="82" width="18" height="28" rx="4" /><rect x="73" y="66" width="18" height="44" rx="4" /><rect x="92" y="46" width="18" height="64" rx="4" /></g>;

export const smallMarks: Partial<Record<string, (mint: string) => ReactNode>> = {
  football: mint => <>{ball}{bars(mint)}</>,
  tennis: mint => <><circle cx="46" cy="50" r="36" fill={mint} /><path d="M20 26c19 13 19 35 0 48M72 26c-19 13-19 35 0 48" stroke="#f4fbf8" strokeWidth="6" />{bars("#f4fbf8")}</>,
  matchup: mint => <><rect x="8" y="24" width="104" height="72" rx="10" fill={mint} /><path d="M20 38h80v44H20ZM40 38v44M80 38v44M40 60h40" stroke={ink} strokeWidth="4" /><path d="M60 16v88" stroke="#f4fbf8" strokeWidth="6" /><circle cx="25" cy="60" r="15" fill="#f4fbf8" stroke={ink} strokeWidth="4" /><circle cx="95" cy="60" r="15" fill="#a9cdf5" stroke={ink} strokeWidth="4" /></>,
  penalty: mint => <><path d="M34 30v44M52 30v44M70 30v44M88 30v44M16 45h88M16 60h88" stroke="#5f8a86" strokeWidth="3" /><path d="M12 84V24h96v60" stroke="#f4fbf8" strokeWidth="9" /><circle cx="60" cy="86" r="22" fill={mint} stroke="#111a21" strokeWidth="5" /><path d="m60 76 10 7-4 11H54l-4-11Z" fill={ink} /></>,
};
