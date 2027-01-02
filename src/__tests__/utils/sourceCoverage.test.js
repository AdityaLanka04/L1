import { coverageWarnings } from '../../utils/sourceCoverage';

const warning = 'Your sources were longer than one request can read, so the AI used about 40% of the text.';

it('shows no warning when every source fit', () => {
  expect(coverageWarnings({ source_coverage: { truncated: false, warning: null } })).toEqual([]);
  expect(coverageWarnings(undefined)).toEqual([]);
});

it('shows the backend warning for one conversion', () => {
  expect(coverageWarnings({ source_coverage: { truncated: true, warning } })).toEqual([warning]);
});

it('shows each distinct warning once across several playlist conversions', () => {
  const items = [
    { source_coverage: { warning } },
    { source_coverage: { warning } },
    { source_coverage: { warning: null } },
  ];
  expect(coverageWarnings({ items })).toEqual([warning]);
});
