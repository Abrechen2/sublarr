/**
 * One sidecar the language-agreement audit names: the file, what kind of fault
 * it is, what it was held against and the evidence that names it.
 */
import { StudioLink } from '@/components/shared/StudioLink';
import { useTranslation } from 'react-i18next';
import type { AgreementFinding } from '@/api/system/repair';

interface Props {
  finding: AgreementFinding;
  checked: boolean;
  onToggle: () => void;
}

const fileName = (path?: string) => (path ?? '').split('/').pop() ?? '';

export function LanguageAgreementFinding({ finding, checked, onToggle }: Props) {
  const { t } = useTranslation('common');
  const name = fileName(finding.culprit);
  const misaligned = finding.kind === 'misaligned';
  // A synopsis finding has no second file: side B is the season's synopses.
  const synopsis = finding.synopsis;
  const reference = synopsis
    ? t('repair.language_agreement.against_synopsis', {
        episode: `S${String(synopsis.season).padStart(2, '0')}E${String(synopsis.episode).padStart(2, '0')}`,
        other: synopsis.other.toFixed(2),
        own: synopsis.own.toFixed(2),
      })
    : finding.source_b === 'embedded'
      ? t('repair.language_agreement.against_embedded', { language: finding.language_b })
      : t('repair.language_agreement.against_sidecar', { file: fileName(finding.sidecar_b) });
  return (
    <li className="rounded-md border border-border p-2 space-y-1.5">
      <div className="flex items-start gap-2 break-all">
        <input
          type="checkbox"
          aria-label={name}
          checked={checked}
          onChange={onToggle}
          className="mt-0.5"
        />
        <span className="shrink-0 rounded bg-surface-hover px-1.5 py-0.5 font-mono text-[10px] text-foreground">
          {finding.language_a}
        </span>
        <span className="text-foreground">{name}</span>
        <StudioLink path={finding.culprit} video={finding.video} />
      </div>
      <div className="flex flex-wrap items-center gap-1.5 pl-6">
        <span
          className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
            misaligned ? 'bg-warning-bg text-warning' : 'bg-error-bg text-error'
          }`}
        >
          {misaligned
            ? t('repair.language_agreement.kind_misaligned', {
                seconds: Math.abs(finding.offset_s ?? 0).toFixed(1),
              })
            : t('repair.language_agreement.kind_wrong_episode_or_content')}
        </span>
        {finding.evidence.map(code => (
          <span
            key={code}
            className="rounded px-1.5 py-0.5 text-[10px] font-medium bg-accent-bg text-accent"
          >
            {t(`repair.language_agreement.evidence.${code}`)}
          </span>
        ))}
      </div>
      <p className="pl-6 text-[11px] text-muted break-all">
        {reference}
        {finding.twin_of
          ? ` · ${t('repair.language_agreement.twin_of', { file: fileName(finding.twin_of) })}`
          : ''}
      </p>
      {misaligned && (
        <p className="pl-6 text-[11px] text-muted">{t('repair.language_agreement.sync_hint')}</p>
      )}
    </li>
  );
}
