// Display only. These aliases never participate in discovery or fixture matching.
// Keys are InferSports competition IDs. Flag codes refer to local assets only.
type Entry = [sport: string, region: string, flags: string, alias: string, label: string];
const leagues: Record<string, Entry> = {
  lg_CRYP3BPA: ["basketball", "USA / Canada", "us ca", "NBA", "NBA"],
  lg_PB4WSDEA: ["football", "Africa", "", "CAFCL", "CAF Champions League"],
  lg_N57GJ4SZ: ["football", "Africa", "", "CAFC", "CAF Confederation Cup"],
  lg_N5F7GJ4S: ["football", "Albania", "al", "AlbD1", "First Division"],
  lg_GF4Y6EAN: ["football", "Albania", "al", "AlbaniaS", "Superliga"],
  lg_2Q5AYC53: ["football", "Algeria", "dz", "ALGD2", "Ligue 2"],
  lg_5EFWTHT9: ["football", "Angola", "ao", "Angola", "Girabola"],
  lg_QNFXCSBR: ["football", "Antigua & Barbuda", "ag", "Antigua ABPD", "Premier Division"],
  lg_WVYAR6XB: ["football", "Argentina", "ar", "ARGPBM", "Primera B Metropolitana"],
  lg_MPB7TV6M: ["football", "Asia", "", "AFCElite", "AFC Champions League Elite"],
  lg_CGP3BPAW: ["football", "Australia", "au", "AUSLA", "A-League Men"],
  lg_HZXW26EK: ["football", "Australia", "au", "AusALW", "A-League Women"],
  lg_E9B9F3MD: ["football", "Azerbaijan", "az", "Aze PL", "Premier League"],
  lg_PQ8WSDEA: ["football", "Bahrain", "bh", "BahKing", "King’s Cup"],
  lg_FHWCKCTA: ["football", "Belgium", "be", "BelgiumCPL", "Challenger Pro League"],
  lg_FA2KCTA5: ["football", "Belgium", "be", "Belgium1", "Pro League"],
  lg_59P2THT9: ["football", "Bolivia", "bo", "Bolivia B", "Bolivia B"],
  lg_RK4NK1FY: ["football", "Bosnia & Herzegovina", "ba", "BIH PL", "Premier League"],
  lg_Q7PCSBRM: ["football", "Brazil", "br", "BraCU20", "U20 Cup"],
  lg_VFDES270: ["football", "Brazil", "br", "BrazilW", "Women"],
  lg_488QVPJX: ["football", "Cambodia", "kh", "Cambodian", "Premier League"],
  lg_GDGY6EAN: ["football", "Cameroon", "cm", "Cameroon", "Elite One"],
  lg_DQ78PZVK: ["football", "Croatia", "hr", "Cro1", "HNL"],
  lg_YTDVBW2M: ["football", "Croatia", "hr", "Croa U19", "U19"],
  lg_YT2BW2MS: ["football", "Cyprus", "cy", "CYP1", "First Division"],
  lg_QWGECSBR: ["football", "Cyprus", "cy", "Cyprus D2", "Second Division"],
  lg_VE7ES270: ["football", "Cyprus", "cy", "CypW", "Women"],
  lg_9JWH2EVH: ["football", "Egypt", "eg", "EgyPL", "Premier League"],
  lg_G5VY6EAN: ["football", "England", "gb-eng", "EngFLT", "EFL Trophy"],
  lg_85M79R8V: ["football", "England", "gb-eng", "EFAC", "FA Cup"],
  lg_NVRGJ4SZ: ["football", "England", "gb-eng", "EFLC", "League Cup"],
  lg_28PAYC53: ["football", "England", "gb-eng", "ED1", "League One"],
  lg_WYMR6XBG: ["football", "England", "gb-eng", "ED2", "League Two"],
  lg_FH9KCTA5: ["football", "England", "gb-eng", "EngNL", "National League"],
  lg_T9268DXK: ["football", "England", "gb-eng", "ENPL", "Premier League"],
  lg_F8H5KCTA: ["football", "England", "gb-eng", "EngPLCU21", "Premier League Cup U21"],
  lg_QR4GCSBR: ["football", "England", "gb-eng", "EngU21", "U21"],
  lg_97X8H2EV: ["football", "England", "gb-eng", "EngWomenLC", "Women’s League Cup"],
  lg_V964S270: ["football", "England", "gb-eng", "EngNLD1W", "Women’s National League D1"],
  lg_4GZXQVPJ: ["football", "England", "gb-eng", "EngWSL", "Women’s Super League"],
  lg_27M4AYC5: ["football", "Ethiopia", "et", "Ethiopia", "Premier League"],
  lg_CNBP3BPA: ["football", "Europe", "", "UCL", "Champions League"],
  lg_NW0GJ4SZ: ["football", "Europe", "", "UEL", "Europa League"],
  lg_NT3NGJ4S: ["football", "Europe", "", "UEFANLP", "UEFANLP"],
  lg_T2X68DXK: ["football", "France", "fr", "FraC", "Coupe de France"],
  lg_CNSP3BPA: ["football", "France", "fr", "FRA", "Ligue 1"],
  lg_WGY2R6XB: ["football", "France", "fr", "FraU19", "U19"],
  lg_F40KCTA5: ["football", "France", "fr", "FraW", "Women"],
  lg_WG8R6XBG: ["football", "Germany", "de", "GER2", "2. Bundesliga"],
  lg_CDJP3BPA: ["football", "Germany", "de", "Ger3rd", "3. Liga"],
  lg_PGYWSDEA: ["football", "Germany", "de", "GER", "Bundesliga"],
  lg_C9AP3BPA: ["football", "Germany", "de", "GerW", "Frauen-Bundesliga"],
  lg_XZRNDH4F: ["football", "Ghana", "gh", "Ghana PL", "Premier League"],
  lg_B6YVP29M: ["football", "Greece", "gr", "GreeceCup", "Greek Cup"],
  lg_84ZGM79R: ["football", "Greece", "gr", "Greece1", "Super League"],
  lg_QBWKCSBR: ["football", "Greece", "gr", "Greece2", "Super League 2"],
  lg_YTYZBW2M: ["football", "Greece", "gr", "GreU19", "U19"],
  lg_N5KZGJ4S: ["football", "Greece", "gr", "GreeceW", "Women"],
  lg_P5PWSDEA: ["football", "Hong Kong", "hk", "HK1st", "First Division"],
  lg_NSZHGJ4S: ["football", "Hong Kong", "hk", "HKPL", "Premier League"],
  lg_4WAHQVPJ: ["football", "Hong Kong", "hk", "HK2nd", "Second Division"],
  lg_9A3H2EVH: ["football", "Hungary", "hu", "HUNB1", "NB I"],
  lg_B5TBVP29: ["football", "India", "in", "IndiaI", "I-League"],
  lg_A7VHX7VJ: ["football", "India", "in", "India SL", "Super League"],
  lg_G6NKY6EA: ["football", "Indonesia", "id", "IndonesiaCham", "Championship"],
  lg_PV49WSDE: ["football", "Indonesia", "id", "IndoLN", "IndoLN"],
  lg_9XXJH2EV: ["football", "Indonesia", "id", "IndonesiaSL", "Super League"],
  lg_QBR9CSBR: ["football", "International", "", "ClubFri", "Club friendlies"],
  lg_QVHCSBRM: ["football", "Iran", "ir", "Iran", "Persian Gulf Pro League"],
  lg_QYSECSBR: ["football", "Iraq", "iq", "Iraq Cup", "Iraq Cup"],
  lg_D9S8PZVK: ["football", "Israel", "il", "IsrLA", "Liga Alef"],
  lg_2QAYC53F: ["football", "Israel", "il", "IPL", "Premier League"],
  lg_9M6KH2EV: ["football", "Italy", "it", "ItaU20", "Primavera U20"],
  lg_QXCSBRME: ["football", "Italy", "it", "ITA", "Serie A"],
  lg_T99K68DX: ["football", "Italy", "it", "ITA B", "Serie B"],
  lg_9D0H2EVH: ["football", "Italy", "it", "ItaSerieC", "Serie C"],
  lg_VATS270Y: ["football", "Italy", "it", "Ita D", "Serie D"],
  lg_WF3R6XBG: ["football", "Italy", "it", "ITSC", "Super Cup"],
  lg_CXZP3BPA: ["football", "Italy", "it", "ItaW", "Women"],
  lg_NXWGJ4SZ: ["football", "Ivory Coast", "ci", "Ivory Coast", "Ligue 1"],
  lg_TKRR68DX: ["football", "Jamaica", "jm", "JamPL", "Premier League"],
  lg_X3E6DH4F: ["football", "Japan", "jp", "JapWEm", "Empress’s Cup"],
  lg_PKYWSDEA: ["football", "Japan", "jp", "JFL", "Japan Football League"],
  lg_MQZZ7TV6: ["football", "Japan", "jp", "JapU21", "U21"],
  lg_WB8NR6XB: ["football", "Kenya", "ke", "Kenya", "Premier League"],
  lg_9MCRH2EV: ["football", "Kosovo", "xk", "Kosovo", "Kosovo"],
  lg_23YAYC53: ["football", "Malaysia", "my", "MalSL", "Super League"],
  lg_CY04P3BP: ["football", "Maldives", "mv", "MaldivesPL", "Premier League"],
  lg_9MS6H2EV: ["football", "Mauritania", "mr", "Mauritania", "Super D1"],
  lg_5EABTHT9: ["football", "Morocco", "ma", "Mor2", "Botola 2"],
  lg_WK1R6XBG: ["football", "Morocco", "ma", "MOR D1", "Botola Pro"],
  lg_NST8GJ4S: ["football", "Myanmar", "mm", "MyaL", "National League"],
  lg_EH3F3MDQ: ["football", "Netherlands", "nl", "HOL", "Eredivisie"],
  lg_851M79R8: ["football", "Netherlands", "nl", "NetherlandsW", "Women"],
  lg_4FFQVPJX: ["football", "Nigeria", "ng", "Nigeria PL", "Premier League"],
  lg_F8DKCTA5: ["football", "Northern Ireland", "gb-nir", "NIPL", "Premiership"],
  lg_QWDCSBRM: ["football", "Norway", "no", "NOR1", "1. Division"],
  lg_D98PZVKX: ["football", "Norway", "no", "NOR", "Eliteserien"],
  lg_9D9DH2EV: ["football", "Portugal", "pt", "PCNS", "Campeonato de Portugal"],
  lg_PVT0WSDE: ["football", "Portugal", "pt", "Por3", "Liga 3"],
  lg_GSZY6EAN: ["football", "Portugal", "pt", "PLDH", "Liga Portugal 2"],
  lg_HB26EKC0: ["football", "Portugal", "pt", "PorSL", "Primeira Liga"],
  lg_ND9GJ4SZ: ["football", "Portugal", "pt", "POR U19", "U19"],
  lg_B6B4VP29: ["football", "Portugal", "pt", "Por(W)", "Women"],
  lg_81BDM79R: ["football", "Qatar", "qa", "QatarCup", "Cup"],
  lg_F2HKCTA5: ["football", "Romania", "ro", "RomA", "SuperLiga"],
  lg_THDA68DX: ["football", "San Marino", "sm", "San MarinoL", "Campionato Sammarinese"],
  lg_B5F5VP29: ["football", "Saudi Arabia", "sa", "SAL1", "First Division"],
  lg_TJ168DXK: ["football", "Saudi Arabia", "sa", "SauAC", "King’s Cup"],
  lg_EX4F3MDQ: ["football", "Saudi Arabia", "sa", "SaudiPL", "Pro League"],
  lg_VP0S270Y: ["football", "Saudi Arabia", "sa", "SAL2", "Second Division"],
  lg_XJDH4FCG: ["football", "Scotland", "gb-sct", "SCOD1", "Championship"],
  lg_9X1H2EVH: ["football", "Scotland", "gb-sct", "SCOD2", "League One"],
  lg_E21F3MDQ: ["football", "Scotland", "gb-sct", "SCO", "Premiership"],
  lg_M1YS7TV6: ["football", "Scotland", "gb-sct", "SCOC", "Scottish Cup"],
  lg_GV43Y6EA: ["football", "Scotland", "gb-sct", "ScoW", "Women"],
  lg_EA98F3MD: ["football", "Senegal", "sn", "Sene1", "Ligue 1"],
  lg_D1KR8PZV: ["football", "Singapore", "sg", "Sing1", "Premier League"],
  lg_R5QSNK1F: ["football", "Singapore", "sg", "SingPL2", "Premier League 2"],
  lg_DW38PZVK: ["football", "South Africa", "za", "SAPL", "Premiership"],
  lg_P4QWSDEA: ["football", "Spain", "es", "SQC", "Copa de la Reina"],
  lg_PYBWSDEA: ["football", "Spain", "es", "SPA", "La Liga"],
  lg_BF25VP29: ["football", "Spain", "es", "SPDrfef", "Primera Federación"],
  lg_WHR6XBGZ: ["football", "Spain", "es", "SPA2", "Segunda División"],
  lg_CBTSP3BP: ["football", "Spain", "es", "SSDrfef", "Segunda Federación"],
  lg_X3Q4DH4F: ["football", "Spain", "es", "STDrfef", "Tercera Federación"],
  lg_TH0368DX: ["football", "Spain", "es", "SpaU19", "U19"],
  lg_EXG5F3MD: ["football", "Spain", "es", "SpaFW", "Women"],
  lg_BTGVP29M: ["football", "Switzerland", "ch", "SWI", "Super League"],
  lg_TFYB68DX: ["football", "Thailand", "th", "ThailandCup", "Cup"],
  lg_PNX5WSDE: ["football", "Thailand", "th", "ThaiOne", "League 1"],
  lg_CNNBP3BP: ["football", "Thailand", "th", "Thai B", "League 2"],
  lg_2ZTHAYC5: ["football", "Togo", "tg", "Togo", "First Division"],
  lg_RE1NK1FY: ["football", "Tunisia", "tn", "TUND1", "Ligue 1"],
  lg_Q8QCSBRM: ["football", "Türkiye", "tr", "Tur 1", "1. Lig"],
  lg_PNWSDEA7: ["football", "Türkiye", "tr", "TUR2D", "2. Lig"],
  lg_Y1RBW2MS: ["football", "Türkiye", "tr", "Turkey 3", "3. Lig"],
  lg_VTRS270Y: ["football", "Türkiye", "tr", "TSL", "Süper Lig"],
  lg_83GXM79R: ["football", "Türkiye", "tr", "TurU19", "U19"],
  lg_N6YFGJ4S: ["football", "UAE", "ae", "UAE1", "First Division"],
  lg_VE5QS270: ["football", "UAE", "ae", "UAE", "Pro League"],
  lg_N5DQGJ4S: ["football", "UAE / Qatar", "ae qa", "UAEC", "UAEC"],
  lg_N5VQGJ4S: ["football", "Uganda", "ug", "Uganda", "Premier League"],
  lg_YT09BW2M: ["football", "Vietnam", "vn", "Vie U19", "U19"],
  lg_V6PMS270: ["football", "Vietnam", "vn", "VietV", "V.League 1"],
  lg_M0DM7TV6: ["football", "Zambia", "zm", "ZambiaSC", "Super League"],
  lg_9MQH2EVH: ["football", "Algeria", "dz", "ALGD1", "Ligue 1"],
  lg_CB1JP3BP: ["football", "Algeria", "dz", "Alg U20", "U20"],
  lg_80PFM79R: ["football", "England", "gb-eng", "EngPro", "Professional Development League"],
  lg_RST8NK1F: ["football", "England", "gb-eng", "PLIC", "Premier League International Cup"],
  lg_HZDR26EK: ["football", "England", "gb-eng", "EILDON", "Isthmian League North"],
  lg_V9TPS270: ["football", "England", "gb-eng", "EngSouPCen", "Southern League Premier Central"],
  lg_E8CF3MDQ: ["football", "Israel", "il", "ILL", "Liga Leumit"],
  lg_N56RGJ4S: ["football", "Northern Ireland", "gb-nir", "NorIreU20", "U20"],
  lg_GARY6EAN: ["football", "Oman", "", "OmanL", "Professional League"],
  lg_VF42S270: ["football", "Portugal", "pt", "PorU23", "U23"],
  lg_G6CZY6EA: ["football", "Saudi Arabia", "sa", "SaudiU21", "U21"],
  lg_YSKDBW2M: ["football", "Tunisia", "tn", "TUNL2", "Ligue 2"],
  lg_2DMPAYC5: ["football", "UAE", "ae", "UAE U19", "U19"],
  lg_CYSP3BPA: ["football", "Wales", "", "WPL", "Cymru Premier"],
};

