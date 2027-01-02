// Long conversion sources are sampled to fit one AI request. The backend reports how
// much of the text was read in `source_coverage`; these are the warnings to show.
export const coverageWarnings = (details) => {
  const results = Array.isArray(details?.items) ? details.items : [details];
  return [...new Set(results.map((item) => item?.source_coverage?.warning).filter(Boolean))];
};
