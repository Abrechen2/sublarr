import { useMemo } from 'react';
import { analyze, type Evidence } from './analysis';
import { findings, type Track } from './workspace';

// Navigation changes the track's index, but leaves the immutable document intact.
export function useAnalysis(
  { id, doc, lang, format, role, profile }: Track,
  parent?: Track,
  reference?: Track,
  evidence?: Evidence
) {
  const input = useMemo(
    () => ({ id, doc, lang, format, role, profile, index: 0 }),
    [id, doc, lang, format, role, profile]
  );
  const problems = useMemo(() => findings(input, parent), [input, parent]);
  const report = useMemo(
    () => analyze(input, problems, reference, evidence),
    [input, problems, reference, evidence]
  );
  return { problems, report };
}