export function leagueInfo(sport: string, id: string, raw: string) {
  const info = Object.hasOwn(leagues, id) ? leagues[id] : undefined;
  if (!info || info[0] !== sport || (raw !== info[3] && raw !== info[4])) {
    return { flags: [], label: raw, search: raw, region: "", alias: raw };
  }
  const [, region, codes, alias, name] = info;
  const label = region === name ? region : region + " · " + name;
  const extra =
    region === "UAE"
      ? "United Arab Emirates"
      : region === "Türkiye"
        ? "Turkey"
        : region === "USA / Canada"
          ? "United States"
          : "";
  return {
    flags: codes.split(" ").filter(Boolean),
    label,
    search: [label, alias, raw, extra].join(" "),
    region,
    alias,
  };
}

// A league's label when only the feed's short name or its id was saved. Short
// names are unique within a sport. An unknown name comes back as it is.
const byName = new Map(Object.entries(leagues).map(([id, [sport, , , alias]]) => [sport + "/" + alias, id]));
export function leagueByName(sport: string, name: string) {
  const id = byName.get(sport + "/" + name) ?? name;
  return leagueInfo(sport, id, id === name && Object.hasOwn(leagues, id) ? leagues[id][3] : name).label;
}

// "Italy - Serie B" from the corners and cards feed, with the country's flag.
const flagOf = new Map(Object.values(leagues).map(([, region, codes]) => [region, codes]));
const COUNTRY: Record<string, string> = { Turkey: "Türkiye", "Bosnia and Herzegovina": "Bosnia & Herzegovina", "United Arab Emirates": "UAE" };
export function sideLeague(raw: string) {
  const cut = raw.indexOf(" - ");
  const country = cut < 0 ? "" : raw.slice(0, cut);
  return {
    flags: (flagOf.get(COUNTRY[country] ?? country) ?? "").split(" ").filter(Boolean),
    label: cut < 0 ? raw : country + " · " + raw.slice(cut + 3),
  };
}
