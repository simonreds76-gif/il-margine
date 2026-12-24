// Tennis data gives three-letter sport codes (GER, SUI). Flag files are named by two-letter country code (de, ch).
const CODES = {
  AND:'ad', ARG:'ar', ARM:'am', AUS:'au', AUT:'at', BDI:'bi', BEL:'be', BIH:'ba', BRA:'br', BUL:'bg', CAN:'ca', CHI:'cl', CHN:'cn', COL:'co', CRO:'hr', CYP:'cy',
  CZE:'cz', DEN:'dk', ECU:'ec', EGY:'eg', ESP:'es', EST:'ee', FIN:'fi', FRA:'fr', GBR:'gb', GEO:'ge', GER:'de', GRE:'gr', HKG:'hk', HUN:'hu', INA:'id', IND:'in',
  ISR:'il', ITA:'it', JPN:'jp', KAZ:'kz', KOR:'kr', LAT:'lv', LTU:'lt', LUX:'lu', MAR:'ma', MEX:'mx', MNE:'me', NED:'nl', NOR:'no', NZL:'nz', PHI:'ph', POL:'pl',
  POR:'pt', PUR:'pr', ROU:'ro', RSA:'za', SLO:'si', SRB:'rs', SUI:'ch', SVK:'sk', SWE:'se', THA:'th', TPE:'tw', TUN:'tn', TUR:'tr', UKR:'ua', USA:'us', UZB:'uz',
  ALG:'dz', AZE:'az', BAH:'bs', BOL:'bo', CRC:'cr', CUB:'cu', DOM:'do', ESA:'sv', GUA:'gt', HON:'hn', IRL:'ie', ISL:'is', JAM:'jm', KEN:'ke', KGZ:'kg', KOS:'xk',
  KSA:'sa', LBN:'lb', LIE:'li', MAS:'my', MDA:'md', MKD:'mk', MLT:'mt', MON:'mc', NGR:'ng', PAK:'pk', PAN:'pa', PAR:'py', PER:'pe', QAT:'qa', SGP:'sg', SMR:'sm',
  SRI:'lk', TTO:'tt', UAE:'ae', URU:'uy', VEN:'ve', VIE:'vn', ZIM:'zw',
};
// The tours list these players as neutral, without a flag, so we do the same.
export const NEUTRAL = ['RUS', 'BLR'];

/** @param {string|undefined} country @returns {string|null} */
export function countryFlag(country) {
  const code = country && !NEUTRAL.includes(country) ? CODES[country] : undefined;
  return code ? `/flags/${code}.png` : null;
}
